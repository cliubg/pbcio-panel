"""Official US exchange-listed security directory, with explicit security types."""

from __future__ import annotations

import csv
import io
import re
from datetime import UTC, datetime
from typing import Any
from xml.etree import ElementTree

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric

_NON_COMMON = re.compile(
    r"preferred|preference|\bpfd\b|\bwarrants?\b|\brights?\b|\bunits?\b|"
    r"\bnotes?\b|\bdebentures?\b|\bbonds?\b|"
    r"depositary shares.*(?:interest|preferred)|"
    r"closed.end|fund.*(?:beneficial interest|common shares)|"
    r"exchange.traded|\betns?\b|\bSTRATS\b|\bCorTS\b|"
    r"structured repackaged asset.backed trust securities|synthetic fixed.income",
    re.IGNORECASE,
)
_COMMON = re.compile(
    r"common (?:stock|share)|ordinary shares?|capital stock|"
    r"class [a-z].*?(?:stock|shares)|beneficial interest|new york registry shares|\bREIT\b",
    re.IGNORECASE,
)
_ADR = re.compile(r"American Depositary|American Depository|\bADR\b|\bADS\b", re.I)
_REIT = re.compile(r"\bREIT\b|Real Estate Investment Trust", re.I)
_NON_EQUITY_SIGNATURES = {
    ("CCZ", "Comcast Holdings ZONES"): {
        "security_type": "exchangeable_subordinated_debenture",
        "reference": "https://www.sec.gov/Archives/edgar/data/22301/000110465905043906/a05-16060_18k.htm",
    },
}


def parse_directory(text: str, directory: str) -> tuple[list[dict[str, Any]], str]:
    rows = []
    created_at = ""
    lines = text.splitlines()
    if not lines:
        raise SourceError("nasdaq", "invalid_data", "Nasdaq 标的目录为空")
    header = lines[0].split("|")
    if "Security Name" not in header:
        raise SourceError("nasdaq", "invalid_data", "Nasdaq 标的目录缺少名称列")
    for row in csv.DictReader(io.StringIO(text), delimiter="|"):
        symbol = row.get("Symbol") or row.get("ACT Symbol") or ""
        if symbol.startswith("File Creation Time"):
            created_at = symbol.partition(":")[2].strip()
            continue
        if not symbol or row.get("Test Issue") != "N" or row.get("ETF") == "Y":
            continue
        name = str(row.get("Security Name") or "").strip()
        if (symbol, name) in _NON_EQUITY_SIGNATURES:
            continue
        # Nasdaq publishes '$' as the ACT preferred-security suffix. Nasdaq's
        # five-character P suffix identifies a first preferred issue, provided
        # the name also states depositary shares rather than a conflicting
        # ordinary-security description.
        if directory == "otherlisted" and "$" in symbol:
            continue
        if (directory == "nasdaqlisted" and len(symbol) == 5 and symbol.endswith("P")
                and re.search(r"depositary shares", name, re.I) and not _COMMON.search(name)):
            continue
        name_type_conflict = bool(re.search(r"\bpfd\b.*?\bordinary shares?\b", name, re.I))
        if _NON_COMMON.search(name) and not name_type_conflict:
            continue
        if name_type_conflict:
            security_type = "unclassified"
        elif _ADR.search(name):
            security_type = "adr"
        elif _REIT.search(name):
            security_type = "reit"
        elif _COMMON.search(name):
            security_type = "common"
        else:
            security_type = "unclassified"
        exchange_code = str(row.get("Exchange") or "") if directory != "nasdaqlisted" else "Q"
        exchange = "NASDAQ" if directory == "nasdaqlisted" else {
            "A": "NYSE American", "N": "NYSE", "P": "NYSE Arca",
            "Z": "Cboe BZX", "V": "IEX", "L": "LTSE",
            # Nasdaq DTN2026-10 / UTP2026-13: TXSE, distinct from NYSE Texas.
            "F": "Texas Stock Exchange",
        }.get(exchange_code, exchange_code)
        rows.append({
            "symbol": f"{symbol}.US",
            "native_symbol": symbol,
            "name": name,
            "market": "US",
            "asset_type": "stock",
            "type": security_type,
            "exchange": exchange,
            "exchange_code": exchange_code,
            "exchange_definition_source": (
                "https://www.nasdaqtrader.com/TraderNews.aspx?id=DTN2026-10"
                if exchange_code == "F" else "https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs"
            ),
            "currency": "USD",
            "source": "nasdaq",
            "directory": directory,
            "classification_basis": "official_security_name",
            "cqs_symbol": row.get("CQS Symbol"), "nasdaq_symbol": row.get("NASDAQ Symbol"),
            "classification_status": "source_name_conflict_requires_verification" if name_type_conflict else "source_name_classification",
        })
    return rows, created_at


class NasdaqProvider(ResearchProvider):
    name = "nasdaq"
    datasets = ("catalog", "trading_status", "daily")
    minimum_interval = 0.8

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        if dataset == "trading_status":
            return self._trading_status(dict(params or {}))
        if dataset == "daily":
            return self._daily(dict(params or {}))
        if dataset != "catalog":
            raise SourceError(self.name, "unsupported", "Nasdaq 目录源仅提供证券目录")
        params = params or {}
        rows_by_symbol: dict[str, dict[str, Any]] = {}
        dates = {}
        rejected = 0
        unclassified = 0
        for directory in ("nasdaqlisted", "otherlisted"):
            url = f"https://www.nasdaqtrader.com/dynamic/SymDir/{directory}.txt"
            rows, created_at = parse_directory(self.request("GET", url).text, directory)
            dates[directory] = created_at
            for row in rows:
                if row["type"] == "unclassified":
                    unclassified += 1
                    if not params.get("include_unclassified", True):
                        rejected += 1
                        continue
                rows_by_symbol[row["symbol"]] = row
        rows = sorted(rows_by_symbol.values(), key=lambda row: row["symbol"])
        return self.result(
            rows, directory_created_at=dates, unclassified_excluded=rejected,
            unclassified_count=unclassified,
            scope="US national-exchange common stock/ADR/REIT by official security name",
            screening_version="nasdaq-security-v3",
            symbology_reference="https://www.nasdaqtrader.com/trader.aspx?id=CQSsymbolconvention",
            name_bound_type_exclusion_rules=[{
                "symbol": symbol + ".US", "exact_security_name": name, **details,
            } for (symbol, name), details in _NON_EQUITY_SIGNATURES.items()],
        )

    def _trading_status(self, params: dict[str, Any]) -> FetchResult:
        url = "https://www.nasdaqtrader.com/rss.aspx?feed=tradehalts"
        response = self.request("GET", url)
        try:
            document = ElementTree.fromstring(response.content)
        except ElementTree.ParseError:
            raise SourceError(self.name, "invalid_data", "Nasdaq 停牌 RSS 格式无效") from None
        identity = " ".join(document.findtext(path) or "" for path in (
            "./channel/title", "./channel/description",
        ))
        if document.tag != "rss" or not re.search(r"trad(?:e|ing)\s*halts", identity, re.I):
            raise SourceError(self.name, "invalid_data", "响应并非 Nasdaq 官方当前停牌 RSS")
        declared = document.findtext("./channel/{http://www.nasdaqtrader.com/}numItems")
        if declared is not None and (not declared.isdigit() or int(declared) != len(list(document.iter("item")))):
            raise SourceError(self.name, "coverage", "Nasdaq 停牌 RSS 记录不完整，未清除任何既有状态")
        observed = datetime.now(UTC)
        rows = []
        for item in document.iter("item"):
            fields = {node.tag.rsplit("}", 1)[-1].lower(): (node.text or "").strip() for node in item}
            native = fields.get("issuesymbol")
            if not native:
                continue
            halted = fields.get("haltdate")
            resumed = fields.get("resumptiondate")
            def stamp(value: str | None) -> str | None:
                if not value:
                    return None
                try:
                    return datetime.strptime(value, "%m/%d/%Y").date().isoformat()
                except ValueError:
                    raise SourceError(self.name, "date_contract", "Nasdaq 交易状态日期格式无效") from None

            halt_date, resumption_date = stamp(halted), stamp(resumed)
            symbol = native + ".US"
            rows.append({
                "symbol": symbol, "native_symbol": native, "name": fields.get("issuename"),
                "date": observed.date().isoformat(), "observation_timezone": "UTC",
                "status_observed_at": observed.isoformat(), "halt_start_date": halt_date,
                "halt_time": fields.get("halttime"), "halt_timezone": "America/New_York",
                "resumption_date": resumption_date, "reason_code": fields.get("reasoncode"),
                "status": "halted" if not resumption_date else "resumed",
                "halted": not bool(resumption_date), "observed_at": observed.isoformat(),
                "market": "US", "asset_type": "stock", "source": self.name,
                "source_url": url, "source_fields": fields,
                "record_id": f"{symbol}|{halt_date}|{observed.date().isoformat()}",
            })
        total = len(rows)
        latest = {}
        for row in rows:
            previous = latest.get(row["symbol"])
            if previous is None or (row["halt_start_date"] or "", row["halt_time"] or "") > (
                previous["halt_start_date"] or "", previous["halt_time"] or "",
            ):
                latest[row["symbol"]] = row
        requested = params.get("symbols") or ([params["symbol"]] if params.get("symbol") else [])
        if requested:
            if not isinstance(requested, list) or len(requested) > 10000:
                raise SourceError(self.name, "input", "交易状态每批最多查询一万个明确代码")
            rows = []
            for symbol in dict.fromkeys(str(value) for value in requested):
                if not re.fullmatch(r"[A-Za-z0-9.\-]+\.US", symbol):
                    raise SourceError(self.name, "input", "交易状态需要有效的美股平台代码")
                rows.append(latest.get(symbol) or {
                    "symbol": symbol, "native_symbol": symbol.removesuffix(".US"),
                    "date": observed.date().isoformat(), "observation_timezone": "UTC",
                    "observed_at": observed.isoformat(), "status_observed_at": observed.isoformat(),
                    "status": "not_reported_halted", "halted": False,
                    "halt_start_date": None, "resumption_date": None, "reason_code": None,
                    "status_basis": "not_present_in_current_official_halt_feed",
                    "market": "US", "asset_type": "stock", "source": self.name,
                    "source_url": url, "record_id": f"{symbol}|not_halted|{observed.date().isoformat()}",
                })
        else:
            rows = list(latest.values())
        return self.result(rows, source_url=url, observed_at=observed.isoformat(),
                           status_scope="publisher_current_halt_feed", source_feed_records=total,
                           source_feed_published_at=document.findtext("./channel/pubDate"),
                           absence_is_not_exact_resumption_date=True,
                           requested_symbols_receive_explicit_status=True)

    def _daily(self, params: dict[str, Any]) -> FetchResult:
        requested = params.get("symbols") or ([params["symbol"]] if params.get("symbol") else [])
        if not isinstance(requested, list) or not requested or len(requested) > 25:
            raise SourceError(self.name, "input", "Nasdaq 美股历史每批请选择一至二十五个代码")
        start, end = iso_date(params.get("start_date")), iso_date(params.get("end_date"))
        if not start or not end or start > end:
            raise SourceError(self.name, "input", "Nasdaq 美股历史需要明确有效的起止日期")
        rows, failures = [], []
        for symbol in dict.fromkeys(str(value) for value in requested):
            if not re.fullmatch(r"[A-Za-z0-9.\-]+\.US", symbol):
                failures.append({"symbol": symbol, "category": "unsupported_market"})
                continue
            native = symbol.removesuffix(".US")
            url = f"https://api.nasdaq.com/api/quote/{native}/historical"
            try:
                payload = self.get_json(url, params={
                    "assetclass": "stocks", "fromdate": start, "todate": end, "limit": 5000,
                })
                data = payload.get("data")
                if payload.get("status", {}).get("rCode") != 200 or not isinstance(data, dict):
                    raise SourceError(self.name, "unavailable", "Nasdaq 历史服务未返回可用数据")
                if str(data.get("symbol") or "").upper() != native.upper():
                    raise SourceError(self.name, "identity", "Nasdaq 历史响应与证券不一致")
                records = (data.get("tradesTable") or {}).get("rows") or []
                total = int(data.get("totalRecords") or 0)
                if total != len(records):
                    raise SourceError(self.name, "pagination", "Nasdaq 历史未完整返回，请缩短日期区间")
                fetched = normalize_nasdaq_history(records, symbol)
                if not fetched:
                    failures.append({"symbol": symbol, "category": "empty"})
                rows.extend(row for row in fetched if start <= row["date"] <= end)
            except SourceError as error:
                failures.append({"symbol": symbol, "category": error.category})
        return self.result(rows, failed_symbols=failures, partial=bool(failures),
                           price_basis="source_adjustment_basis_unverified",
                           source_scope="Nasdaq_public_historical_quotes_service")


def normalize_nasdaq_history(records: list[dict[str, Any]], symbol: str) -> list[dict[str, Any]]:
    rows = []
    for item in records:
        try:
            stamp = datetime.strptime(str(item.get("date") or ""), "%m/%d/%Y").date().isoformat()
        except ValueError:
            raise SourceError("nasdaq", "date_contract", "Nasdaq 历史交易日格式无效") from None
        values = {
            field: numeric(str(item.get(field) or "").replace("$", "").replace(",", ""))
            for field in ("open", "high", "low", "close", "volume")
        }
        if values["close"] is None:
            continue
        rows.append({
            "symbol": symbol, "native_symbol": symbol.removesuffix(".US"), "date": stamp,
            **values, "amount": None, "currency": "USD", "volume_unit": "shares",
            "market": "US", "asset_type": "stock", "source": "nasdaq",
            "price_basis": "source_adjustment_basis_unverified", "frequency": "daily",
            "raw_quote_ohlc": {key: values[key] for key in ("open", "high", "low", "close")},
            "source_url": "https://www.nasdaq.com/market-activity/stocks/" + symbol.removesuffix(".US").lower() + "/historical",
        })
    return sorted(rows, key=lambda row: row["date"])
