"""Compact, source-aware analytics for the local strategy portfolio."""

from __future__ import annotations

import math
from bisect import bisect_left
from datetime import date
from typing import Any


def _session_date(value: Any) -> str | None:
    text = str(value or "").strip()
    if len(text) == 8 and text.isdigit():
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    if len(text) < 10:
        return None
    candidate = text[:10]
    try:
        date.fromisoformat(candidate)
    except ValueError:
        return None
    return candidate


def nav_points(paper: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Return one positive observation per date without changing its source basis."""
    if not isinstance(paper, dict):
        return []
    rows = paper.get("nav_history")
    if not isinstance(rows, list):
        return []
    points: dict[str, float] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        day = _session_date(row.get("date") or row.get("trade_date"))
        raw = row.get("nav", row.get("equity", row.get("value")))
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if day and math.isfinite(value) and value > 0:
            points[day] = value
    return [{"date": day, "value": value} for day, value in sorted(points.items())]


def curve_metrics(points: list[dict[str, Any]]) -> dict[str, Any]:
    if len(points) < 2:
        return {
            "available": False,
            "reason": "迁移账仅有当前截面，缺少可计算的连续净值曲线",
            "observations": len(points),
        }
    values = [float(point["value"]) for point in points]
    first, last = values[0], values[-1]
    peak = values[0]
    max_drawdown = 0.0
    for value in values:
        peak = max(peak, value)
        max_drawdown = min(max_drawdown, value / peak - 1.0)
    return {
        "available": True,
        "observations": len(points),
        "start": points[0]["date"],
        "end": points[-1]["date"],
        "return_pct": (last / first - 1.0) * 100,
        "max_drawdown_pct": max_drawdown * 100,
        "current_drawdown_pct": (last / peak - 1.0) * 100,
    }


def signal_sort_value(row: dict[str, Any]) -> float:
    for key in ("weight", "score"):
        try:
            value = float(row.get(key))
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            return value
    return 0.0


def sampled_points(points: list[dict[str, Any]], limit: int = 320) -> list[dict[str, Any]]:
    if len(points) <= limit:
        return points
    indexes = {
        round(index * (len(points) - 1) / (limit - 1))
        for index in range(limit)
    }
    return [points[index] for index in sorted(indexes)]


def aligned_comparison(curves: list[dict[str, Any]], limit: int = 320) -> dict[str, Any]:
    """Rebase every usable curve from the latest common start to compare shape only."""
    unique = {}
    for curve in curves:
        identifier = str(curve.get("id") or "")
        if identifier and identifier not in unique and len(curve.get("points") or []) >= 2:
            unique[identifier] = curve
    usable = list(unique.values())
    if not usable:
        return {
            "available": False,
            "reason": "暂无两套以上连续曲线可做共同起点比较",
            "comparison_start": None,
            "series": [],
        }
    comparison_start = max(str(curve["points"][0]["date"]) for curve in usable)
    series = []
    for curve in usable:
        points = curve["points"]
        start_index = bisect_left([point["date"] for point in points], comparison_start)
        selected = points[start_index:]
        if len(selected) < 2:
            continue
        base = float(selected[0]["value"])
        normalized = [
            {"date": point["date"], "value": float(point["value"]) / base * 100}
            for point in selected
        ]
        series.append({
            "id": curve["id"],
            "label": curve.get("label") or curve["id"],
            "basis": curve.get("basis"),
            "account_id": curve.get("account_id"),
            "strategies": curve.get("strategies") or [],
            "points": sampled_points(normalized, limit),
        })
    series.sort(key=lambda item: item["id"])
    return {
        "available": len(series) >= 2,
        "reason": None if len(series) >= 2 else "共同起点之后不足两套连续曲线",
        "comparison_start": comparison_start,
        "series": series,
    }
