"""Official yield curves and macro series, retaining native definitions and frequencies."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from typing import Any
from xml.etree import ElementTree

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric, resolve_secret
from .chinabond_cdb import CDB_NAME, CDB_SYMBOL, fetch_cdb_annual

FRED_SERIES = {
    "DGS1": ("美国国债1年恒定期限收益率", "percent", "daily", "USD"),
    "DGS2": ("美国国债2年恒定期限收益率", "percent", "daily", "USD"),
    "DGS5": ("美国国债5年恒定期限收益率", "percent", "daily", "USD"),
    "DGS10": ("美国国债10年恒定期限收益率", "percent", "daily", "USD"),
    "DGS30": ("美国国债30年恒定期限收益率", "percent", "daily", "USD"),
    "DEXCHUS": ("美元兑人民币纽约中午买入价", "CNY/USD", "daily", "CNY"),
    "DCOILWTICO": ("EIA WTI库欣现货", "USD/barrel", "daily", "USD"),
    "DCOILBRENTEU": ("EIA Brent欧洲现货", "USD/barrel", "daily", "USD"),
    "HXC.US": ("纳斯达克中国金龙", "index_points", "daily", None),
}
FRED_ALIASES = {"HXC.US": "NASDAQHXC"}
H10_CNY_URL = "https://www.federalreserve.gov/releases/h10/hist/dat00_ch.htm"
H10_CNY_BOARD_ID = "RXI_N.B.CH"


class FredProvider(ResearchProvider):
    name = "fred"
    datasets = ("catalog", "series", "daily")

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = params or {}
        if dataset == "catalog":
            if params.get("search_text"):
                key = resolve_secret(self.config, "api_key")
                if not key:
                    raise SourceError(self.name, "credential", "请配置已有 FRED API Key")
                payload = self.get_json("https://api.stlouisfed.org/fred/series/search", params={
                    "api_key": key, "file_type": "json", "search_text": params["search_text"],
                    "limit": min(1000, max(1, int(params.get("limit", 100)))),
                })
                records = payload.get("seriess")
                if not isinstance(records, list):
                    raise SourceError(self.name, "invalid_data", "FRED 指标发现结果格式无效")
                return self.result([{
                    **item, "symbol": item["id"], "name": item.get("title"),
                    "asset_type": "index" if params.get("asset_type") == "index" else "series",
                    "unit": item.get("units"), "frequency": item.get("frequency"),
                    "market": params.get("market") or "GLOBAL",
                    "source_url": f"https://fred.stlouisfed.org/series/{item['id']}",
                } for item in records], scope="FRED_official_search_results", source_total=payload.get("count"))
            return self.result([{
                "symbol": code, "native_symbol": FRED_ALIASES.get(code, code),
                "name": details[0], "asset_type": "index" if code in FRED_ALIASES else "series",
                "type": "theme" if code in FRED_ALIASES else "yield" if code.startswith("DGS") else "macro",
                "unit": details[1], "frequency": details[2], "currency": details[3],
                "market": "US", "source": "fred",
            } for code, details in FRED_SERIES.items()])
        if dataset not in ("series", "daily"):
            raise SourceError(self.name, "unsupported", "FRED 不支持该数据集")
        key = resolve_secret(self.config, "api_key")
        if not key:
            raise SourceError(self.name, "credential", "请配置已有 FRED API Key")
        requested_symbol = str(params.get("symbol") or "")
        code = str(params.get("series_id") or FRED_ALIASES.get(requested_symbol, requested_symbol))
        if requested_symbol in FRED_ALIASES and code != FRED_ALIASES[requested_symbol]:
            raise SourceError(self.name, "identity", "FRED 原指数代码与已核实映射不一致")
        output_symbol = str(params.get("symbol") or code)
        if not re.fullmatch(r"[A-Za-z0-9_]+", code):
            raise SourceError(self.name, "input", "FRED 序列代码无效")
        supplement = dataset == "series" and code == output_symbol == "DEXCHUS" and self.config.get("official_h10_gap_fill") is True
        details = FRED_SERIES.get(code, (code, params.get("unit", "value"), params.get("frequency", "reported"), None))
        index_definition = None
        if dataset == "daily":
            definitions = self.get_json("https://api.stlouisfed.org/fred/series", params={
                "series_id": code, "api_key": key, "file_type": "json",
            }).get("seriess")
            if not isinstance(definitions, list) or len(definitions) != 1 or definitions[0].get("id") != code:
                raise SourceError(self.name, "identity", "FRED 指数元数据与所选序列不符")
            index_definition = definitions[0]
            if not str(index_definition.get("units", "")).lower().startswith("index"):
                raise SourceError(self.name, "unit", "FRED 日收盘适配只接受明确指数点位")
            if index_definition.get("frequency_short") != "D":
                raise SourceError(self.name, "frequency", "FRED 来源并非日频指数，未转换为日线")
            details = (index_definition.get("title", code), "index_points", "daily", None)
        query = {"series_id": code, "api_key": key, "file_type": "json", "limit": 100_000}
        if params.get("start_date"):
            query["observation_start"] = params["start_date"]
            if supplement:
                requested_start = date.fromisoformat(str(params["start_date"]))
                lookback = min(14, (requested_start - date.min).days)
                query["observation_start"] = (requested_start - timedelta(days=lookback)).isoformat()
        if params.get("end_date"):
            query["observation_end"] = params["end_date"]
        data = self.get_json("https://api.stlouisfed.org/fred/series/observations", params=query)
        if "observations" not in data:
            raise SourceError(self.name, "invalid_data", "FRED 缺少观测列表")
        rows = []
        for item in data["observations"]:
            value = numeric(item.get("value"))
            if value is None:
                continue
            rows.append({
                "symbol": output_symbol, "native_symbol": code,
                "date": iso_date(item["date"]), "value": value,
                "name": details[0], "unit": details[1], "frequency": details[2],
                "currency": details[3], "market": "US",
                "realtime_start": item.get("realtime_start"),
                "realtime_end": item.get("realtime_end"),
                "source_url": f"https://fred.stlouisfed.org/series/{code}",
            })
        if index_definition:
            for row in rows:
                row.update({
                    "close": row["value"], "open": None, "high": None, "low": None,
                    "volume": None, "amount": None, "asset_type": "index",
                    "native_symbol": code, "price_basis": "price_index" if code == "NASDAQHXC" else
                    "total_return_index" if "total return" in str(index_definition.get("title", "")).lower()
                    else "index_return_basis_unverified",
                    "return_basis_evidence": "verified_original_Nasdaq_Golden_Dragon_China_price_index"
                    if code == "NASDAQHXC" else "explicit_total_return_in_source_title"
                    if "total return" in str(index_definition.get("title", "")).lower()
                    else "index_level_and_frequency_verified_but_return_variant_not_stated",
                    "source_index_base": index_definition.get("units"),
                })
        official = {}
        if supplement:
            rows, official = self._supply_h10_gap(rows, params, details)
        return self.result(rows, requested_series=code, **official,
                           **({"source_definition": index_definition, "price_fields_available": ["close"]}
                              if index_definition else {}))

    def _supply_h10_gap(self, rows: list[dict], params: dict, details: tuple) -> tuple[list[dict], dict]:
        start = date.fromisoformat(str(params.get("start_date") or date.min))
        end = date.fromisoformat(str(params.get("end_date") or date.today()))
        first_key, last_key = start.isoformat(), end.isoformat()
        primary = {row["date"]: row for row in rows}
        selected = {stamp: row for stamp, row in primary.items() if first_key <= stamp <= last_key}
        if not primary:
            return list(selected.values()), {}
        latest = date.fromisoformat(max(primary))
        # This channel addresses release lag. Older history still comes through FRED.
        cutoff = min(end, latest + timedelta(days=14))
        first_gap = max(start, latest + timedelta(days=1))
        gap_days = [day.isoformat() for offset in range((cutoff - first_gap).days + 1)
                    if (day := first_gap + timedelta(days=offset)).weekday() < 5]
        if not gap_days:
            return list(selected.values()), {}
        release, history = parse_h10_cny_history(self.request("GET", H10_CNY_URL).text)
        pending = [stamp for stamp in gap_days if stamp in history]
        if not pending:
            return list(selected.values()), {}
        common = sorted(primary.keys() & history.keys())[-10:]
        if len(common) < 3 or any(not math.isclose(primary[stamp]["value"], history[stamp], rel_tol=0, abs_tol=1e-8) for stamp in common):
            raise SourceError(self.name, "identity", "美联储 H.10 与 FRED 重叠日期不足三天或数值不一致，未执行补齐")
        for stamp in pending:
            selected[stamp] = {
                "symbol": "DEXCHUS", "native_symbol": "DEXCHUS", "date": stamp,
                "value": history[stamp], "name": details[0], "unit": details[1],
                "frequency": details[2], "currency": details[3], "market": "US",
                "source_url": H10_CNY_URL, "source_release_date": release,
                "publication_source": "Federal Reserve Board H.10", "board_series_id": H10_CNY_BOARD_ID,
            }
        return [selected[stamp] for stamp in sorted(selected)], {
            "official_h10_release_date": release, "official_h10_added_dates": pending,
            "official_h10_overlap_dates": common,
        }


TREASURY_CURVE_SYMBOL = "UST.US"
TREASURY_TERMS = {
    "BC_1MONTH": (1 / 12, "1M"), "BC_1_5MONTH": (1.5 / 12, "1.5M"),
    "BC_2MONTH": (2 / 12, "2M"),
    "BC_3MONTH": (0.25, "3M"), "BC_4MONTH": (1 / 3, "4M"),
    "BC_6MONTH": (0.5, "6M"), "BC_1YEAR": (1, "1Y"),
    "BC_2YEAR": (2, "2Y"), "BC_3YEAR": (3, "3Y"),
    "BC_5YEAR": (5, "5Y"), "BC_7YEAR": (7, "7Y"),
    "BC_10YEAR": (10, "10Y"), "BC_20YEAR": (20, "20Y"),
    "BC_30YEAR": (30, "30Y"),
}


def parse_treasury_xml(content: str) -> list[dict[str, Any]]:
    try:
        document = ElementTree.fromstring(content)
    except ElementTree.ParseError as exc:
        raise SourceError("treasury", "invalid_data", "美国财政部收益率 XML 格式无效") from exc
    output = []
    for properties in document.iter():
        if properties.tag.rsplit("}", 1)[-1] != "properties":
            continue
        data = {node.tag.rsplit("}", 1)[-1]: node.text for node in properties}
        observation_date = iso_date(data.get("NEW_DATE"))
        if not observation_date:
            continue
        for key, (years, tenor) in TREASURY_TERMS.items():
            value = numeric(data.get(key))
            if value is not None:
                output.append({
                    "symbol": TREASURY_CURVE_SYMBOL, "date": observation_date, "value": value / 100,
                    "raw_value_percent": value,
                    "name": f"美国财政部国债平价收益率 {tenor}",
                    "term_years": years, "tenor": tenor, "curve": "UST",
                    "unit": "ratio", "frequency": "daily", "currency": "USD",
                    "market": "US", "yield_type": "par_yield", "curve_provider": "US Treasury",
                    "source": "treasury",
                    "record_id": f"{TREASURY_CURVE_SYMBOL}|{observation_date}|{years:g}",
                })
    return output


class TreasuryProvider(ResearchProvider):
    name = "treasury"
    datasets = ("yield_curve", "series", "catalog")

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = params or {}
        if dataset == "catalog":
            return self.result([{
                "symbol": TREASURY_CURVE_SYMBOL, "name": "美国财政部国债平价收益率曲线",
                "asset_type": "series", "type": "yield", "market": "US",
                "available_terms_years": [years for years, _ in TREASURY_TERMS.values()],
                "currency": "USD", "unit": "ratio", "yield_type": "par_yield",
                "frequency": "daily", "curve_provider": "US Treasury",
                "source_url": "https://home.treasury.gov/resource-center-data-chart-center/interest-rates",
            }])
        if dataset not in ("yield_curve", "series"):
            raise SourceError(self.name, "unsupported", "美国财政部源仅提供收益率曲线")
        end = date.fromisoformat(str(params.get("end_date") or params.get("date") or date.today()))
        start = date.fromisoformat(str(params.get("start_date") or params.get("date") or f"{end.year}-01-01"))
        if end < start or end.year - start.year > 35:
            raise SourceError(self.name, "input", "收益率请求日期区间无效")
        rows = []
        url = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
        if (start.year, start.month) == (end.year, end.month):
            windows = [{"field_tdr_date_value_month": start.strftime("%Y%m")}]
        else:
            windows = [{"field_tdr_date_value": str(year)} for year in range(start.year, end.year + 1)]
        for window in windows:
            response = self.request("GET", url, params={
                "data": "daily_treasury_yield_curve", **window,
            })
            rows.extend(parse_treasury_xml(response.text))
        symbol = params.get("symbol")
        rows = [row for row in rows if start.isoformat() <= row["date"] <= end.isoformat()
                and (not symbol or row["symbol"] == symbol)]
        return self.result(rows, yield_type="par_yield", curve_provider="US Treasury", source_url=url)


class TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._row = []
        if tag in ("td", "th"):
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None
        if tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def parse_h10_cny_history(content: str) -> tuple[str, dict[str, float]]:
    release = re.search(r"Release Date:\s*(?:[A-Za-z]+,\s*)?([A-Za-z]+ \d{1,2}, \d{4})", content)
    if (not release or "Historical Rates for the Chinese Renminbi" not in content
            or "Rates in Chinese yuan per U.S. dollar" not in content):
        raise SourceError("fred", "identity", "未识别美联储 H.10 人民币日序列及单位")
    release_date = datetime.strptime(release.group(1), "%B %d, %Y").date()
    parser = TableParser()
    parser.feed(content)
    history = {}
    for row in parser.rows:
        if len(row) != 2 or not re.fullmatch(r"\d{1,2}-[A-Z]{3}-\d{2}", row[0]):
            continue
        stamp = datetime.strptime(row[0], "%d-%b-%y").date()
        if row[1] == "ND":
            continue
        value = numeric(row[1])
        if stamp > release_date or value is None or not math.isfinite(value) or value <= 0:
            raise SourceError("fred", "invalid_data", "美联储 H.10 人民币日序列含无效观察日或数值")
        key = stamp.isoformat()
        if key in history and history[key] != value:
            raise SourceError("fred", "invalid_data", "美联储 H.10 同日出现不同值")
        history[key] = value
    if not history:
        raise SourceError("fred", "invalid_data", "美联储 H.10 未返回可用的人民币日数据")
    return release_date.isoformat(), history


class FederalReserveH10Provider(ResearchProvider):
    name = "fed_h10"
    datasets = ("catalog", "series")
    minimum_interval = 1.0

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = params or {}
        symbol = str(params.get("symbol") or "DEXCHUS")
        identifier = params.get("series_id") or symbol
        if symbol != "DEXCHUS" or identifier not in (symbol, H10_CNY_BOARD_ID):
            raise SourceError(self.name, "identity", "当前只登记了纽约中午的人民币汇率序列 DEXCHUS")
        name, unit, frequency, currency = FRED_SERIES[symbol]
        definition = {
            "symbol": symbol, "native_symbol": H10_CNY_BOARD_ID, "name": name,
            "unit": unit, "frequency": frequency, "currency": currency, "market": "US",
            "asset_type": "series", "source_url": H10_CNY_URL,
            "publication_source": "Federal Reserve Board H.10", "board_series_id": H10_CNY_BOARD_ID,
        }
        if dataset == "catalog":
            return self.result([definition])
        if dataset != "series":
            raise SourceError(self.name, "unsupported", "该接口提供人民币汇率目录和日序列")
        end = date.fromisoformat(str(params.get("end_date") or params.get("date") or date.today()))
        start = date.fromisoformat(str(params.get("start_date") or params.get("date") or (end - timedelta(days=min(366, end.toordinal() - 1)))))
        if end < start:
            raise SourceError(self.name, "input", "人民币汇率历史的起止日期无效")
        release, history = parse_h10_cny_history(self.request("GET", H10_CNY_URL).text)
        rows = [{**definition, "date": stamp, "value": value, "source_release_date": release}
                for stamp, value in sorted(history.items()) if start.isoformat() <= stamp <= end.isoformat()]
        return self.result(rows, source_release_date=release, board_series_id=H10_CNY_BOARD_ID)


CHINABOND_CURVES = {
    "中债国债收益率曲线": ("CGB.CN", "国债", None),
    "中债商业银行普通债收益率曲线(AAA)": ("BANK_AAA.CN", "商业银行普通债", "AAA"),
    "中债中短期票据收益率曲线(AAA)": ("MTN_AAA.CN", "中短期票据", "AAA"),
}


def parse_chinabond_table(content: str, *, history: bool = False) -> list[dict[str, Any]]:
    table = TableParser()
    table.feed(content)
    published_date = None
    if history:
        header = next((row for row in table.rows if row[:2] == ["曲线名称", "日期"]), None)
        first_value = 2
    else:
        header = next((row for row in table.rows if row and re.search(r"\d{4}-\d{2}-\d{2}", row[0])), None)
        if header:
            date_match = re.search(r"\d{4}-\d{2}-\d{2}", header[0])
            published_date = iso_date(date_match.group())
        first_value = 1
    if not header or len(header) <= first_value:
        raise SourceError("chinabond", "invalid_data", "中债公开曲线缺少可验证的日期或期限列")
    terms = []
    for label in header[first_value:]:
        match = re.fullmatch(r"(\d+(?:\.\d+)?)(月|年)", label)
        if not match:
            raise SourceError("chinabond", "invalid_data", "中债公开曲线含无法识别的期限单位")
        term = float(match[1]) / (12 if match[2] == "月" else 1)
        if not math.isfinite(term) or term <= 0:
            raise SourceError("chinabond", "invalid_data", "中债公开曲线含无效的期限")
        terms.append(term)
    if len(set(terms)) != len(terms):
        raise SourceError("chinabond", "invalid_data", "中债公开曲线列含重复期限")
    rows = []
    matched_curves = set()
    for cells in table.rows:
        if not cells or cells[0] not in CHINABOND_CURVES:
            continue
        code, category, rating = CHINABOND_CURVES[cells[0]]
        observed_date = published_date
        if history:
            if len(cells) != len(header) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[1]):
                raise SourceError("chinabond", "invalid_data", "中债历史曲线含无法归属观测日或期限的记录")
            try:
                observed_date = iso_date(cells[1])
            except ValueError:
                raise SourceError("chinabond", "invalid_data", "中债历史曲线含无效的观测日") from None
        curve_date = (code, observed_date)
        if curve_date in matched_curves:
            raise SourceError("chinabond", "invalid_data", "中债公开表含重复的同日曲线记录")
        matched_curves.add(curve_date)
        for years, text in zip(terms, cells[first_value:], strict=False):
            value = numeric(text)
            if value is None:
                if history and text not in {"", "-", "--"}:
                    raise SourceError("chinabond", "invalid_data", "中债历史曲线含非数字收益率")
                continue
            tenor = f"{years:g}Y"
            rows.append({
                "symbol": code, "date": observed_date, "value": value / 100,
                "unit": "ratio", "frequency": "daily", "raw_value_percent": value,
                "name": f"{cells[0]} {tenor}", "curve": code, "category": category, "rating": rating,
                "term_years": years, "tenor": tenor, "yield_type": "ytm", "curve_provider": "ChinaBond",
                "currency": "CNY", "market": "CN", "source": "chinabond",
                "record_id": f"{code}|{observed_date}|{years:g}",
            })
    return rows


class ChinabondProvider(ResearchProvider):
    name = "chinabond"
    datasets = ("yield_curve", "series", "catalog")

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", "中债公开源只提供已公布的收益率曲线")
        params = dict(params or {})
        selectors = (params.get("symbol"), params.get("curve"))
        if CDB_SYMBOL in selectors:
            if any(value and value != CDB_SYMBOL for value in selectors):
                raise SourceError(self.name, "input", "中债国开债标的和曲线参数不一致")
            result = fetch_cdb_annual(self, params)
            if dataset != "catalog":
                return result
            return self.result(self._catalog(result.rows, {CDB_SYMBOL: CDB_NAME}),
                               source_url=result.metadata["source_url"])
        try:
            requested = iso_date(params.get("date") or params.get("end_date"))
            start = iso_date(params.get("start_date"))
        except ValueError:
            raise SourceError(self.name, "input", "中债历史查询需要有效的日期") from None
        if dataset != "catalog" and start and not params.get("date"):
            if not requested or start > requested:
                raise SourceError(self.name, "input", "中债历史查询需要有效的起止日期")
            return self._history(date.fromisoformat(start), date.fromisoformat(requested), params)
        if requested:
            url = "https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/queryGjqxInfo"
            response = self.request("POST", url, params={
                "workTime": str(requested), "locale": "cn_zh",
            })
        else:
            url = "https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/more"
            response = self.request("GET", url, params={"locale": "cn_zh"})
        rows = parse_chinabond_table(response.text)
        if requested and any(row["date"] != requested for row in rows):
            raise SourceError(self.name, "date_mismatch", "中债返回的观测日与请求日期不同")
        if dataset == "catalog":
            names = {details[0]: name for name, details in CHINABOND_CURVES.items()}
            return self.result(self._catalog(rows, names), source_url=url)
        return self.result(
            self._selected(rows, params), source_url=url, historical_mode="one_observation_date_per_request",
        )

    @staticmethod
    def _catalog(rows: list[dict[str, Any]], names: dict[str, str]) -> list[dict[str, Any]]:
        catalog = {}
        terms: dict[str, set[float]] = {}
        for row in rows:
            symbol = row["symbol"]
            if symbol not in catalog or row["date"] > catalog[symbol]["date"]:
                catalog[symbol] = {
                    key: value for key, value in row.items()
                    if key not in {"value", "raw_value_percent", "term_years", "tenor", "record_id"}
                }
                terms[symbol] = set()
            if row["date"] == catalog[symbol]["date"]:
                terms[symbol].add(row["term_years"])
        for symbol, entity in catalog.items():
            entity.update(name=names[symbol], asset_type="series", type="yield",
                          available_terms_years=sorted(terms[symbol]))
        return list(catalog.values())

    @staticmethod
    def _selected(rows: list[dict[str, Any]], params: dict[str, Any]) -> list[dict[str, Any]]:
        return [row for row in rows
                if (not params.get("symbol") or row["symbol"] == params["symbol"])
                and (not params.get("curve") or row["curve"] == params["curve"])]

    def _history(self, first: date, last: date, params: dict[str, Any]) -> FetchResult:
        url = "https://yield.chinabond.com.cn/cbweb-pbc-web/pbc/historyQuery"
        rows = []
        window_start = first
        # The published date form accepts at most 366 inclusive calendar days.
        while window_start <= last:
            window_end = window_start + timedelta(days=min(365, (last - window_start).days))
            start, end = window_start.isoformat(), window_end.isoformat()
            response = self.request("GET", url, params={
                "startDate": start, "endDate": end, "gjqx": "0", "qxId": "ycqx", "locale": "cn_ZH",
            })
            observations = parse_chinabond_table(response.text, history=True)
            if any(not start <= row["date"] <= end for row in observations):
                raise SourceError(self.name, "date_mismatch", "中债历史曲线含请求区间以外的观测日")
            rows.extend(self._selected(observations, params))
            if window_end == last:
                break
            window_start = window_end + timedelta(days=1)
        rows.sort(key=lambda row: (row["date"], row["symbol"], row["term_years"]))
        by_curve: dict[str, set[str]] = {}
        for row in rows:
            by_curve.setdefault(row["symbol"], set()).add(row["date"])
        dates = set().union(*by_curve.values())
        return self.result(
            rows, source_url=url, historical_mode="published_history_query",
            requested_start=first.isoformat(), requested_end=last.isoformat(),
            observed_start=min(dates, default=None), observed_end=max(dates, default=None),
            observed_days=len(dates), coverage_scope="publisher_observations",
            curve_coverage=[
                {"symbol": symbol, "observed_start": min(days), "observed_end": max(days), "observed_days": len(days)}
                for symbol, days in sorted(by_curve.items())
            ],
        )
