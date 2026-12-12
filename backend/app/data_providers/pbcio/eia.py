"""Daily spot crude prices from the U.S. Energy Information Administration."""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Any

from .base import FetchResult, ResearchProvider, SourceError, numeric
from .macro import TableParser

_EIA_SERIES = {
    "DCOILWTICO": ("RWTCD", "Cushing, OK WTI Spot Price FOB", "WTI 库欣现货"),
    "DCOILBRENTEU": ("RBRTED", "Europe Brent Spot Price FOB", "Brent 欧洲现货"),
}
_WEEK = re.compile(r"(\d{4}) ([A-Za-z]{3})-\s*(\d{1,2}) to ([A-Za-z]{3})-\s*(\d{1,2})")


def parse_eia_daily_spot(content: str, title: str) -> dict[str, float]:
    if title not in content or "Dollars per Barrel" not in content:
        raise SourceError("eia", "identity", "未识别美国能源信息署的原油现货序列或每桶美元单位")
    parser = TableParser()
    parser.feed(content)
    if ["Week Of", "Mon", "Tue", "Wed", "Thu", "Fri"] not in parser.rows:
        raise SourceError("eia", "invalid_data", "美国能源信息署的日度表头发生变化")
    observations = {}
    for row in parser.rows:
        week = _WEEK.fullmatch(row[0]) if len(row) == 6 else None
        if not week:
            continue
        year, month, day, last_month, last_day = week.groups()
        monday = datetime.strptime(f"{year} {month} {day}", "%Y %b %d").date()
        friday = monday + timedelta(days=4)
        if monday.weekday() != 0 or friday.strftime("%b") != last_month or friday.day != int(last_day):
            raise SourceError("eia", "invalid_data", "原油数据的日期与周表列不一致")
        for offset, raw in enumerate(row[1:]):
            if raw.strip().upper() in {"", "NA", "ND", "--"}:
                continue
            value = numeric(raw)
            if value is None or not math.isfinite(value):
                raise SourceError("eia", "invalid_data", "原油现货数据含无效报价")
            stamp = (monday + timedelta(days=offset)).isoformat()
            if stamp in observations and observations[stamp] != value:
                raise SourceError("eia", "invalid_data", "原油现货同日出现不同报价")
            observations[stamp] = value
    if not observations:
        raise SourceError("eia", "invalid_data", "原油现货表没有可用日线数据")
    return observations


class EiaSpotProvider(ResearchProvider):
    name = "eia"
    datasets = ("catalog", "series")
    minimum_interval = 1.0

    @staticmethod
    def _definition(symbol: str) -> dict[str, Any]:
        code, _, name = _EIA_SERIES[symbol]
        return {"symbol": symbol, "native_symbol": code, "name": name, "market": "GLOBAL",
                "asset_type": "series", "currency": "USD", "unit": "USD/barrel",
                "frequency": "daily", "price_basis": "spot", "publication_source": "U.S. EIA",
                "source_url": f"https://www.eia.gov/dnav/pet/hist/{code}.htm"}

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = params or {}
        if dataset == "catalog":
            return self.result([self._definition(symbol) for symbol in _EIA_SERIES])
        if dataset != "series":
            raise SourceError(self.name, "unsupported", "美国能源信息署源提供 WTI 和 Brent 日度现货")
        symbol = str(params.get("symbol") or "")
        if symbol not in _EIA_SERIES:
            raise SourceError(self.name, "identity", "请选择 WTI 库欣现货或 Brent 欧洲现货")
        definition = self._definition(symbol)
        if params.get("series_id") not in (None, "", symbol, definition["native_symbol"]):
            raise SourceError(self.name, "identity", "EIA 原始序列代码与所选标的不一致")
        end = date.fromisoformat(str(params.get("end_date") or params.get("date") or date.today()))
        default_start = end - timedelta(days=min(366, end.toordinal() - 1))
        start = date.fromisoformat(str(params.get("start_date") or params.get("date") or default_start))
        if end < start:
            raise SourceError(self.name, "input", "原油现货历史的起止日期无效")
        _, title, _ = _EIA_SERIES[symbol]
        history = parse_eia_daily_spot(self.request("GET", definition["source_url"]).text, title)
        first, last = start.isoformat(), end.isoformat()
        rows = [{**definition, "date": stamp, "value": value} for stamp, value in sorted(history.items()) if first <= stamp <= last]
        return self.result(rows, source_url=definition["source_url"], publisher="U.S. EIA", series_name=title)


def spot_definitions() -> list[dict[str, Any]]:
    """CMD-DATA-01: WTI/Brent 目录身份（每桶美元现货，非定盘价、非期货结算价）。"""
    return [
        {
            "source": EiaSpotProvider.name,
            "quote_identity": "现货",
            **EiaSpotProvider._definition(symbol),
        }
        for symbol in _EIA_SERIES
    ]
