"""Public Shiller S&P 500 monthly valuation series.

The dataset mirrors Robert Shiller's long-run S&P 500 data: index level,
earnings and the long-term government bond rate. It is used for a monthly
S&P 500 equity risk premium when a daily US index PE feed is unavailable.
"""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from typing import Any

from .base import FetchResult, ResearchProvider, SourceError, numeric

DATA_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv"
_REQUIRED = ("Date", "SP500", "Earnings", "Long Interest Rate")


def parse_shiller_valuation(
    content: str, symbol: str, start: date, end: date
) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames or any(column not in reader.fieldnames for column in _REQUIRED):
        raise SourceError("shiller", "invalid_data", "Shiller 数据缺少必要列")
    rows, seen = [], set()
    for item in reader:
        try:
            observed = date.fromisoformat(str(item["Date"])[:10])
        except (TypeError, ValueError):
            raise SourceError("shiller", "invalid_data", "Shiller 数据日期无效") from None
        if observed < start or observed > end:
            continue
        level = numeric(item.get("SP500"))
        earnings = numeric(item.get("Earnings"))
        if not level or not earnings or level <= 0 or earnings <= 0:
            continue
        stamp = observed.isoformat()
        if stamp in seen:
            raise SourceError("shiller", "invalid_data", "Shiller 数据包含重复月份")
        seen.add(stamp)
        rows.append({
            "symbol": symbol.upper(), "date": stamp, "index_level": level,
            "earnings": earnings, "pe": level / earnings,
            "long_rate": numeric(item.get("Long Interest Rate")),
            "date_role": "index_valuation_date", "frequency": "monthly",
            "asset_type": "index", "currency": "USD", "source": "shiller",
            "valuation_field": "shiller.sp500_pe",
            "record_id": f"{symbol.upper()}|{stamp}",
        })
    if not rows:
        raise SourceError("shiller", "empty", "所选区间没有 Shiller 估值数据")
    rows.sort(key=lambda row: row["date"])
    return rows


class ShillerProvider(ResearchProvider):
    name = "shiller"
    minimum_interval = 0.5
    datasets = ("index_valuation",)
    valuation_markets = ("US",)
    valuation_categories = ("宽基",)

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        if dataset != "index_valuation":
            raise SourceError(self.name, "unsupported", "该来源提供标普 500 月度估值")
        params = dict(params or {})
        symbol = str(params.get("symbol") or "SPX.US").strip().upper()
        if symbol != "SPX.US":
            raise SourceError(self.name, "input", "Shiller 数据当前只覆盖标普 500（SPX.US）")
        end = date.fromisoformat(str(params.get("end_date") or params.get("date") or date.today()))
        start_text = params.get("start_date")
        start = date.fromisoformat(str(start_text)) if start_text else end - timedelta(days=365 * 30)
        if start > end:
            raise SourceError(self.name, "input", "Shiller 估值起止日期无效")
        response = self.request("GET", DATA_URL, headers={"Accept": "text/csv"})
        rows = parse_shiller_valuation(response.text, symbol, start, end)
        return self.result(rows, source_url=DATA_URL, frequency="monthly")
