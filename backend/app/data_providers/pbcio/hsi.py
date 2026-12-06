"""Hang Seng Indexes' public directory and published daily closing history."""

from __future__ import annotations

import re
from typing import Any

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric

_API = "https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/product-data/pub/indexes/metadata/v2"
_SITE = "https://www.hsi.com.hk/en-hk/indexes/all-indexes/index-details/"
_KNOWN = {
    "00001.00": "HSI.HK", "00001.01": "HSF.HK", "00001.02": "HSU.HK",
    "00001.03": "HSP.HK", "00001.04": "HSC.HK", "00014.00": "HSCEI.HK",
    "00011.00": "HSCI.HK", "00012.00": "HSLI.HK", "00013.00": "HSMI.HK",
    "00016.00": "HSSI.HK",
}


def normalize_hsi_catalog(
    records: list[dict[str, Any]], *, include_return_indexes: bool = False,
    region: str = "hongkong",
) -> list[dict[str, Any]]:
    output = []
    for item in records:
        if region and item.get("regionId") != region:
            continue
        index_type = item.get("indexType")
        if index_type != "PI" and not include_return_indexes:
            continue
        code = str(item.get("indexCode") or "")
        if not re.fullmatch(r"\d{5}\.\d{2}", code):
            raise SourceError("hsi", "invalid_data", "恒生指数目录包含无效原生代码")
        abbreviation = str(item.get("indexShortName") or "")
        short = re.sub(r"[^A-Z0-9]", "", abbreviation.upper())
        symbol = _KNOWN.get(code) or f"{short or 'HSI' + code.replace('.', '_')}.HK"
        if index_type != "PI":
            symbol = f"HSI_{code.replace('.', '_')}.HK"
        name = str(item.get("indexName") or "")
        if name == "Hang Seng TECH Index":
            symbol = "HSTECH.HK"
        output.append({
            "symbol": symbol, "native_symbol": code, "name": name,
            "market": "HK" if item.get("regionId") == "hongkong" else "GLOBAL",
            "asset_type": "index", "type": index_type,
            "index_short_name": abbreviation, "index_info_id": item.get("indexInfoId"),
            "series_code": item.get("indexSeriesCode"),
            "category": item.get("categoryName"), "category_id": item.get("categoryFragment"),
            "region_name": item.get("regionName"), "region_id": item.get("regionId"),
            "currency": None, "unit": "index_points", "source": "hsi",
            "source_url": f"{_SITE}?seriesCode={item.get('indexSeriesCode', '')}",
            "price_basis": "price_index" if index_type == "PI" else "total_return_index",
            "record_id": f"hsi|{code}",
        })
    symbols = [row["symbol"] for row in output]
    if len(symbols) != len(set(symbols)):
        # The numerical publisher identifier remains unambiguous across aliases.
        duplicate = {symbol for symbol in symbols if symbols.count(symbol) > 1}
        for row in output:
            if row["symbol"] in duplicate:
                row["symbol"] = f"HSI_{row['native_symbol'].replace('.', '_')}.HK"
    return output


def normalize_hsi_history(
    records: list[dict[str, Any]], instrument: dict[str, Any],
    *, start_date: str | None = None, end_date: str | None = None,
) -> list[dict[str, Any]]:
    if len(records) != 1 or str(records[0].get("indexCode")) != instrument["native_symbol"]:
        raise SourceError("hsi", "identity", "恒生历史响应与所选原指数不一致")
    values = records[0].get("valueHistory")
    if not isinstance(values, list):
        raise SourceError("hsi", "invalid_data", "恒生历史响应缺少日收盘列表")
    output = []
    for item in values:
        stamp = iso_date(item.get("date"))
        value = numeric(item.get("close"))
        if stamp is None or value is None:
            continue
        if (start_date and stamp < start_date) or (end_date and stamp > end_date):
            continue
        output.append({
            "symbol": instrument["symbol"], "native_symbol": instrument["native_symbol"],
            "date": stamp, "close": value, "value": value,
            "open": None, "high": None, "low": None, "volume": None, "amount": None,
            "currency": None, "unit": "index_points", "frequency": "daily",
            "market": instrument["market"], "asset_type": "index",
            "price_basis": instrument["price_basis"], "source": "hsi",
            "source_url": instrument["source_url"], "price_fields_available": ["close"],
        })
    return sorted(output, key=lambda row: row["date"])


class HsiProvider(ResearchProvider):
    name = "hsi"
    minimum_interval = 0.4
    datasets = ("catalog", "daily", "series")

    def _data(self, **params: Any) -> list[dict[str, Any]]:
        payload = self.get_json(_API, params={"language": "eng", **params})
        if str(payload.get("code")) != "0":
            raise SourceError(self.name, "unavailable", "恒生公开指数服务暂未提供数据")
        records = payload.get("data")
        if not isinstance(records, list):
            raise SourceError(self.name, "invalid_data", "恒生公开指数列表格式无效")
        return records

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = dict(params or {})
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", "恒生来源提供指数目录和日收盘历史")
        catalog = normalize_hsi_catalog(
            self._data(data="allIndexes"),
            include_return_indexes=bool(params.get("include_return_indexes")),
            region=str(params.get("region_id", "hongkong")),
        )
        wanted = params.get("symbols") or ([params["symbol"]] if params.get("symbol") else [])
        if dataset == "catalog":
            if wanted:
                catalog = [row for row in catalog if row["symbol"] in wanted or row["native_symbol"] in wanted]
            return self.result(catalog, scope="publisher_hong_kong_index_directory", source_url=_API)
        if not wanted or len(wanted) > 25:
            raise SourceError(self.name, "input", "恒生历史每批请选择一至二十五个原指数")
        start = iso_date(params.get("start_date"))
        end = iso_date(params.get("end_date"))
        if start and end and start > end:
            raise SourceError(self.name, "input", "历史开始日期晚于结束日期")
        mapping = {row["symbol"]: row for row in catalog}
        mapping.update({row["native_symbol"]: row for row in catalog})
        output, failures, coverage = [], [], {}
        for symbol in dict.fromkeys(str(value) for value in wanted):
            instrument = mapping.get(symbol)
            if instrument is None:
                failures.append({"symbol": symbol, "category": "unknown_symbol"})
                continue
            try:
                records = self._data(data="valueHistoryPub", indexCodes=instrument["native_symbol"])
                full = normalize_hsi_history(records, instrument)
                rows = [row for row in full if (not start or row["date"] >= start)
                        and (not end or row["date"] <= end)]
                output.extend(rows)
                coverage[symbol] = {
                    "source_history_from": full[0]["date"] if full else None,
                    "source_history_until": full[-1]["date"] if full else None,
                    "available_rows": len(full), "returned_rows": len(rows),
                }
            except SourceError as error:
                failures.append({"symbol": symbol, "category": error.category})
        return self.result(
            output, failed_symbols=failures, partial=bool(failures), symbol_metadata=coverage,
            price_fields_available=["close"], unit="index_points", source_url=_API,
            historical_scope="publisher_public_rolling_history",
        )
