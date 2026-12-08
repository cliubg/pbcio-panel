"""Verified adjustment windows stored in the same Parquet revision as their events."""

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import uuid4

import polars as pl

from app.data_providers.adjustment import AdjustmentWindow
from app.services.fs_utils import atomic_write_text

_KEY = "pbcio.adjustment.coverage.v1"
_REBUILD_KEY = "pbcio.adjustment.enriched_rebuild.v1"


@dataclass(frozen=True)
class AdjustmentRebuild:
    generation: str
    symbols: tuple[str, ...]


@dataclass(frozen=True, order=True)
class _Range:
    start: int
    end: int
    provider: str


def archived_adjustment_metadata(path: Path) -> dict[str, str]:
    source = pl.read_parquet_metadata(path) if path.is_file() else {}
    return {key: source[key] for key in (_KEY, _REBUILD_KEY) if key in source}


def _applied_path(path: Path) -> Path:
    return path.with_name("enriched-revision")


def _pending_rebuild(path: Path, metadata: dict[str, str]) -> AdjustmentRebuild | None:
    if _REBUILD_KEY not in metadata:
        return None
    generation, symbols = json.loads(metadata[_REBUILD_KEY])
    try:
        if _applied_path(path).read_text(encoding="utf-8") == generation:
            return None
    except FileNotFoundError:
        pass
    return AdjustmentRebuild(generation, tuple(symbols))


def pending_adjustment_rebuild(path: Path) -> AdjustmentRebuild | None:
    return _pending_rebuild(path, archived_adjustment_metadata(path))


def record_adjustment_changes(
    path: Path, previous: dict[str, str], metadata: dict[str, str], affected: list[str],
) -> None:
    if affected:
        pending = _pending_rebuild(path, previous)
        carried = pending.symbols if pending else ()
        metadata[_REBUILD_KEY] = json.dumps([uuid4().hex, sorted(set(affected).union(carried))], separators=(",", ":"))
    elif _REBUILD_KEY in previous:
        metadata[_REBUILD_KEY] = previous[_REBUILD_KEY]


def acknowledge_adjustment_rebuild(path: Path, pending: AdjustmentRebuild | None) -> None:
    if pending is not None:
        atomic_write_text(_applied_path(path), pending.generation, durable=True)


def _load(metadata: dict[str, str]) -> dict[str, list[_Range]]:
    ranges: dict[str, list[_Range]] = defaultdict(list)
    value = metadata.get(_KEY)
    if value is not None:
        for provider, first, last, symbols in json.loads(value):
            start, end = date.fromisoformat(first), date.fromisoformat(last)
            if start > end or not provider:
                raise ValueError("除权区间归档格式异常")
            for symbol in symbols:
                ranges[symbol].append(_Range(start.toordinal(), end.toordinal(), provider))
    return ranges


def complete_adjustment_windows(
    path: Path, symbols: list[str], start: date, end: date,
) -> dict[str, str]:
    ranges = _load(archived_adjustment_metadata(path))
    first, last = start.toordinal(), end.toordinal()
    return {
        symbol: item.provider
        for symbol in symbols
        for item in ranges.get(symbol, ())
        if item.start <= first <= last <= item.end
    }


def adjustment_coverage_summary(path: Path, symbols: list[str], start: date | None, end: date) -> dict:
    ranges = _load(archived_adjustment_metadata(path)) if start else {}
    requested = frozenset(symbols)
    first = start.toordinal() if start else None
    eligible = {
        symbol: [item for item in ranges.get(symbol, ()) if item.start <= first <= item.end]
        for symbol in requested
    } if first is not None else {}
    observed_end = max((item.end for items in eligible.values() for item in items), default=None)
    through = min(end.toordinal(), observed_end) if observed_end is not None else None
    count = sum(any(item.end >= through for item in items) for items in eligible.values()) if through else 0
    return {
        "start": start.isoformat() if start else None,
        "through": date.fromordinal(through).isoformat() if through else None,
        "confirmed_symbols": count,
        "requested_symbols": len(requested),
    }


def _subtract(ranges: list[_Range], start: int, end: int) -> list[_Range]:
    kept = []
    for item in ranges:
        if item.end < start or item.start > end:
            kept.append(item)
            continue
        if item.start < start:
            kept.append(_Range(item.start, start - 1, item.provider))
        if item.end > end:
            kept.append(_Range(end + 1, item.end, item.provider))
    return kept


def _coalesce(ranges: list[_Range]) -> list[_Range]:
    merged: list[_Range] = []
    for item in sorted(ranges):
        if merged and item.start <= merged[-1].end + 1 and item.provider == merged[-1].provider:
            previous = merged.pop()
            item = _Range(previous.start, max(previous.end, item.end), item.provider)
        merged.append(item)
    return merged


def adjustment_coverage_metadata(
    previous: dict[str, str], changed: pl.DataFrame, provider: str, window: AdjustmentWindow | None,
) -> dict[str, str]:
    ranges = _load(previous)
    if ranges:
        for symbol, day in changed.iter_rows():
            if day is not None and symbol in ranges:
                point = day.toordinal()
                ranges[symbol] = _subtract(ranges[symbol], point, point)
    if window is not None:
        start, end = window.start.toordinal(), window.end.toordinal()
        for symbol in window.observed_symbols:
            remaining = _subtract(ranges[symbol], start, end)
            if symbol in window.covered_symbols:
                remaining.append(_Range(start, end, provider))
            ranges[symbol] = _coalesce(remaining)
    groups: dict[_Range, list[str]] = defaultdict(list)
    for symbol, items in ranges.items():
        for item in items:
            groups[item].append(symbol)
    if not groups:
        return {}
    rows = [
        [item.provider, date.fromordinal(item.start).isoformat(), date.fromordinal(item.end).isoformat(), sorted(symbols)]
        for item, symbols in sorted(groups.items())
    ]
    return {_KEY: json.dumps(rows, separators=(",", ":"))}
