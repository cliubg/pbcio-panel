"""Compose index-level market environment panels from one published snapshot."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any

from .index_analysis import (
    BOND_10Y,
    BROAD_BENCHMARKS,
    _bond_series,
    equity_risk_premium,
    fear_greed,
    observation_input_status,
)

_INPUT_FIELDS = (
    "available",
    "source",
    "sources",
    "first_date",
    "latest_date",
    "row_count",
    "reason",
)
_EVIDENCE_FIELDS = {
    "daily": ("date", "close"),
    "index_valuation": ("date", "pe", "long_rate"),
    "yield_curve": (
        "date",
        "term_years",
        "yield",
        "raw_value_percent",
        "value",
        "unit",
    ),
}


def _rows(observation: dict[str, Any] | None) -> list[dict[str, Any]]:
    rows = (observation or {}).get("rows") or []
    return [row for row in rows if isinstance(row, dict)]


def _input_status(
    dataset: str,
    observation: dict[str, Any] | None,
) -> dict[str, Any]:
    status = observation_input_status(dataset, observation or {})
    return {field: status.get(field) for field in _INPUT_FIELDS}


def _sources(rows: list[dict[str, Any]]) -> list[str]:
    return sorted({
        str(row.get("source"))
        for row in rows
        if row.get("source")
    })


def _source(observation: dict[str, Any] | None, rows: list[dict[str, Any]]) -> str:
    explicit = str((observation or {}).get("source") or "")
    if explicit:
        return explicit
    sources = _sources(rows)
    return sources[0] if len(sources) == 1 else ""


def _latest_date(rows: list[dict[str, Any]]) -> str | None:
    dates = sorted(
        str(row.get("date"))[:10]
        for row in rows
        if row.get("date")
    )
    return dates[-1] if dates else None


def _present_fields(dataset: str, rows: list[dict[str, Any]]) -> list[str]:
    return [
        field
        for field in _EVIDENCE_FIELDS[dataset]
        if any(row.get(field) is not None for row in rows)
    ]


def _evidence_ref(
    *,
    dataset: str,
    symbol: str,
    observation: dict[str, Any] | None,
    generation: int,
) -> dict[str, Any]:
    rows = _rows(observation)
    source = _source(observation, rows)
    as_of = _latest_date(rows)
    fields = _present_fields(dataset, rows)
    identity = {
        "generation": generation,
        "dataset": dataset,
        "symbol": symbol,
        "source": source,
        "as_of": as_of,
        "fields": fields,
    }
    digest = hashlib.sha256(
        json.dumps(identity, ensure_ascii=True, sort_keys=True).encode()
    ).hexdigest()[:20]
    return {
        "evidence_id": f"ev-{digest}",
        **identity,
    }


def _gap(
    panel: str,
    dataset: str,
    reason: str,
    latest_date: str | None,
) -> dict[str, Any]:
    return {
        "panel": panel,
        "dataset": dataset,
        "reason": reason,
        "last_available_date": latest_date,
    }


def _erp_payload(
    valuations: dict[str, Any] | None,
    bonds: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    valuation_rows = _rows(valuations)
    bond_rows = _rows(bonds)
    if _bond_series(bond_rows):
        result = equity_risk_premium(valuation_rows, bond_rows)
    else:
        result = {
            "available": False,
            "reason": "缺少 10 年期国债收益率；请先同步中债或美国财政部曲线",
        }
    available = bool(result.get("available"))
    percentile = result.get("percentile")
    if not available:
        status = "missing"
    elif percentile is None:
        status = "partial"
    else:
        status = "ready"

    history = [
        {
            "valuation_date": str(point.get("date")),
            "bond_observation_date": point.get("bond_observation_date"),
            "spread_pct": point.get("erp"),
            "pe": point.get("pe"),
            "bond_yield_pct": point.get("bond_yield"),
        }
        for point in result.get("series") or []
    ]
    latest_pe = result.get("latest_pe")
    reason = result.get("reason")
    if status == "partial":
        reason = "历史样本少于 12 个，当前股债收益差可读但历史分位和 zscore 不可用"
    payload = {
        "available": available,
        "status": status,
        "current_spread_pct": result.get("latest"),
        "historical_percentile": percentile,
        "zscore": result.get("zscore"),
        "pe_input": latest_pe,
        "earnings_yield_pct": (
            round(100.0 / float(latest_pe), 2)
            if isinstance(latest_pe, (int, float)) and latest_pe > 0
            else None
        ),
        "bond_yield_input": result.get("latest_bond_yield"),
        "valuation_date": result.get("latest_date"),
        "bond_observation_date": result.get("latest_bond_observation_date"),
        "sample_count": int(result.get("samples") or 0),
        "history_start": result.get("history_start"),
        "history": history,
        "sources": sorted(set(_sources(valuation_rows) + _sources(bond_rows))),
    }
    for source_field, dto_field in (
        ("mean", "mean_pct"),
        ("band_low", "band_low_pct"),
        ("band_high", "band_high_pct"),
    ):
        if result.get(source_field) is not None:
            payload[dto_field] = result[source_field]
    if reason:
        payload["reason"] = reason

    gaps = []
    if not valuation_rows:
        gaps.append(_gap(
            "erp",
            "index_valuation",
            reason or "缺少指数市盈率",
            None,
        ))
    elif not bond_rows:
        gaps.append(_gap(
            "erp",
            "yield_curve",
            reason or "缺少 10 年期国债收益率",
            None,
        ))
    elif status == "missing":
        gaps.append(_gap(
            "erp",
            "index_valuation+yield_curve",
            reason or "市盈率与国债收益率没有重叠日期",
            _latest_date(valuation_rows),
        ))
    elif status == "partial":
        gaps.append(_gap(
            "erp",
            "index_valuation",
            reason or "历史样本不足",
            result.get("latest_date"),
        ))
    return payload, gaps


def _fear_greed_payload(
    daily: dict[str, Any] | None,
    bonds: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    daily_rows = _rows(daily)
    bond_rows = _rows(bonds)
    result = fear_greed(daily_rows, bond_rows)
    available = bool(result.get("available"))
    components = [dict(component) for component in result.get("components") or []]
    omitted = [
        str(component.get("key"))
        for component in components
        if not component.get("available")
    ]
    if not available:
        status = "missing"
    elif omitted:
        status = "partial"
    else:
        status = "ready"
    reason = result.get("reason")
    if status == "partial":
        reason = "简化恐贪分数可计算，但避险需求缺少当前与 20 个交易日前可对应的债券观察"
    payload = {
        "available": available,
        "status": status,
        "score": result.get("score"),
        "label": result.get("label"),
        "market_observation_date": result.get("market_observation_date"),
        "bond_observation_date": result.get("bond_observation_date"),
        "previous_bond_observation_date": result.get("previous_bond_observation_date"),
        "observations": int(result.get("observations") or 0),
        "history_start": result.get("history_start"),
        "history_change_20d": result.get("history_change_20d"),
        "components": components,
        "history": result.get("history") or [],
        "regime_distribution": result.get("regime_distribution") or [],
        "omitted_inputs": omitted,
        "sources": sorted(set(_sources(daily_rows) + _sources(bond_rows))),
    }
    if reason:
        payload["reason"] = reason

    gaps = []
    if not available:
        gaps.append(_gap(
            "fear_greed",
            "daily",
            reason or "至少需要 130 个交易日才能计算恐贪指数",
            _latest_date(daily_rows),
        ))
    elif status == "partial":
        gaps.append(_gap(
            "fear_greed",
            "yield_curve",
            reason or "避险需求缺少债券观察",
            _latest_date(bond_rows),
        ))
    return payload, gaps


def _item_status(erp: dict[str, Any], fear: dict[str, Any]) -> str:
    if erp["status"] == "ready" and fear["status"] == "ready":
        return "ready"
    if erp["available"] or fear["available"]:
        return "partial"
    return "missing"


def _environment_id(
    generation: int,
    requested_as_of: str | None,
    combinations: Sequence[tuple[str, str]],
) -> str:
    canonical = sorted(f"{symbol}:{market}" for symbol, market in combinations)
    payload = {
        "generation": generation,
        "as_of": requested_as_of,
        "combinations": canonical,
    }
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=True, sort_keys=True).encode()
    ).hexdigest()[:20]
    return f"idxme-{digest}"


def build_market_environment(
    daily_by_symbol: dict[str, dict[str, Any]],
    valuations_by_symbol: dict[str, dict[str, Any]],
    bonds_by_market: dict[str, dict[str, Any]],
    requested_combinations: Sequence[tuple[str, str]],
    generation: int,
    requested_as_of: str | None,
) -> dict[str, Any]:
    """Return independent benchmark and bond-leg panels from one snapshot."""
    benchmark_meta = {
        symbol: {"name": name, "market": market}
        for symbol, name, market in BROAD_BENCHMARKS
    }
    items = []
    for benchmark_symbol, bond_market in requested_combinations:
        if benchmark_symbol not in benchmark_meta:
            raise ValueError(f"未知或非宽基指数：{benchmark_symbol}")
        if bond_market not in BOND_10Y:
            raise ValueError(f"不支持的债券市场：{bond_market}")
        daily = daily_by_symbol.get(benchmark_symbol)
        valuations = valuations_by_symbol.get(benchmark_symbol)
        bonds = bonds_by_market.get(bond_market)
        erp, erp_gaps = _erp_payload(valuations, bonds)
        fear, fear_gaps = _fear_greed_payload(daily, bonds)
        meta = benchmark_meta[benchmark_symbol]
        items.append({
            "benchmark_symbol": benchmark_symbol,
            "benchmark_name": meta["name"],
            "benchmark_market": meta["market"],
            "role": "research_object",
            "bond_leg": {
                "market": bond_market,
                "label": f"{bond_market}10Y",
                "symbol": BOND_10Y[bond_market],
            },
            "status": _item_status(erp, fear),
            "erp": erp,
            "fear_greed": fear,
            "inputs": {
                "daily": _input_status("daily", daily),
                "valuation": _input_status("index_valuation", valuations),
                "bond": _input_status("yield_curve", bonds),
            },
            "evidence": [
                _evidence_ref(
                    dataset="daily",
                    symbol=benchmark_symbol,
                    observation=daily,
                    generation=generation,
                ),
                _evidence_ref(
                    dataset="index_valuation",
                    symbol=benchmark_symbol,
                    observation=valuations,
                    generation=generation,
                ),
                _evidence_ref(
                    dataset="yield_curve",
                    symbol=BOND_10Y[bond_market],
                    observation=bonds,
                    generation=generation,
                ),
            ],
            "gaps": [*erp_gaps, *fear_gaps],
        })

    if all(item["status"] == "ready" for item in items):
        status = "ready"
    elif all(item["status"] == "missing" for item in items):
        status = "missing"
    else:
        status = "partial"
    incomplete = sum(item["status"] != "ready" for item in items)
    warnings = []
    if status == "missing":
        warnings.append("请求范围内没有可用的股债收益差或简化恐贪面板")
    elif status == "partial":
        warnings.append(f"{incomplete}/{len(items)} 个宽基与债券腿组合存在数据缺口")

    return {
        "schema_version": 1,
        "scope_mode": "standalone",
        "environment_id": _environment_id(
            generation,
            requested_as_of,
            requested_combinations,
        ),
        "snapshot_id": None,
        "research_set_revision": None,
        "generation": generation,
        "requested_as_of": requested_as_of,
        "status": status,
        "requested_combinations": [
            {
                "benchmark_symbol": symbol,
                "bond_market": market,
            }
            for symbol, market in requested_combinations
        ],
        "items": items,
        "warnings": warnings,
    }
