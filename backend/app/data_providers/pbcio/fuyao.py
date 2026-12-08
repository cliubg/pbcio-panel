"""Research datasets from the native Fuyao connection."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from pbcio_host_core.pacing import RequestPacer

from app.market_time import cn_today

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric, resolve_secret
from .fuyao_funds import fetch_fund_data

_API = "https://fuyao.aicubes.cn"
_TZ = ZoneInfo("Asia/Shanghai")
_CONTRACT = re.compile(r"(?:IF|IH|IC|IM)\d{4}\.(?:CFX|CFE)")
_BENCHMARKS = {"000300.SH", "000016.SH", "000905.SH", "000852.SH"}
_PACER = RequestPacer()


class FuyaoResearchProvider(ResearchProvider):
    name = "fuyao"
    datasets = ("futures_contracts", "futures_daily", "daily", "catalog", "fund_profiles", "fund_managers", "fund_nav")

    def _query(self, path: str, params: dict) -> dict:
        key = resolve_secret(self.config, "api_key")
        if not key:
            raise SourceError(self.name, "credential", "请在原 Fuyao 卡片恢复连接配置")
        _PACER.wait(self.name, 60)
        payload = self.get_json(_API + path, params=params, headers={"X-api-key": key})
        if not isinstance(payload, dict):
            raise SourceError(self.name, "invalid_data", "Fuyao 未返回业务回执")
        code = str(payload.get("code"))
        if code == "2001":
            raise SourceError(self.name, "credential", "Fuyao 未接受当前 Key")
        if code == "2003":
            raise SourceError(self.name, "permission", "Fuyao 当前权限未开放该研究接口")
        if code == "4001":
            raise SourceError(self.name, "rate_limit", "Fuyao API 请求频率受限")
        if code != "0":
            raise SourceError(self.name, "upstream", "Fuyao 暂未返回该研究接口的数据")
        data = payload.get("data")
        if not isinstance(data, dict) or not isinstance(data.get("item"), list):
            raise SourceError(self.name, "invalid_data", "Fuyao 未返回标准逐行数据")
        return data

    def _contract(self, symbol: str) -> dict:
        if not _CONTRACT.fullmatch(symbol):
            raise SourceError(self.name, "input", "请填写 IF、IH、IC 或 IM 的实际合约代码")
        ticker = symbol.split(".")[0]
        payload = self._query("/api/meta/tickers/search", {
            "q": ticker, "asset_type": "futures", "exchange": "CFFEX", "limit": 3,
        })
        matches = [
            item for item in payload["item"] if isinstance(item, dict)
            and item.get("ticker") == ticker and item.get("exchange") == "CFFEX"
            and item.get("asset_type") == "futures" and item.get("thscode") == ticker + ".CFE"
        ]
        if len(matches) != 1:
            raise SourceError(self.name, "identity", "Fuyao 合约目录缺少唯一中金所实际合约")
        item = matches[0]
        listed, expires = iso_date(item.get("list_date")), iso_date(item.get("last_trade_date"))
        if not listed or not expires or listed > expires:
            raise SourceError(self.name, "invalid_data", "Fuyao 合约目录缺少有效的上市日或最后交易日")
        return {"symbol": ticker + ".CFX", "native_symbol": item["thscode"], "name": item.get("name"),
                "date": listed, "list_date": listed, "last_trade_date": expires, "date_role": "list_date",
                "exchange": "CFFEX", "product": ticker[:2], "market": "CN", "asset_type": "futures",
                "source_url": _API + "/api/meta/tickers/search"}

    def fetch(self, dataset: str, params=None) -> FetchResult:
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", "Fuyao 未接入该研究数据集")
        params = params or {}
        if dataset == "catalog" or dataset.startswith("fund_"):
            rows, metadata = fetch_fund_data(self._query, dataset, params)
            return self.result(rows, **metadata)
        symbol = str(params.get("symbol") or "").strip().upper()
        if dataset == "daily":
            if symbol not in _BENCHMARKS:
                raise SourceError(self.name, "input", "请选择沪深 300、上证 50、中证 500 或中证 1000")
            return self._prices(symbol, symbol, params, is_index=True)
        contract = self._contract(symbol)
        if dataset == "futures_contracts":
            return self.result([contract], date_role="list_date")
        return self._prices(contract["symbol"], contract["native_symbol"], params,
                            listing=contract["list_date"], expiry=contract["last_trade_date"])

    def _prices(self, symbol: str, native: str, params: dict, *, is_index: bool = False,
                listing: str = "", expiry: str = "") -> FetchResult:
        today = cn_today()
        end = iso_date(params.get("end_date") or params.get("date") or today)
        start = iso_date(params.get("start_date") or params.get("date") or (today - timedelta(days=14)))
        if not start or not end or start > end:
            raise SourceError(self.name, "input", "请填写有效的行情观察区间")
        actual_start, actual_end = max(start, listing), min(end, expiry) if expiry else end
        if actual_start > actual_end:
            return self.result([], requested_window=[start, end])
        begin = int(datetime.combine(date.fromisoformat(actual_start), time.min, _TZ).timestamp() * 1000)
        stop = int(datetime.combine(date.fromisoformat(actual_end), time.max, _TZ).timestamp() * 1000)
        path = "/api/a-share-index/prices/historical" if is_index else "/api/futures/prices/daily"
        interval = {"interval": "1d"} if is_index else {"time_period": "day_1"}
        data = self._query(path, {"thscode": native, "start": begin, "end": stop, **interval})
        if data.get("thscode") != native or data.get("interval") != "1d":
            raise SourceError(self.name, "identity", "Fuyao 没有确认请求的标的与日线周期")
        rows = []
        seen = set()
        for observation in data["item"]:
            if not isinstance(observation, dict):
                raise SourceError(self.name, "invalid_data", "Fuyao 行情存在无效记录")
            stamp = numeric(observation.get("date_ms") if is_index else observation.get("timestamp"))
            sampled = numeric(observation.get("close_price"))
            if stamp is None or sampled is None or sampled <= 0:
                continue
            day = datetime.fromtimestamp(stamp / 1000, _TZ).date().isoformat()
            if not actual_start <= day <= actual_end or day in seen:
                raise SourceError(self.name, "date_contract", "Fuyao 返回重复或超出约定区间的行情日期")
            seen.add(day)
            rows.append({
                "symbol": symbol, "native_symbol": native, "date": day, "market": "CN", "currency": "CNY",
                "open": numeric(observation.get("open_price")), "high": numeric(observation.get("high_price")),
                "low": numeric(observation.get("low_price")), "close": sampled,
                "volume": None if is_index else numeric(observation.get("volume")),
                "amount": None if is_index else numeric(observation.get("turnover")),
                **({} if is_index else {"settle": numeric(observation.get("settle_price")),
                                       "oi": numeric(observation.get("open_interest"))}),
                "price_basis": "price_index" if is_index else "raw", "source_url": _API + path,
                "original_fields": observation, "record_id": f"{symbol}|{day}",
            })
        return self.result(rows, requested_window=[start, end], effective_window=[actual_start, actual_end],
                           settlement_reported=not is_index and bool(rows) and all(row.get("settle") is not None for row in rows))
