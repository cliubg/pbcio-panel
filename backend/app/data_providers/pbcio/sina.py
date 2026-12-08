"""Published Sina LOF classification node, without classification by fund names."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric

_API = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center."


class SinaProvider(ResearchProvider):
    name = "sina"
    datasets = ("catalog", "daily")
    minimum_interval = 0.8

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        if dataset == "daily":
            return self._daily(dict(params or {}))
        if dataset != "catalog":
            raise SourceError(self.name, "unsupported", "新浪此来源提供公开 LOF 运作类型目录")
        node = "lof_hq_fund"
        count = self.get_json(_API + "getHQNodeStockCount", params={"node": node})
        if not str(count).isdigit():
            raise SourceError(self.name, "invalid_data", "新浪 LOF 目录未提供可核总数")
        total = int(count)
        if total <= 0 or total > 5000:
            raise SourceError(self.name, "coverage", "新浪 LOF 目录数量超出有界范围")
        rows, seen = [], set()
        for page in range(1, 51):
            records = self.get_json(_API + "getHQNodeData", params={
                "node": node, "num": 100, "page": page, "sort": "symbol", "asc": 1,
            })
            if not isinstance(records, list):
                raise SourceError(self.name, "pagination", "新浪 LOF 目录分页提前结束")
            if not records:
                return self.result(
                    rows, source_total=total, retrieved_count=len(rows),
                    partial=len(rows) != total, unreturned_advertised_records=max(0, total-len(rows)),
                    category="LOF", retrieved_at=datetime.now(UTC).isoformat(),
                    classification_basis="publisher_classification_node",
                    scope="published_available_LOF_quote_node_records",
                )
            for item in records:
                native = str(item.get("symbol") or "")
                match = re.fullmatch(r"(sh|sz)(\d{6})", native)
                if match is None:
                    raise SourceError(self.name, "identity", "新浪 LOF 目录证券标识无效")
                symbol = f"{match[2]}.{match[1].upper()}"
                if symbol in seen:
                    raise SourceError(self.name, "pagination", "新浪 LOF 目录分页重复")
                seen.add(symbol)
                rows.append({
                    "symbol": symbol, "native_symbol": native, "fund_code": match[2],
                    "name": item.get("name"), "asset_type": "fund", "market": "CN",
                    "operation_type": "LOF", "operation_type_basis": "publisher_classification_node",
                    "source_category_node": node, "source": "sina", "trading_currency": "CNY",
                    "source_url": "https://vip.stock.finance.sina.com.cn/mkt/#lof_hq_fund",
                })
            if len(rows) == total:
                return self.result(rows, source_total=total, category="LOF",
                                   retrieved_at=datetime.now(UTC).isoformat(),
                                   classification_basis="publisher_classification_node")
            if len(rows) > total:
                raise SourceError(self.name, "coverage", "新浪 LOF 目录总数在查询中发生变化")
        raise SourceError(self.name, "pagination", "新浪 LOF 目录达到有界分页限制")

    def _daily(self, params: dict[str, Any]) -> FetchResult:
        requested = params.get("symbols") or ([params["symbol"]] if params.get("symbol") else [])
        if not isinstance(requested, list) or not requested or len(requested) > 25:
            raise SourceError(self.name, "input", "新浪美股历史每批请选择一至二十五个明确代码")
        start, end = iso_date(params.get("start_date")), iso_date(params.get("end_date"))
        if start and end and start > end:
            raise SourceError(self.name, "input", "开始日期不能晚于结束日期")
        url = "https://stock.finance.sina.com.cn/usstock/api/json_v2.php/US_MinKService.getDailyK"
        output, failures = [], []
        for symbol in dict.fromkeys(str(value) for value in requested):
            if not re.fullmatch(r"[A-Za-z0-9.\-]+\.US", symbol):
                failures.append({"symbol": symbol, "category": "unsupported_market"})
                continue
            native = symbol.removesuffix(".US")
            try:
                records = self.get_json(url, params={"symbol": native})
                if not isinstance(records, list) or len(records) > 30000:
                    raise SourceError(self.name, "invalid_data", "新浪美股历史格式无效或超出有界规模")
                rows = normalize_sina_us_history(records, symbol, start_date=start, end_date=end)
                if not rows:
                    failures.append({"symbol": symbol, "category": "empty"})
                output.extend(rows)
            except SourceError as error:
                failures.append({"symbol": symbol, "category": error.category})
        return self.result(output, source_url=url, failed_symbols=failures, partial=bool(failures),
                           price_basis="raw", adjustment="none",
                           adjustment_validation="Unadjusted pre/post corporate-action prices checked in private source acceptance evidence")


def normalize_sina_us_history(
    records: list[dict[str, Any]], symbol: str,
    *, start_date: str | None = None, end_date: str | None = None,
) -> list[dict[str, Any]]:
    output, seen = [], set()
    for item in records:
        stamp = iso_date(item.get("d"))
        if stamp is None or (start_date and stamp < start_date) or (end_date and stamp > end_date):
            continue
        if stamp in seen:
            raise SourceError("sina", "invalid_data", "新浪美股历史存在重复观察日")
        seen.add(stamp)
        values = {key: numeric(item.get(native)) for key, native in (
            ("open", "o"), ("high", "h"), ("low", "l"), ("close", "c"),
        )}
        if values["close"] is None:
            continue
        output.append({
            "symbol": symbol, "native_symbol": symbol.removesuffix(".US"), "date": stamp,
            **values, "volume": numeric(item.get("v")), "volume_unit": "shares",
            "source_amount": numeric(item.get("a")), "amount": None,
            "currency": "USD", "market": "US", "asset_type": "stock",
            "price_basis": "raw", "frequency": "daily", "exchange_timezone": "America/New_York",
            "source": "sina", "normalization_version": "sina-us-daily-v1",
            "raw_quote_ohlc": values,
            "source_url": "https://finance.sina.com.cn/us_stock/company/quotes.php?symbol=" + symbol.removesuffix(".US"),
        })
    return sorted(output, key=lambda row: row["date"])
