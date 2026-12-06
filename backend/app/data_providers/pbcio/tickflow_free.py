"""No-key TickFlow historical API, kept separate from the main TSP source router."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric

_API = "https://free-api.tickflow.org"


def normalize_tickflow_daily(
    data: dict[str, Any], symbol: str, *, adjustment: str = "none",
) -> list[dict[str, Any]]:
    market = symbol.rsplit(".", 1)[-1]
    if market not in ("US", "HK"):
        raise SourceError("tickflow_free", "input", "研究备源目前只核验美股及港股")
    zone = ZoneInfo("America/New_York" if market == "US" else "Asia/Hong_Kong")
    timestamps = data.get("timestamp")
    if not isinstance(timestamps, list):
        raise SourceError("tickflow_free", "invalid_data", "历史行情缺少时间列")
    keys = ("open", "high", "low", "close")
    if any(not isinstance(data.get(key), list) or len(data[key]) != len(timestamps) for key in keys):
        raise SourceError("tickflow_free", "invalid_data", "历史行情列长度不一致")
    for key in ("volume", "amount"):
        if key in data and (not isinstance(data[key], list) or len(data[key]) != len(timestamps)):
            raise SourceError("tickflow_free", "invalid_data", "历史成交字段列长度不一致")
    rows = []
    for position, timestamp in enumerate(timestamps):
        stamp = datetime.fromtimestamp(float(timestamp) / 1000, zone).date().isoformat()
        close = numeric(data["close"][position])
        if close is None:
            continue
        rows.append({
            "symbol": symbol, "date": stamp,
            **{key: numeric(data[key][position]) for key in keys},
            "market": market, "currency": "USD" if market == "US" else "HKD",
            "asset_type": "stock", "price_basis": "raw" if adjustment == "none" else "forward_adjusted",
            "source_adjustment": adjustment, "source": "tickflow_free",
            "exchange_timezone": str(zone), "frequency": "daily",
            "volume": None, "amount": None,
            "source_volume": numeric(data["volume"][position]) if "volume" in data else None,
            "source_amount": numeric(data["amount"][position]) if "amount" in data else None,
            "quantity_unit_status": "source_scale_not_yet_verified",
            "source_timestamp": timestamp, "source_url": "https://tickflow.org/",
        })
    return sorted(rows, key=lambda row: row["date"])


class TickflowFreeProvider(ResearchProvider):
    name = "tickflow_free"
    minimum_interval = 1.5
    datasets = ("catalog", "daily")

    def _data(self, path: str, params: dict[str, Any]) -> Any:
        payload = self.get_json(_API + path, params=params)
        if not isinstance(payload, dict) or "data" not in payload:
            raise SourceError(self.name, "invalid_data", "TickFlow 免费历史响应格式无效")
        if "code" in payload and payload["code"] not in (0, 200, "0", "200"):
            raise SourceError(self.name, "unavailable", "TickFlow 免费历史暂未提供数据")
        return payload["data"]

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = dict(params or {})
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", "免费备源提供原标的目录与日线历史")
        if dataset == "catalog":
            market = str(params.get("market") or "US")
            is_etf = params.get("asset_type") == "fund"
            if market not in ("US", "HK", "CN") or (market == "CN" and not is_etf):
                raise SourceError(self.name, "input", "研究备源目录支持美港股及境内 ETF")
            instrument_type = "etf" if is_etf else "stock"
            data = []
            for exchange in (["SH", "SZ"] if market == "CN" else [market]):
                records = self._data(f"/v1/exchanges/{exchange}/instruments", {"type": instrument_type})
                if not isinstance(records, list):
                    raise SourceError(self.name, "invalid_data", "免费备源证券目录格式无效")
                data.extend(records)
            if is_etf and any(item.get("type") != "etf" for item in data):
                raise SourceError(self.name, "identity", "免费备源 ETF 目录未返回明确 ETF 类型")
            return self.result([{
                **item, "symbol": item.get("symbol"), "native_symbol": item.get("code"),
                "name": item.get("name"), "asset_type": "fund" if is_etf else "stock", "market": market,
                "currency": {"US": "USD", "HK": "HKD", "CN": "CNY"}[market],
                **({"operation_type": "ETF", "operation_type_basis": "source_explicit_instrument_type"} if is_etf else {}),
                "catalog_role": "provider_reference_not_primary_listing_denominator",
            } for item in data], source_url=_API, catalog_role="provider_reference")
        symbols = params.get("symbols") or ([params["symbol"]] if params.get("symbol") else [])
        if not symbols or len(symbols) > 25:
            raise SourceError(self.name, "input", "免费历史每批请选择一至二十五只证券")
        start, end = iso_date(params.get("start_date")), iso_date(params.get("end_date"))
        if start and end and start > end:
            raise SourceError(self.name, "input", "历史开始日期晚于结束日期")
        adjustment = str(params.get("adjustment") or "none")
        if adjustment not in ("none", "forward"):
            raise SourceError(self.name, "input", "请选择未复权或来源前复权口径")
        rows, failures = [], []
        for symbol in dict.fromkeys(str(value) for value in symbols):
            market = symbol.rsplit(".", 1)[-1]
            if market not in ("US", "HK"):
                failures.append({"symbol": symbol, "category": "unsupported_market"})
                continue
            zone = ZoneInfo("America/New_York" if market == "US" else "Asia/Hong_Kong")
            query: dict[str, Any] = {
                "symbol": symbol, "period": "1d", "adjust": adjustment, "count": 10000,
            }
            if start:
                query["start_time"] = int(datetime.fromisoformat(start).replace(tzinfo=zone).timestamp() * 1000)
            if end:
                right = datetime.fromisoformat(end).replace(tzinfo=zone) + timedelta(days=1)
                query["end_time"] = int(right.timestamp() * 1000) - 1
            try:
                data = self._data("/v1/klines", query)
                if not isinstance(data, dict):
                    raise SourceError(self.name, "invalid_data", "免费历史缺少列式行情数据")
                fetched = normalize_tickflow_daily(data, symbol, adjustment=adjustment)
                rows.extend(row for row in fetched if (not start or row["date"] >= start)
                            and (not end or row["date"] <= end))
            except SourceError as error:
                failures.append({"symbol": symbol, "category": error.category})
        return self.result(rows, failed_symbols=failures, partial=bool(failures),
                           source_url=_API, update_scope="free_historical_not_intraday",
                           quantity_unit_status="source_scale_not_yet_verified")
