"""Pure date expansion and scope-safe observation watermarks.

``date_batches`` returns ``requests`` (source params with one ISO ``date`` each),
``dates``, inclusive ``window_start/window_end``, ``remaining`` and a candidate
``backfill_cursor``. Dates are ascending. A round spans at most 90 calendar days;
Saturday/Sunday are omitted. Exchange holidays are NOT inferred here.

Persist state under ``scope_watermark_key(source, dataset, original_params)``:
``{last_successful_date: ISO|null, backfill_cursor: ISO|null}``. Use request E/O
and exchange values, not normalized row.market=CN. Only a nonempty, complete,
successful publication advances the actual observation watermark. Skipped,
empty, failed and partial results do not. The cursor returned by the planner is
only a proposal: commit it AFTER the round's child jobs complete. On failure keep
or reset the cursor to the earliest unresolved requested date. A dispatched job
is not publication. This separates recovery progress from data freshness.
"""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from datetime import date, datetime, timedelta
from typing import Any

MAX_BATCH_CALENDAR_DAYS = 90
DEFAULT_OVERLAP_BUSINESS_DAYS = 7
_CONTROLS = {
    "latest_business_days", "overlap_business_days", "backfill_cursor", "rolling_days",
    "date", "start_date", "end_date",
}
_SCOPE_FIELDS = (
    "market", "exchange", "asset_type", "actual_equity_contracts", "catalog_source",
    "all_symbols", "follow_routes", "native_symbol", "series_id", "price_basis",
    "adjustment", "feed",
)


def _day(value: date | str) -> date:
    if isinstance(value, datetime):
        raise ValueError("日期参数须为date或ISO日期，不接受含时区时刻")
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValueError("日期参数须为date或ISO日期")
    return date.fromisoformat(value)


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"{name}须为正整数")
    try:
        result = int(value)
    except ValueError:
        raise ValueError(f"{name}须为正整数") from None
    if not 1 <= result <= 366:
        raise ValueError(f"{name}须在1至366之间")
    return result


def _business_start(anchor: date, count: int) -> date:
    """First of ``count`` weekdays ending on/before anchor, inclusive."""
    day = anchor
    seen = 0
    while True:
        if day.weekday() < 5:
            seen += 1
            if seen == count:
                return day
        day -= timedelta(days=1)


def _next_weekday(day: date) -> date:
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def date_batches(
    params: dict[str, Any], last_successful_date: date | str | None,
    now_date: date | str,
) -> dict[str, Any]:
    """Expand exact-date requests without mutating params or advancing any state.

    Routine lookback is max(latest_business_days, overlap_business_days). With a
    watermark the round also overlaps the last published date by the configured
    weekdays, so a 14-day outage never collapses to the most recent three days.
    A supplied backfill_cursor resumes inclusively without re-adding overlap.
    Date-range/rolling controls are removed from child params to avoid conflicting
    filters. Overlap defaults to seven weekdays and may be explicitly configured.
    """
    latest = _positive_int(params.get("latest_business_days", 3), "latest_business_days")
    overlap = _positive_int(params.get("overlap_business_days", DEFAULT_OVERLAP_BUSINESS_DAYS),
                            "overlap_business_days")
    today = _day(now_date)
    previous = _day(last_successful_date) if last_successful_date else None
    if previous and previous > today:
        raise ValueError("成功水位不能晚于当前观察日")
    cursor = params.get("backfill_cursor")
    if cursor:
        start = _next_weekday(_day(cursor))
    else:
        start = _business_start(today, max(latest, overlap))
        if previous:
            start = min(start, _business_start(previous, overlap))
    end = min(today, start + timedelta(days=MAX_BATCH_CALENDAR_DAYS - 1))
    dates = []
    day = start
    while day <= end:
        if day.weekday() < 5:
            dates.append(day.isoformat())
        day += timedelta(days=1)
    next_day = _next_weekday(end + timedelta(days=1)) if start <= today else start
    remaining = bool(dates and next_day <= today)
    base = {key: deepcopy(value) for key, value in params.items() if key not in _CONTROLS}
    requests = [{**deepcopy(base), "date": stamp} for stamp in dates]
    return {
        "requests": requests, "dates": dates,
        "window_start": start.isoformat() if dates else None,
        "window_end": end.isoformat() if dates else None,
        "remaining": remaining,
        "backfill_cursor": next_day.isoformat() if remaining else None,
        "last_successful_date": previous.isoformat() if previous else None,
        "overlap_business_days": overlap,
    }


def scope_watermark_key(source: str, dataset: str, params: dict[str, Any]) -> str:
    """Separate market/date batches from entities and order-independent groups.

    Dates, overlap, rolling windows, cursors, credentials and arbitrary config are
    excluded. The actual executing source belongs in this key, not merely a
    coordinator's entry-point source. Do not write a watermark for dispatch-only
    coordinator results.
    """
    if not all(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value)
               for value in (source, dataset)):
        raise ValueError("来源及数据集标识无效")
    symbol = params.get("symbol")
    symbols = params.get("symbols")
    if symbol and symbols:
        raise ValueError("水位范围不能同时指定symbol与symbols")
    scope = {key: params[key] for key in _SCOPE_FIELDS if params.get(key) not in (None, "", False)}
    if symbol:
        scope.update(kind="entity", symbol=str(symbol))
    elif symbols is not None:
        if not isinstance(symbols, list) or any(not isinstance(value, str) for value in symbols):
            raise ValueError("symbols须为字符串列表")
        scope.update(kind="explicit_group", symbols=sorted(set(symbols)))
    else:
        scope["kind"] = "catalog_universe" if params.get("all_symbols") else "market_batch"
    encoded = json.dumps(scope, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return f"{source}:{dataset}:{hashlib.sha256(encoded.encode()).hexdigest()}"


def watermark_after_publish(
    previous: date | str | None, observation_date: date | str | None, *,
    published: bool, rows_received: int, skipped: bool = False, partial: bool = False,
) -> str | None:
    """Return a monotonic observation watermark; never infer it from request.date."""
    prior = _day(previous) if previous else None
    if not published or skipped or partial or rows_received <= 0 or not observation_date:
        return prior.isoformat() if prior else None
    actual = _day(observation_date)
    return max(prior, actual).isoformat() if prior else actual.isoformat()
