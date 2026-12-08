"""Fund net asset values and money market yields disclosed on the CSRC platform."""
from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from .base import FetchResult, ResearchProvider, SourceError, numeric
from .csrc_fund_filings import fetch_fund_filings
from .csrc_fund_profiles import fetch_archived_fund_summaries, fetch_fund_summary
from .fund_nav_registrations import FundNavRegistrations

_PUBLIC_PAGE = "http://eid.csrc.gov.cn/fund/disclose/index.html"
_API = "http://eid.csrc.gov.cn/fund/disclose/getPublicFundJZInfoMore.do"
_PAGE_SIZE = 2000
_MAX_RECORDS = 100000
FUND_SHARE_CODE = re.compile(r"([0-9]{6})\.(OF|SH|SZ)")
_FUND_LEVEL_FORM = "2030-1030"
_FIRST_SHARE_CLASS_FORM = "2030-1010"
_MONEY_MARKET_CATEGORY = "6020-6020"
_MISSING_NAV = (None, "", "-", "--")
_INCOME_DENOMINATORS = {"每百份": 100, "每万份": 10000, "每百万份": 1000000}
_INCOME_WITH_DENOMINATOR = re.compile(r"(.+?)\s*[（(](每(?:百|万|百万)份)[）)]")
# The issuer's July 2026 factsheet lists both names under the same trading code.
_SHARED_MONEY_FUND = {
    ("370010", "15"): {
        "2030-1010": ("A", "摩根货币A"),
        "2030-1020": ("B", "摩根货币B"),
    },
}
_ISSUES = {
    "unregistered_fund_shares": ("identity", "披露代码无法唯一对应基金份额"),
    "ambiguous_fund_shares": ("identity", "披露代码无法唯一对应基金份额"),
    "unverified_nav_channels": ("identity", "该渠道的份额登记仍待核实"),
    "conflicting_nav_shares": ("conflicting_nav", "同日披露净值存在冲突"),
    "missing_disclosed_share_nav": ("missing_share_nav", "同份公告的份额净值缺失"),
    "conflicting_yield_shares": ("conflicting_yield", "同一份额的同日收益披露存在冲突"),
    "invalid_yield_shares": ("invalid_yield", "收益字段无效或年化比例与披露百分数不一致"),
    "unverified_yield_share": ("identity", "同一代码的收益记录缺少已核对的披露份额标识"),
}


@dataclass(frozen=True, slots=True)
class _NavDisclosure:
    record_id: int
    disclosure_id: str
    form: str
    share_name: str
    unit_nav: float | None
    accum_nav: float | None

    @property
    def amounts(self) -> tuple[float | None, float | None]:
        return self.unit_nav, self.accum_nav


def request_window(params: dict, label: str = "基金净值") -> tuple[date, date]:
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    daily_cutoff = today if params.get("symbol") else today - timedelta(days=1)
    start = params.get("date") or params.get("start_date")
    end = params.get("date") or params.get("end_date")
    try:
        last = date.fromisoformat(end) if end else daily_cutoff
        first = date.fromisoformat(start) if start else (last - timedelta(days=14) if params.get("symbol") else last)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}日期须使用 YYYY-MM-DD") from exc
    if first > last or last > today:
        raise ValueError(f"{label}区间须按日期先后选取，结束日期不能晚于今天")
    return first, last


def _identity(value) -> str:
    text = str(value)
    return text if re.fullmatch(r"[1-9][0-9]*", text) else ""


def _object_id(value) -> str:
    return _identity(value.get("idStr")) if isinstance(value, dict) else ""


def _classification_code(value) -> str:
    return str(value.get("code") or "") if isinstance(value, dict) else ""


def _bulletin_identity(entry: dict) -> tuple[str, str, str] | None:
    fund_id = _object_id(entry.get("fund"))
    bulletin_id = _object_id(entry.get("uploadInfoDetail"))
    return (fund_id, bulletin_id, entry["valuationDate"]) if fund_id and bulletin_id else None


def _nav_record_identity(entry: dict) -> tuple[str, ...] | None:
    bulletin = _bulletin_identity(entry)
    if bulletin is None:
        return None
    return (*bulletin, str(entry["idStr"]), str(entry.get("code") or ""),
            _classification_code(entry.get("classification")))


def _positive(value) -> float | None:
    number = numeric(value) if type(value) in (int, float, str) else None
    return number if number is not None and number > 0 else None


def _disclosed_decimal(value, *, percentage: bool = False) -> Decimal | None:
    if value is None:
        return None
    text = str(value).strip()
    if text in {"", "-", "--"}:
        return None
    try:
        number = Decimal(text.removesuffix("%") if percentage else text)
    except InvalidOperation as exc:
        raise ValueError("披露值无法解析") from exc
    if not number.is_finite() or not math.isfinite(float(number)):
        raise ValueError("披露值超出有效范围")
    return number


def _disclosed_income(value) -> tuple[Decimal | None, int | None]:
    text = str(value).strip() if value is not None else ""
    match = _INCOME_WITH_DENOMINATOR.fullmatch(text)
    if match:
        amount = _disclosed_decimal(match[1])
        denominator = _INCOME_DENOMINATORS[match[2]]
        if amount is not None and not math.isfinite(float(amount * 10000 / denominator)):
            raise ValueError("折算每万份收益超出有效范围")
        return amount, denominator
    amount = _disclosed_decimal(value)
    return amount, 10000 if amount is not None else None


class CsrcEidProvider(ResearchProvider):
    name = "csrc_eid"
    datasets = ("fund_nav", "fund_money_yield", "fund_filings", "fund_profiles", "fund_managers")
    minimum_interval = 6.0

    def _pages(self, code: str, first: date, last: date, *, fund_type: str = "") -> list[dict]:
        rows, ids = [], set()
        total = None
        page = 0
        while total is None or len(rows) < total[1]:
            page += 1
            offset = len(rows)
            query = {
                "sEcho": page, "iColumns": 5, "iDisplayStart": offset, "iDisplayLength": _PAGE_SIZE,
                "mDataProp_0": "fund1", "mDataProp_1": "fund1", "mDataProp_2": "fund1",
                "mDataProp_3": "fund1", "mDataProp_4": "valuationDate", "fundCode": code,
                "fundType": fund_type, "fundCompanyShortName": "", "fundName": "",
                "startDate": first.isoformat(), "endDate": last.isoformat(),
            }
            payload = self.get_json(
                _API, params={"aoData": json.dumps([{"name": k, "value": v} for k, v in query.items()])},
                headers={"Referer": _PUBLIC_PAGE, "X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
            )
            if not isinstance(payload, dict) or str(payload.get("sEcho")) != str(page):
                raise SourceError(self.name, "invalid_data", "披露接口未确认请求页码，未发布本批净值")
            counts = (payload.get("iTotalRecords"), payload.get("iTotalDisplayRecords"))
            if not all(type(count) is int and count >= 0 for count in counts) or not 0 <= counts[1] <= min(counts[0], _MAX_RECORDS):
                raise SourceError(self.name, "invalid_data", "披露接口返回无效记录总数")
            if total is not None and total != counts:
                raise SourceError(self.name, "invalid_data", "取数期间披露总数变化，请在更新任务中重试")
            total = counts
            received = payload.get("aaData")
            if not isinstance(received, list) or len(received) != min(_PAGE_SIZE, total[1] - offset):
                raise SourceError(self.name, "invalid_data", "披露接口分页条数不符，未发布本批净值")
            for row in received:
                key = _identity(row.get("idStr")) if isinstance(row, dict) else ""
                if not key or key in ids:
                    raise SourceError(self.name, "invalid_data", "披露接口返回重复或无效披露编号，未发布本批净值")
                observation = row.get("valuationDate")
                try:
                    day = date.fromisoformat(observation)
                except (TypeError, ValueError):
                    raise SourceError(self.name, "invalid_data", "披露接口返回无效估值日，未发布本批净值") from None
                if observation != day.isoformat() or not first <= day <= last or (code and row.get("code") != code):
                    raise SourceError(self.name, "invalid_data", "披露接口返回请求范围以外的数据，未发布本批净值")
                ids.add(key)
                rows.append(row)
        return rows

    def fetch(self, dataset: str, params: dict | None = None) -> FetchResult:
        if dataset not in self.datasets:
            return super().fetch(dataset, params)
        params = params or {}
        symbol = params.get("symbol") or ""
        shares = self.config.get("fund_share_symbols", {})
        if dataset == "fund_filings":
            first, last = request_window(params, "基金公告")
            return fetch_fund_filings(self, shares, str(symbol), first, last)
        if dataset in {"fund_profiles", "fund_managers"}:
            first, last = request_window(params, "基金概要")
            archive = self.config.get("archived_fund_summaries")
            if archive:
                through = date.fromisoformat(params["verified_through"]) if "verified_through" in params else last
                return fetch_archived_fund_summaries(self, dataset, archive, shares, through)
            if not (params.get("date") or params.get("start_date")):
                first = last - timedelta(days=365)

            def identity_from_public_nav():
                code = str(symbol).split(".", 1)[0]
                identities = {_object_id(row.get("fund")) for row in self._pages(code, last - timedelta(days=28), last)}
                return next(iter(identities)) if len(identities) == 1 else ""

            return fetch_fund_summary(self, dataset, shares, str(symbol), first, last, identity_from_public_nav)
        match = FUND_SHARE_CODE.fullmatch(str(symbol)) if symbol else None
        code = match[1] if match else ""
        first, last = request_window(params)
        links = self.config.get("fund_nav_registrations", FundNavRegistrations())
        verified_request = dataset == "fund_nav" and any(
            link.code == code and symbol in link.symbols and link.symbols <= shares.get(code, set())
            and first <= link.last_date and link.first_date <= last for link in links.registrations
        )
        if params.get("symbols") or (symbol and (not code or (shares.get(code) != {symbol} and not verified_request))):
            raise SourceError(self.name, "input", "请使用目录中唯一对应的完整基金份额代码")
        if not shares:
            raise SourceError(self.name, "configuration", "请先同步境内公募基金目录，再同步已登记份额的披露数据")
        if not code and first != last:
            raise SourceError(self.name, "input", "全市场基金披露须按单一估值日同步")
        if dataset == "fund_money_yield":
            raw = self._pages(code, first, last, fund_type=_MONEY_MARKET_CATEGORY)
            result = self._normalize_money_yield(raw, shares, first, last)
            result.metadata["market_batch"] = not code
            return result
        raw = self._pages(code, first, last)
        result = self._normalize(raw, shares, first, last, links=links, requested_symbol=symbol)
        if result.metadata["missing_unit_nav_rows"]:
            self._audit_blank_nav(result, raw, shares, code, first, last)
        result.metadata["market_batch"] = not code
        return result

    def _audit_blank_nav(self, result: FetchResult, raw: list[dict], shares: dict, code: str,
                         first: date, last: date) -> None:
        valued_bulletins = {
            _bulletin_identity(entry) for entry in raw
            if _classification_code(entry.get("classification")) not in {"", _FUND_LEVEL_FORM}
            and _positive(entry.get("shareNetValue")) is not None
        } - {None}
        fund_level = 0
        remaining = []
        for entry in raw:
            if entry.get("shareNetValue") not in _MISSING_NAV:
                continue
            if (_classification_code(entry.get("classification")) == _FUND_LEVEL_FORM
                    and _bulletin_identity(entry) in valued_bulletins):
                fund_level += 1
            else:
                remaining.append(entry)
        money_records = set()
        if remaining and any(_bulletin_identity(entry) for entry in remaining):
            try:
                money_rows = self._pages(code, first, last, fund_type=_MONEY_MARKET_CATEGORY)
                for entry in money_rows:
                    fund = entry.get("fund")
                    if not isinstance(fund, dict) or _classification_code(fund.get("fundType")) != _MONEY_MARKET_CATEGORY:
                        raise SourceError(self.name, "invalid_data", "披露接口未确认货币基金类别")
                money_records = {_nav_record_identity(entry) for entry in money_rows
                                 if entry.get("shareNetValue") in _MISSING_NAV} - {None}
                result.metadata["money_market_disclosure_check"] = "verified"
            except SourceError:
                # The filter clarifies blank rows. Already verified NAV still belongs to the original batch.
                result.metadata["money_market_disclosure_check"] = "unavailable"
        unresolved = [entry for entry in remaining if _nav_record_identity(entry) not in money_records]
        result.metadata.update(
            fund_level_companion_nav_rows=fund_level,
            money_market_without_unit_nav_rows=len(remaining) - len(unresolved),
            unresolved_unit_nav_rows=len(unresolved),
        )
        if result.rows and unresolved:
            result.metadata["partial"] = True
            failures = result.metadata["failed_symbols"]
            seen = {item["symbol"] for item in failures}
            for native_code in sorted({str(entry.get("code") or "") for entry in unresolved} - {""}):
                if len(failures) >= 30:
                    break
                symbols = shares.get(native_code, set())
                symbol = next(iter(symbols)) if len(symbols) == 1 else native_code
                if symbol not in seen:
                    failures.append({"symbol": symbol, "category": "missing_unit_nav",
                                     "message": "原披露未提供可核验的单位净值"})
                    seen.add(symbol)

    def _normalize_money_yield(self, raw: list[dict], shares: dict, first: date, last: date) -> FetchResult:
        metadata = {
            "observation_kind": "fund_yield_date", "valuation_start": first.isoformat(), "valuation_end": last.isoformat(),
            "raw_record_count": len(raw), "unregistered_fund_shares": 0, "ambiguous_fund_shares": 0,
            "conflicting_yield_shares": 0, "invalid_yield_shares": 0, "missing_yield_fields": 0,
            "converted_income_rows": 0, "shared_code_class_rows": 0, "unverified_yield_share": 0,
        }
        observations = defaultdict(list)
        invalid = {}
        fund_ids = defaultdict(set)
        for entry in raw:
            code = str(entry.get("code") or "")
            day = entry["valuationDate"]
            fund = entry.get("fund")
            fund_id = _object_id(fund)
            fund_ids[code].add(fund_id)
            reported_shares = _SHARED_MONEY_FUND.get((code, fund_id), {})
            form = _classification_code(entry.get("classification"))
            share_class, share_name = reported_shares.get(form, ("", ""))
            if share_name != str(entry.get("shortName") or "").strip():
                share_class = ""
            currency = str(fund.get("raiseCurrency") or "").upper() if isinstance(fund, dict) else ""
            currency = currency if re.fullmatch(r"[A-Z]{3}", currency) else None
            try:
                income, denominator = _disclosed_income(entry.get("gainPer"))
                rate = _disclosed_decimal(entry.get("yearSevenDayYieldRate"))
                percent = _disclosed_decimal(entry.get("yearSevenDayYieldRatePercent"), percentage=True)
                if rate is not None and percent is not None and rate * 100 != percent:
                    raise ValueError("原始比例与百分比不一致")
                if rate is None and percent is not None:
                    rate = percent / 100
            except ValueError:
                invalid[code, day, share_class] = "invalid_yield_shares"
                continue
            if income is not None or rate is not None:
                if reported_shares and not share_class:
                    invalid.setdefault((code, day, ""), "unverified_yield_share")
                    continue
                observations[code, day, share_class].append(((income, denominator, rate, currency), entry))
            else:
                metadata["missing_yield_fields"] += 1

        rows, failures = [], []
        for code, day, share_class in sorted(observations.keys() | invalid.keys()):
            values = observations.get((code, day, share_class), [])
            symbols = shares.get(code, set())
            field = ""
            if (code, day, share_class) in invalid:
                field = invalid[code, day, share_class]
            elif not symbols:
                field = "unregistered_fund_shares"
            elif len(symbols) != 1 or len(fund_ids[code]) != 1 or "" in fund_ids[code]:
                field = "ambiguous_fund_shares"
            elif len({observation for observation, _ in values}) != 1:
                field = "conflicting_yield_shares"
            if field:
                metadata[field] += 1
                if len(failures) < 30:
                    category, message = _ISSUES[field]
                    failures.append({"symbol": next(iter(symbols)) if len(symbols) == 1 else code,
                                     "category": category, "message": message})
                continue
            (income, denominator, rate, currency), entry = min(values, key=lambda value: int(value[1]["idStr"]))
            fund_id = next(iter(fund_ids[code]))
            income_per_10000 = income * 10000 / denominator if income is not None and denominator else None
            metadata["converted_income_rows"] += int(denominator in {100, 1000000})
            metadata["shared_code_class_rows"] += int(bool(share_class))
            rows.append({
                "symbol": next(iter(symbols)), "native_symbol": code, "date": day, "date_role": "fund_yield_date",
                "value": float(rate) if rate is not None else None,
                "seven_day_annualized_yield": float(rate) if rate is not None else None,
                "income_per_10000": float(income_per_10000) if income_per_10000 is not None else None,
                "source_income_amount": float(income) if income is not None else None,
                "source_income_shares": denominator,
                "unit": "ratio", "income_unit": "source_currency/10000_shares",
                "currency": currency,
                "source_record_id": str(entry["idStr"]), "source_fund_id": fund_id,
                "source_disclosure_id": _object_id(entry.get("uploadInfoDetail")) or None,
                **({"source_share_class": share_class, "source_share_name": entry["shortName"].strip()} if share_class else {}),
                "publication_source": "证监会基金电子披露",
                "source_url": f"http://eid.csrc.gov.cn/fund/disclose/fund_detail.do?fundId={fund_id}",
            })
        metadata.update(partial=bool(failures), failed_symbols=failures)
        return FetchResult(rows, self.name, metadata)

    def _normalize(
        self, raw: list[dict], shares: dict, first: date, last: date, *, links: FundNavRegistrations | None = None,
        requested_symbol: str = "",
    ) -> FetchResult:
        observations: dict[tuple[str, str], list[_NavDisclosure]] = defaultdict(list)
        fund_ids = defaultdict(set)
        links_by_code = defaultdict(list)
        if links:
            for link in links.registrations:
                links_by_code[link.code].append(link)
        metadata = {
            "observation_kind": "fund_nav_date", "valuation_start": first.isoformat(), "valuation_end": last.isoformat(),
            "raw_record_count": len(raw), "missing_unit_nav_rows": 0, "invalid_nav_rows": 0,
            "unregistered_fund_shares": 0, "ambiguous_fund_shares": 0, "conflicting_nav_shares": 0,
            "resolved_fund_level_conflicts": 0, "missing_disclosed_share_nav": 0,
            "verified_nav_registrations": 0, "linked_nav_channels": 0, "unverified_nav_channels": 0,
        }
        for entry in raw:
            code = str(entry.get("code") or "")
            fund_ids[code].add(_object_id(entry.get("fund")))
            unit_nav = _positive(entry.get("shareNetValue"))
            if unit_nav is None:
                field = "missing_unit_nav_rows" if entry.get("shareNetValue") in _MISSING_NAV else "invalid_nav_rows"
                metadata[field] += 1
            form = _classification_code(entry.get("classification"))
            observations[(code, entry["valuationDate"])].append(
                _NavDisclosure(int(entry["idStr"]), _object_id(entry.get("uploadInfoDetail")),
                               form, str(entry.get("shortName") or "").strip(),
                               unit_nav, _positive(entry.get("totalNetValue"))),
            )
        rows, failures = [], []

        def report_issue(field: str, symbol: str) -> None:
            metadata[field] += 1
            if len(failures) < 30:
                reason, message = _ISSUES[field]
                failures.append({"symbol": symbol, "category": reason, "message": message})

        for (code, day), disclosed in sorted(observations.items()):
            records = [record for record in disclosed if record.unit_nav is not None]
            if not records:
                continue
            symbols = shares.get(code, set())
            fund_id = next(iter(fund_ids[code])) if len(fund_ids[code]) == 1 else ""
            registration = None
            if len(symbols) > 1 and fund_id and code in links_by_code:
                observed = date.fromisoformat(day)
                registration = next((
                    link for link in links_by_code[code]
                    if link.fund_id == fund_id and link.symbols <= symbols
                    and link.first_date <= observed <= link.last_date
                    and (not requested_symbol or requested_symbol in link.symbols)
                ), None)
            field = ""
            fund_level_ids = []
            resolved_conflict = False
            if not symbols:
                field = "unregistered_fund_shares"
            elif not fund_id or (len(symbols) != 1 and registration is None):
                field = "ambiguous_fund_shares"
            else:
                bulletins = {record.disclosure_id for record in disclosed}
                forms = {record.form for record in disclosed}
                if len(bulletins) == 1 and "" not in bulletins and forms == {_FUND_LEVEL_FORM, _FIRST_SHARE_CLASS_FORM}:
                    # The same bulletin can report the fund and its share class under the same code.
                    fund_level_ids = sorted(record.record_id for record in disclosed if record.form == _FUND_LEVEL_FORM)
                    resolved_conflict = len({record.amounts for record in records}) > 1
                    records = [record for record in records if record.form == _FIRST_SHARE_CLASS_FORM]
                    if not records:
                        field = "missing_disclosed_share_nav"
            if not field and len({record.amounts for record in records}) != 1:
                field = "conflicting_nav_shares"
            if not field and registration and not all(
                registration.matches(fund_id, record.form, record.share_name) for record in records
            ):
                field = "ambiguous_fund_shares"
            if field:
                report_issue(field, requested_symbol or (next(iter(symbols)) if len(symbols) == 1 else code))
                continue
            record = min(records, key=lambda item: item.record_id)
            row = {
                "symbol": registration.symbol if registration else next(iter(symbols)),
                "native_symbol": code, "date": day, "date_role": "fund_nav_date",
                "value": record.unit_nav, "unit_nav": record.unit_nav, "accum_nav": record.accum_nav, "currency": None,
                "unit": "source_currency/share", "source_record_id": str(record.record_id),
                "source_fund_id": fund_id, "publication_source": "证监会基金电子披露",
                "source_url": _PUBLIC_PAGE,
            }
            if record.disclosure_id:
                row["source_disclosure_id"] = record.disclosure_id
            if fund_level_ids:
                row.update(source_nav_scope="share_class",
                           source_fund_level_record_ids=[str(record_id) for record_id in fund_level_ids])
            if registration:
                row["nav_registration_evidence"] = registration.model_dump(mode="json")
                metadata["verified_nav_registrations"] += 1
                metadata["linked_nav_channels"] += int(registration.listed_symbol is not None)
                if not requested_symbol:
                    for unverified in sorted(symbols - registration.symbols):
                        report_issue("unverified_nav_channels", unverified)
            metadata["resolved_fund_level_conflicts"] += int(resolved_conflict)
            rows.append(row)
        metadata["partial"] = bool(failures or metadata["invalid_nav_rows"])
        metadata["failed_symbols"] = failures
        return FetchResult(rows, self.name, metadata)
