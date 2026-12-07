"""Net asset values as disclosed by fund managers on the CSRC platform."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .base import FetchResult, ResearchProvider, SourceError, numeric

_PUBLIC_PAGE = "http://eid.csrc.gov.cn/fund/disclose/index.html"
_API = "http://eid.csrc.gov.cn/fund/disclose/getPublicFundJZInfoMore.do"
_PAGE_SIZE = 2000
_MAX_RECORDS = 100000
FUND_SHARE_CODE = re.compile(r"([0-9]{6})\.(OF|SH|SZ)")
_FUND_LEVEL_FORM = "2030-1030"
_FIRST_SHARE_CLASS_FORM = "2030-1010"
_ISSUES = {
    "unregistered_fund_shares": ("identity", "披露代码无法唯一对应基金份额"),
    "ambiguous_fund_shares": ("identity", "披露代码无法唯一对应基金份额"),
    "conflicting_nav_shares": ("conflicting_nav", "同日披露净值存在冲突"),
    "missing_disclosed_share_nav": ("missing_share_nav", "同份公告的份额净值缺失"),
}


@dataclass(frozen=True, slots=True)
class _NavDisclosure:
    record_id: int
    disclosure_id: str
    form: str
    unit_nav: float | None
    accum_nav: float | None

    @property
    def amounts(self) -> tuple[float | None, float | None]:
        return self.unit_nav, self.accum_nav


def request_window(params: dict) -> tuple[date, date]:
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    daily_cutoff = today if params.get("symbol") else today - timedelta(days=1)
    start = params.get("date") or params.get("start_date")
    end = params.get("date") or params.get("end_date")
    try:
        last = date.fromisoformat(end) if end else daily_cutoff
        first = date.fromisoformat(start) if start else (last - timedelta(days=14) if params.get("symbol") else last)
    except (TypeError, ValueError) as exc:
        raise ValueError("基金净值日期须使用 YYYY-MM-DD") from exc
    if first > last or last > today:
        raise ValueError("基金净值区间须按日期先后选取，结束日期不能晚于今天")
    return first, last


def _identity(value) -> str:
    text = str(value)
    return text if re.fullmatch(r"[1-9][0-9]*", text) else ""


def _object_id(value) -> str:
    return _identity(value.get("idStr")) if isinstance(value, dict) else ""


def _positive(value) -> float | None:
    number = numeric(value) if type(value) in (int, float, str) else None
    return number if number is not None and number > 0 else None


class CsrcEidProvider(ResearchProvider):
    name = "csrc_eid"
    datasets = ("fund_nav",)
    minimum_interval = 6.0

    def _pages(self, code: str, first: date, last: date) -> list[dict]:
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
                "fundType": "", "fundCompanyShortName": "", "fundName": "",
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
        match = FUND_SHARE_CODE.fullmatch(str(symbol)) if symbol else None
        code = match[1] if match else ""
        if params.get("symbols") or (symbol and (not code or shares.get(code) != {symbol})):
            raise SourceError(self.name, "input", "请使用目录中唯一对应的完整基金份额代码")
        if not shares:
            raise SourceError(self.name, "configuration", "请先同步境内公募基金目录，再同步已登记份额的净值")
        first, last = request_window(params)
        if not code and first != last:
            raise SourceError(self.name, "input", "全市场基金净值须按单一估值日同步")
        raw = self._pages(code, first, last)
        return self._normalize(raw, shares, first, last)

    def _normalize(self, raw: list[dict], shares: dict, first: date, last: date) -> FetchResult:
        observations: dict[tuple[str, str], list[_NavDisclosure]] = defaultdict(list)
        fund_ids = defaultdict(set)
        metadata = {
            "observation_kind": "fund_nav_date", "valuation_start": first.isoformat(), "valuation_end": last.isoformat(),
            "raw_record_count": len(raw), "missing_unit_nav_rows": 0, "invalid_nav_rows": 0,
            "unregistered_fund_shares": 0, "ambiguous_fund_shares": 0, "conflicting_nav_shares": 0,
            "resolved_fund_level_conflicts": 0, "missing_disclosed_share_nav": 0,
        }
        for entry in raw:
            code = str(entry.get("code") or "")
            fund_ids[code].add(_object_id(entry.get("fund")))
            unit_nav = _positive(entry.get("shareNetValue"))
            if unit_nav is None:
                field = "missing_unit_nav_rows" if entry.get("shareNetValue") in (None, "", "-", "--") else "invalid_nav_rows"
                metadata[field] += 1
            classification = entry.get("classification")
            form = str(classification.get("code") or "") if isinstance(classification, dict) else ""
            observations[(code, entry["valuationDate"])].append(
                _NavDisclosure(int(entry["idStr"]), _object_id(entry.get("uploadInfoDetail")),
                               form, unit_nav, _positive(entry.get("totalNetValue"))),
            )
        rows, failures = [], []
        for (code, day), disclosed in sorted(observations.items()):
            records = [record for record in disclosed if record.unit_nav is not None]
            if not records:
                continue
            symbols = shares.get(code, set())
            field = ""
            fund_level_ids = []
            resolved_conflict = False
            if not symbols:
                field = "unregistered_fund_shares"
            elif len(symbols) != 1 or len(fund_ids[code]) != 1 or "" in fund_ids[code]:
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
            if field:
                metadata[field] += 1
                if len(failures) < 30:
                    reason, message = _ISSUES[field]
                    failures.append({
                        "symbol": next(iter(symbols)) if len(symbols) == 1 else code,
                        "category": reason, "message": message,
                    })
                continue
            record = min(records, key=lambda item: item.record_id)
            row = {
                "symbol": next(iter(symbols)), "native_symbol": code, "date": day, "date_role": "fund_nav_date",
                "value": record.unit_nav, "unit_nav": record.unit_nav, "accum_nav": record.accum_nav, "currency": None,
                "unit": "source_currency/share", "source_record_id": str(record.record_id),
                "source_fund_id": next(iter(fund_ids[code])), "publication_source": "证监会基金电子披露",
                "source_url": _PUBLIC_PAGE,
            }
            if record.disclosure_id:
                row["source_disclosure_id"] = record.disclosure_id
            if fund_level_ids:
                row.update(source_nav_scope="share_class",
                           source_fund_level_record_ids=[str(record_id) for record_id in fund_level_ids])
            metadata["resolved_fund_level_conflicts"] += int(resolved_conflict)
            rows.append(row)
        metadata["partial"] = bool(failures or metadata["invalid_nav_rows"])
        metadata["failed_symbols"] = failures
        return FetchResult(rows, self.name, metadata)
