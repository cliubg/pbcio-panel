"""Read the exchange's final daily files for actual equity-index futures."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta

from app.market_time import cn_today

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric

_FILE = "http://www.cffex.com.cn/sj/hqsj/rtj/{month}/{day}/index.xml"
_CONTRACT = re.compile(r"(?:IF|IH|IC|IM)[0-9]{4}")
_MAX_FILE_BYTES = 5 * 1024 * 1024


class CffexProvider(ResearchProvider):
    name = "cffex"
    datasets = ("futures_daily",)
    minimum_interval = 1.0
    http_backend = "urllib"

    def fetch(self, dataset: str, params: dict | None = None) -> FetchResult:
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", "中金所日统计提供实际股指期货日行情")
        query = params or {}
        symbols = query.get("symbols") or ([query["symbol"]] if query.get("symbol") else [])
        if not isinstance(symbols, list):
            raise SourceError(self.name, "input", "请按实际合约选择标的")
        wanted = {str(symbol).strip().upper().removesuffix(".CFX") for symbol in symbols}
        if any(not _CONTRACT.fullmatch(symbol) for symbol in wanted):
            raise SourceError(self.name, "input", "请选择 IF、IH、IC 或 IM 实际到期合约")
        if query.get("recent") is True:
            return self._recent(wanted)
        today = cn_today()
        try:
            end = date.fromisoformat(iso_date(query.get("end_date") or query.get("date") or today))
            start = date.fromisoformat(iso_date(query.get("start_date") or query.get("date") or end))
        except (TypeError, ValueError):
            raise SourceError(self.name, "input", "请输入有效交易日") from None
        if start > end or end > today or (end - start).days >= 31:
            raise SourceError(self.name, "input", "请选择截至今天、最多 31 天的区间")

        rows = []
        failed = []
        first_error = None
        for date_offset in range((end - start).days + 1):
            day = start + timedelta(days=date_offset)
            if day.weekday() >= 5:
                continue
            try:
                rows.extend(self._day(day, wanted))
            except SourceError as exc:
                first_error = first_error or exc
                failed.append({"date": day.isoformat(), "category": exc.category})
                if exc.category in {"permission", "rate_limit"}:
                    break
        if first_error and not rows:
            raise first_error
        return self.result(rows, partial=bool(failed), failed_dates=failed,
                           requested_window=[start.isoformat(), end.isoformat()])

    def _recent(self, wanted: set[str]) -> FetchResult:
        today = cn_today()
        for offset in range(8):
            day = today - timedelta(days=offset)
            if day.weekday() >= 5:
                continue
            try:
                rows = self._day(day, wanted)
            except SourceError as exc:
                if exc.category != "not_published":
                    raise
                continue
            if rows:
                return self.result(rows)
        raise SourceError(self.name, "not_published", "近八天未取得可用的中金所日统计文件")

    def _day(self, day: date, wanted: set[str]) -> list[dict]:
        url = _FILE.format(month=day.strftime("%Y%m"), day=day.strftime("%d"))
        response = self.request("GET", url)
        if "text/html" in response.headers.get("content-type", "").lower():
            raise SourceError(self.name, "not_published", "该交易日未返回日统计文件，请核对公布时间")
        if len(response.content) > _MAX_FILE_BYTES:
            raise SourceError(self.name, "invalid_data", "中金所日统计文件超过大小限制")
        try:
            data = ET.fromstring(response.content)
        except ET.ParseError:
            raise SourceError(self.name, "invalid_data", "中金所日统计文件格式无法识别") from None
        if data.tag != "dailydatas":
            raise SourceError(self.name, "invalid_data", "中金所未返回日统计数据表")

        rows = []
        seen = set()
        for observation in data:
            symbol = (observation.findtext("instrumentid") or "").strip()
            if not _CONTRACT.fullmatch(symbol):
                continue
            if observation.findtext("tradingday") != day.strftime("%Y%m%d"):
                raise SourceError(self.name, "date_contract", "合约交易日与请求的日统计文件不一致")
            if symbol in seen:
                raise SourceError(self.name, "identity", "日统计文件包含重复合约")
            seen.add(symbol)
            if wanted and symbol not in wanted:
                continue
            close = numeric(observation.findtext("closeprice"))
            settle = numeric(observation.findtext("settlementprice"))
            if close is None or close <= 0 or settle is None or settle <= 0:
                raise SourceError(self.name, "invalid_data", "股指期货收盘价或结算价缺失")
            rows.append({
                "symbol": symbol + ".CFX", "native_symbol": symbol, "date": day.isoformat(),
                "exchange": "CFFEX", "market": "CN", "currency": "CNY", "price_basis": "raw",
                "open": numeric(observation.findtext("openprice")),
                "high": numeric(observation.findtext("highestprice")),
                "low": numeric(observation.findtext("lowestprice")),
                "volume": numeric(observation.findtext("volume")),
                "oi": numeric(observation.findtext("openinterest")),
                "source_turnover": numeric(observation.findtext("turnover")),
                "close": close, "settle": settle, "source_url": url,
            })
        return rows
