"""Official yield curves and macro series, retaining native definitions and frequencies."""

from __future__ import annotations

import re
from datetime import date
from html.parser import HTMLParser
from typing import Any
from xml.etree import ElementTree

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric, resolve_secret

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
        return self.result(rows, requested_series=code,
                           **({"source_definition": index_definition, "price_fields_available": ["close"]}
                              if index_definition else {}))


TREASURY_CURVE_SYMBOL = "UST.US"
TREASURY_TERMS = {
    "BC_1MONTH": (1 / 12, "1M"), "BC_2MONTH": (2 / 12, "2M"),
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
                    "market": "US", "yield_type": "par_yield",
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
        for year in range(start.year, end.year + 1):
            response = self.request("GET", url, params={
                "data": "daily_treasury_yield_curve", "field_tdr_date_value": year,
            })
            rows.extend(parse_treasury_xml(response.text))
        symbol = params.get("symbol")
        rows = [row for row in rows if start.isoformat() <= row["date"] <= end.isoformat()
                and (not symbol or row["symbol"] == symbol)]
        return self.result(rows, yield_type="par_yield", source_url=url)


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


CHINABOND_CURVES = {
    "中债国债收益率曲线": ("CGB.CN", "国债", None),
    "中债商业银行普通债收益率曲线(AAA)": ("BANK_AAA.CN", "商业银行普通债", "AAA"),
    "中债中短期票据收益率曲线(AAA)": ("MTN_AAA.CN", "中短期票据", "AAA"),
}


def parse_chinabond_table(content: str) -> list[dict[str, Any]]:
    table = TableParser()
    table.feed(content)
    header = next((row for row in table.rows if row and re.search(r"\d{4}-\d{2}-\d{2}", row[0])), None)
    if not header:
        raise SourceError("chinabond", "invalid_data", "中债公开曲线缺少可验证的观测日")
    date_match = re.search(r"\d{4}-\d{2}-\d{2}", header[0])
    observation_date = iso_date(date_match.group())
    terms = []
    for label in header[1:]:
        number = numeric(re.sub(r"[月年]", "", label))
        terms.append(number / 12 if number is not None and "月" in label else number)
    output = []
    for values in table.rows:
        if not values or values[0] not in CHINABOND_CURVES:
            continue
        code, category, rating = CHINABOND_CURVES[values[0]]
        for years, text in zip(terms, values[1:], strict=False):
            value = numeric(text)
            if years is None or value is None:
                continue
            tenor = f"{years:g}Y"
            output.append({
                "symbol": code, "date": observation_date,
                "value": value / 100, "unit": "ratio", "frequency": "daily",
                "raw_value_percent": value,
                "name": f"{values[0]} {tenor}", "curve": code,
                "category": category, "rating": rating,
                "term_years": years, "tenor": tenor, "yield_type": "ytm",
                "currency": "CNY", "market": "CN", "source": "chinabond",
                "record_id": f"{code}|{observation_date}|{years:g}",
            })
    return output


class ChinabondProvider(ResearchProvider):
    name = "chinabond"
    datasets = ("yield_curve", "series", "catalog")

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = dict(params or {})
        requested = params.get("date") or params.get("end_date")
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
            catalog = {}
            names = {details[0]: name for name, details in CHINABOND_CURVES.items()}
            for row in rows:
                entity = catalog.setdefault(row["symbol"], {
                    key: value for key, value in row.items()
                    if key not in {"value", "raw_value_percent", "term_years", "tenor", "record_id"}
                })
                entity.update({"name": names[row["symbol"]], "asset_type": "series", "type": "yield"})
                entity.setdefault("available_terms_years", []).append(row["term_years"])
            return self.result(list(catalog.values()), source_url=url)
        if dataset not in ("yield_curve", "series"):
            raise SourceError(self.name, "unsupported", "中债公开源只提供已公布的收益率曲线")
        if params.get("symbol"):
            rows = [row for row in rows if row["symbol"] == params["symbol"]]
        if params.get("curve"):
            rows = [row for row in rows if row["curve"] == params["curve"]]
        return self.result(rows, source_url=url, historical_mode="one_observation_date_per_request")
