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


def _finite(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _symbol(row: dict[str, Any]) -> str:
    return str(row.get("symbol") or row.get("code") or row.get("ts_code") or "").strip().upper()


def signal_change(
    current: dict[str, Any] | None, previous: dict[str, Any] | None, limit: int = 12,
) -> dict[str, Any]:
    """Compare actual target weights, falling back to top scores for score-only runs."""
    if not isinstance(current, dict) or not isinstance(previous, dict):
        return {"available": False, "reason": "尚无可比较的两次成功信号运行"}

    def selected(result: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
        rows = [row for row in result.get("signals", []) if isinstance(row, dict) and _symbol(row)]
        weighted = [row for row in rows if _finite(row.get("weight")) > 0]
        if weighted:
            return weighted, "positive_target_weights"
        ranked = sorted(rows, key=signal_sort_value, reverse=True)[:20]
        return ranked, "top_scores"

    current_rows, current_basis = selected(current)
    previous_rows, previous_basis = selected(previous)
    if not current_rows or not previous_rows:
        return {
            "available": False,
            "reason": "至少一次运行没有可比较的信号",
            "current_input_as_of": current.get("input_as_of"),
            "previous_input_as_of": previous.get("input_as_of"),
        }

    def mapping(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        ranked = sorted(rows, key=signal_sort_value, reverse=True)
        return {
            _symbol(row): {
                "symbol": _symbol(row),
                "weight": _finite(row.get("weight")),
                "score": _finite(row.get("score")),
                "rank": index + 1,
            }
            for index, row in enumerate(ranked)
        }

    current_map, previous_map = mapping(current_rows), mapping(previous_rows)
    current_symbols, previous_symbols = set(current_map), set(previous_map)
    retained = current_symbols & previous_symbols
    denominator = max(len(current_symbols), len(previous_symbols), 1)
    weight_turnover = 0.5 * sum(
        abs(current_map.get(symbol, {}).get("weight", 0) - previous_map.get(symbol, {}).get("weight", 0))
        for symbol in current_symbols | previous_symbols
    )
    changes = []
    for symbol in current_symbols | previous_symbols:
        now, before = current_map.get(symbol), previous_map.get(symbol)
        current_weight = now["weight"] if now else 0.0
        previous_weight = before["weight"] if before else 0.0
        changes.append({
            "symbol": symbol,
            "status": "new" if before is None else "exit" if now is None else "retained",
            "current_weight": current_weight,
            "previous_weight": previous_weight,
            "delta_weight": current_weight - previous_weight,
            "current_rank": now["rank"] if now else None,
            "previous_rank": before["rank"] if before else None,
        })
    changes.sort(key=lambda row: abs(row["delta_weight"]), reverse=True)
    entrants = sorted(
        (row for row in changes if row["status"] == "new"),
        key=lambda row: row["current_weight"], reverse=True,
    )
    exits = sorted(
        (row for row in changes if row["status"] == "exit"),
        key=lambda row: row["previous_weight"], reverse=True,
    )
    return {
        "available": True,
        "basis": current_basis if current_basis == previous_basis else "mixed",
        "current_input_as_of": current.get("input_as_of"),
        "previous_input_as_of": previous.get("input_as_of"),
        "current_count": len(current_symbols),
        "previous_count": len(previous_symbols),
        "retained_count": len(retained),
        "overlap_pct": len(retained) / denominator * 100,
        "turnover_pct": weight_turnover * 100 if current_basis == previous_basis == "positive_target_weights" else None,
        "entrants_count": len(entrants),
        "exits_count": len(exits),
        "entrants": entrants[:limit],
        "exits": exits[:limit],
        "changes": changes[:limit],
    }


def run_reliability(rows: list[dict[str, Any]], limit: int = 12) -> dict[str, Any]:
    """Summarize recent terminal receipts without re-reading strategy result payloads."""
    terminal = [
        {
            "id": str(row.get("id") or ""),
            "mode": str(row.get("mode") or ""),
            "status": str(row.get("status") or ""),
            "health": str(row.get("health") or ""),
            "created_at": row.get("created_at"),
            "finished_at": row.get("finished_at"),
            "error": row.get("error"),
        }
        for row in rows
        if row.get("status") in {"succeeded", "failed", "cancelled"}
    ][:limit]
    if not terminal:
        return {"available": False, "reason": "尚无已结束任务", "states": []}
    succeeded = [row for row in terminal if row["status"] == "succeeded" and row["health"] != "HALT"]
    halted = [row for row in terminal if row["health"] == "HALT"]
    failed = [row for row in terminal if row["status"] == "failed"]
    cancelled = [row for row in terminal if row["status"] == "cancelled"]
    failure_streak = 0
    last_failure_at = None
    for row in terminal:
        unhealthy = row["status"] in {"failed", "cancelled"} or row["health"] == "HALT"
        if not unhealthy:
            break
        failure_streak += 1
        if last_failure_at is None:
            last_failure_at = row.get("finished_at") or row.get("created_at")
    return {
        "available": True,
        "total": len(terminal),
        "success_count": len(succeeded),
        "failed_count": len(failed),
        "halt_count": len(halted),
        "cancelled_count": len(cancelled),
        "success_rate_pct": len(succeeded) / len(terminal) * 100,
        "failure_streak": failure_streak,
        "last_failure_at": last_failure_at,
        "states": list(reversed(terminal)),
    }


def model_iteration(
    active_model: Any, training_result: dict[str, Any] | None, *,
    run_id: str | None = None, trained_at: Any = None,
) -> dict[str, Any]:
    """Describe the latest candidate without treating validation as deployment."""
    if not isinstance(training_result, dict):
        return {"available": False, "reason": "尚无已验证候选"}
    candidate = training_result.get("candidate") if isinstance(training_result.get("candidate"), dict) else {}
    validation = training_result.get("validation") if isinstance(training_result.get("validation"), dict) else {}
    replay = validation.get("replay") if isinstance(validation.get("replay"), dict) else {}
    candidate_hash = str(candidate.get("sha256") or training_result.get("model_version") or "")
    active_hash = str(active_model or "")
    validation_status = str(validation.get("status") or "")
    active_matches = bool(active_hash and candidate_hash and active_hash == candidate_hash)
    ready = validation_status == "passed" and bool(candidate_hash) and not active_matches
    return {
        "available": bool(candidate_hash),
        "reason": None if candidate_hash else "候选缺少模型校验值",
        "active_version": active_hash or None,
        "candidate_version": candidate_hash or None,
        "candidate_run_id": run_id,
        "trained_at": trained_at,
        "input_as_of": training_result.get("input_as_of"),
        "validation_status": validation_status or None,
        "validation_signal_date": validation.get("signal_date"),
        "validation_signal_count": validation.get("signal_count"),
        "active_matches_candidate": active_matches,
        "ready_for_activation": ready,
        "decision": "active" if active_matches else "pending_activation" if ready else "review",
        "replay": {
            "status": replay.get("status"),
            "start_date": replay.get("start_date"),
            "end_date": replay.get("end_date"),
            "days": replay.get("days"),
            "trades": replay.get("trades"),
            "cash_error": replay.get("cash_error"),
            "simulation_return_pct": _finite(replay.get("simulation_return")) * 100
            if replay.get("simulation_return") is not None else None,
        },
    }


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
