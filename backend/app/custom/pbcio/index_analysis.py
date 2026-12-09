"""Index analytics: fear & greed, equity risk premium and trend metrics.

The module keeps pure calculations separate from storage so the API can return
a compact, auditable analysis and the tests can use fixed fixtures.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from datetime import date
from itertools import pairwise
from statistics import mean, median, pstdev
from typing import Any

from app.data_providers.pbcio.macro import TREASURY_CURVE_SYMBOL

BOND_10Y = {"CN": "CGB.CN", "US": TREASURY_CURVE_SYMBOL}
BROAD_BENCHMARKS = (
    ("000300.SH", "沪深300", "CN"),
    ("000016.SH", "上证50", "CN"),
    ("000510.SH", "中证A500", "CN"),
    ("000905.SH", "中证500", "CN"),
    ("000852.SH", "中证1000", "CN"),
    ("000688.SH", "科创50", "CN"),
    ("SPX.US", "标普500", "US"),
)
MARKET_BENCHMARKS = (
    ("000300.SH", "沪深300", "CN"),
    ("HSI.HK", "恒生指数", "HK"),
    ("SPX.US", "标普500", "US"),
)
FEAR_GREED_BANDS = (
    (20, "极度恐惧"), (40, "恐惧"), (60, "中性"), (80, "贪婪"), (101, "极度贪婪"),
)
HOLDING_PERIOD_HORIZONS = (
    (20, "20 个交易日"),
    (60, "60 个交易日"),
    (120, "120 个交易日"),
    (240, "240 个交易日"),
)
HOLDING_PERIOD_BANDS = (
    (-math.inf, -20.0, "≤ -20%", "negative"),
    (-20.0, -10.0, "-20% ~ -10%", "negative"),
    (-10.0, -5.0, "-10% ~ -5%", "negative"),
    (-5.0, 0.0, "-5% ~ 0%", "negative"),
    (0.0, 5.0, "0% ~ 5%", "positive"),
    (5.0, 10.0, "5% ~ 10%", "positive"),
    (10.0, 20.0, "10% ~ 20%", "positive"),
    (20.0, 30.0, "20% ~ 30%", "positive"),
    (30.0, math.inf, "> 30%", "positive"),
)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _percent_rank(values: list[float], value: float) -> float:
    if not values:
        return 50.0
    return 100.0 * sum(1 for item in values if item <= value) / len(values)


def _percentile(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * percentile / 100.0
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    weight = rank - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _closes(rows: list[dict[str, Any]]) -> list[tuple[str, float]]:
    points = []
    for row in rows:
        close = row.get("close")
        day = str(row.get("date") or "")
        if isinstance(close, (int, float)) and close > 0 and day:
            points.append((day, float(close)))
    points.sort(key=lambda item: item[0])
    dedup = {}
    for day, close in points:
        dedup[day] = close
    return sorted(dedup.items())


def observation_input_status(dataset: str, observation: dict[str, Any]) -> dict[str, Any]:
    """Describe the exact snapshot an index analysis consumed.

    The analysis endpoint receives observation responses rather than bare row
    lists so the UI can distinguish "no registered source" from "source is
    registered but has not published any rows". Dates come from the rows the
    calculation actually read, not from the request date.
    """
    rows = observation.get("rows") or []
    row_sources = sorted({
        str(row.get("source"))
        for row in rows
        if isinstance(row, dict) and row.get("source")
    })
    response_source = str(observation.get("source") or "")
    available_sources = sorted({
        str(item)
        for item in observation.get("available_sources") or []
        if item
    })
    dates = sorted({
        str(row.get("date"))[:10]
        for row in rows
        if isinstance(row, dict) and row.get("date")
    })
    reason = str(observation.get("reason") or "")
    return {
        "dataset": dataset,
        "available": bool(rows),
        "source": response_source or (row_sources[0] if len(row_sources) == 1 else ""),
        "sources": row_sources,
        "available_sources": available_sources,
        "source_registered": bool(response_source or available_sources or row_sources),
        "row_count": len(rows),
        "first_date": dates[0] if dates else None,
        "latest_date": dates[-1] if dates else None,
        "reason": reason or None,
    }


def _rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for previous, current in zip(closes[-period - 1:-1], closes[-period:], strict=False):
        change = current - previous
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    average_gain, average_loss = mean(gains), mean(losses)
    if average_loss == 0:
        return 100.0
    rs = average_gain / average_loss
    return 100.0 - 100.0 / (1.0 + rs)


def _annualized_vol(closes: list[float], period: int = 20) -> float | None:
    if len(closes) < period + 1:
        return None
    returns = [math.log(current / previous) for previous, current in zip(closes[-period - 1:-1], closes[-period:], strict=False)]
    if len(returns) < 2:
        return None
    return pstdev(returns) * math.sqrt(252) * 100.0


def _bond_series(rows: list[dict[str, Any]]) -> list[tuple[str, float]]:
    points = []
    for row in rows:
        term = row.get("term_years")
        value = row.get("raw_value_percent")
        if value is None:
            raw = row.get("value")
            if isinstance(raw, (int, float)):
                value = raw * 100.0 if str(row.get("unit")) == "ratio" else raw
        if value is None:
            value = row.get("yield")
        day = str(row.get("date") or "")
        if not day or not isinstance(value, (int, float)):
            continue
        if term is not None and abs(float(term) - 10.0) > 1e-6:
            continue
        points.append((day, float(value)))
    points.sort(key=lambda item: item[0])
    dedup = {}
    for day, value in points:
        dedup[day] = value
    return sorted(dedup.items())


def _value_on_or_before(series: list[tuple[str, float]], day: str) -> float | None:
    if not series:
        return None
    index = bisect_right([item[0] for item in series], day) - 1
    return series[index][1] if index >= 0 else None


def _fear_greed_label(score: float) -> str:
    return next(name for threshold, name in FEAR_GREED_BANDS if score < threshold)


def _fear_greed_history(
    points: list[tuple[str, float]], closes: list[float], bond_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return the recent simplified Fear & Greed path using only data known by each day."""
    momentum_by_index = {
        index: closes[index] / mean(closes[index - 124:index + 1]) - 1.0
        for index in range(124, len(closes))
    }
    volatility_by_index = {
        index: value
        for index in range(20, len(closes))
        if (value := _annualized_vol(closes[:index + 1])) is not None
    }
    momentum_values = [
        momentum_by_index[index] for index in range(124, len(closes))
    ]
    volatility_values = [
        volatility_by_index[index] for index in range(20, len(closes))
    ]
    bond = _bond_series(bond_rows)
    history = []
    for index in range(124, len(closes)):
        momentum = momentum_by_index[index]
        volatility = volatility_by_index[index]
        components = {
            "momentum": _percent_rank(momentum_values[:index - 124 + 1], momentum),
            "volatility": 100.0 - _percent_rank(volatility_values[:index - 20 + 1], volatility),
        }
        high_52 = max(closes[max(0, index - 251):index + 1])
        drawdown = closes[index] / high_52 - 1.0
        components["strength"] = _clamp(100.0 + drawdown * 200.0)
        rsi = _rsi(closes[:index + 1])
        if rsi is not None:
            components["rsi"] = _clamp(rsi)
        if bond and index >= 20:
            current_day = points[index][0]
            twenty_days_ago = points[index - 20][0]
            current_yield = _value_on_or_before(bond, current_day)
            prior_yield = _value_on_or_before(bond, twenty_days_ago)
            if current_yield is not None and prior_yield is not None:
                equity_return = closes[index] / closes[index - 20] - 1.0
                bond_return = -8.0 * (current_yield - prior_yield) / 100.0
                components["safe_haven"] = _clamp(50.0 + (equity_return - bond_return) * 500.0)
        score = round(mean(components.values()), 1)
        history.append({
            "date": points[index][0],
            "score": score,
            "label": _fear_greed_label(score),
            "components": {key: round(value, 1) for key, value in components.items()},
        })
    return history[-126:]


def fear_greed(rows: list[dict[str, Any]], bond_rows: list[dict[str, Any]]) -> dict[str, Any]:
    points = _closes(rows)
    closes = [close for _, close in points]
    if len(closes) < 130:
        return {"available": False, "reason": "至少需要 130 个交易日才能计算恐贪指数"}
    histories = []
    for index in range(124, len(closes)):
        window = closes[index - 124:index + 1]
        histories.append(closes[index] / mean(window) - 1)
    momentum_value = histories[-1]
    components = [{
        "key": "momentum", "label": "价格动量", "available": True,
        "value": momentum_value * 100, "unit": "%",
        "score": _percent_rank(histories, momentum_value),
        "note": "收盘价相对 125 日均线的偏离在历史分布中的位置",
    }]
    vol_history = []
    for index in range(20, len(closes)):
        value = _annualized_vol(closes[:index + 1])
        if value is not None:
            vol_history.append(value)
    if vol_history:
        vol_value = vol_history[-1]
        components.append({
            "key": "volatility", "label": "波动率", "available": True,
            "value": vol_value, "unit": "%",
            "score": 100.0 - _percent_rank(vol_history, vol_value),
            "note": "20 日年化波动率的历史分位，越高越恐惧",
        })
    high_52 = max(closes[-252:])
    drawdown = closes[-1] / high_52 - 1.0
    components.append({
        "key": "strength", "label": "价格强度", "available": True,
        "value": drawdown * 100, "unit": "%",
        "score": _clamp(100.0 + drawdown * 200.0),
        "note": "距 52 周高点的回撤，回撤越深越恐惧",
    })
    rsi = _rsi(closes)
    if rsi is not None:
        components.append({
            "key": "rsi", "label": "RSI(14)", "available": True,
            "value": rsi, "unit": "", "score": _clamp(rsi),
            "note": "14 日相对强弱指标",
        })
    bond = _bond_series(bond_rows)
    if bond and len(closes) > 20:
        current_day = points[-1][0]
        twenty_days_ago = points[-21][0]
        equity_return = closes[-1] / closes[-21] - 1.0
        current_yield = _value_on_or_before(bond, current_day)
        prior_yield = _value_on_or_before(bond, twenty_days_ago)
        if current_yield is not None and prior_yield is not None:
            bond_return = -8.0 * (current_yield - prior_yield) / 100.0
            components.append({
                "key": "safe_haven", "label": "避险需求", "available": True,
                "value": (equity_return - bond_return) * 100, "unit": "%",
                "score": _clamp(50.0 + (equity_return - bond_return) * 500.0),
                "note": "20 日股指收益相对 10 年期国债价格变动（久期按 8 年估算）",
            })
    else:
        components.append({
            "key": "safe_haven", "label": "避险需求", "available": False,
            "note": "需要 10 年期国债收益率；请先在数据源同步中债或美国财政部曲线",
        })
    available = [component for component in components if component.get("available")]
    score = mean(component["score"] for component in available)
    score = round(score, 1)
    label = _fear_greed_label(score)
    history = _fear_greed_history(points, closes, bond_rows)
    regime_counts = {name: 0 for _, name in FEAR_GREED_BANDS}
    for point in history:
        regime_counts[point["label"]] += 1
    regime_distribution = [
        {
            "label": name,
            "count": regime_counts[name],
            "pct": round(regime_counts[name] / len(history) * 100.0, 1) if history else 0.0,
        }
        for _, name in FEAR_GREED_BANDS
    ]
    return {
        "available": True, "score": score, "label": label,
        "components": components, "as_of": points[-1][0],
        "observations": len(closes),
        "history": history,
        "regime_distribution": regime_distribution,
        "history_change_20d": round(history[-1]["score"] - history[-21]["score"], 1) if len(history) >= 21 else None,
        "note": "简化版恐贪指数，纳入动量、波动率、价格强度、RSI 和避险需求；未纳入 CNN 原始的看跌/看涨比、VIX、垃圾债需求和纽交所高低点广度。",
    }


def equity_risk_premium(
    valuation_rows: list[dict[str, Any]], bond_rows: list[dict[str, Any]]
) -> dict[str, Any]:
    pe_points = []
    for row in valuation_rows:
        pe = row.get("pe")
        day = str(row.get("date") or "")
        if isinstance(pe, (int, float)) and pe > 0 and day:
            pe_points.append((day, float(pe), row.get("long_rate")))
    pe_points.sort(key=lambda item: item[0])
    if not pe_points:
        return {"available": False, "reason": "缺少指数市盈率；请先同步中证指数 PE 或标普 500 长期估值"}
    bond = _bond_series(bond_rows)
    bond_source = "国债曲线"
    if not bond:
        bond = [(day, float(long_rate)) for day, _, long_rate in pe_points
                if isinstance(long_rate, (int, float))]
        bond_source = "标普 500 长期估值内的长期国债利率"
        if not bond:
            return {"available": False, "reason": "缺少 10 年期国债收益率；请先同步中债或美国财政部曲线"}
    series = []
    for day, pe, _ in pe_points:
        bond_yield = _value_on_or_before(bond, day)
        if bond_yield is None:
            continue
        series.append({"date": day, "erp": 100.0 / pe - bond_yield, "pe": pe, "bond_yield": bond_yield})
    if not series:
        return {"available": False, "reason": "市盈率与国债收益率没有重叠日期"}
    values = [item["erp"] for item in series]
    latest = series[-1]
    result = {
        "available": True, "latest": round(latest["erp"], 2),
        "latest_date": latest["date"], "latest_pe": round(latest["pe"], 2),
        "latest_bond_yield": round(latest["bond_yield"], 2),
        "samples": len(values), "bond_source": bond_source,
        "series": series[-60:],
    }
    if len(values) >= 12:
        average = mean(values)
        deviation = pstdev(values)
        result.update({
            "mean": round(average, 2), "std": round(deviation, 2),
            "zscore": round((latest["erp"] - average) / deviation, 2) if deviation else None,
            "percentile": round(_percent_rank(values, latest["erp"]), 1),
            "band_low": round(average - deviation, 2), "band_high": round(average + deviation, 2),
        })
    return result


def valuation_history(
    valuation_rows: list[dict[str, Any]],
    history_limit: int = 756,
) -> dict[str, Any]:
    """Describe the source-reported PE level and its historical position."""
    points: dict[str, tuple[float, str, str]] = {}
    for row in valuation_rows:
        pe = row.get("pe")
        day = str(row.get("date") or "")
        if isinstance(pe, (int, float)) and pe > 0 and day:
            points[day] = (
                float(pe),
                str(row.get("source") or ""),
                str(row.get("valuation_field") or ""),
            )
    ordered = sorted(points.items())
    if len(ordered) < 12:
        return {
            "available": False,
            "reason": "至少需要 12 个已发布市盈率观察日才能计算估值分位",
            "observations": len(ordered),
        }
    values = [value[0] for _, value in ordered]
    latest_date, (latest_pe, source, valuation_field) = ordered[-1]
    average = mean(values)
    deviation = pstdev(values)
    return {
        "available": True,
        "latest_date": latest_date,
        "latest_pe": round(latest_pe, 2),
        "samples": len(values),
        "start_date": ordered[0][0],
        "mean": round(average, 2),
        "median": round(median(values), 2),
        "std": round(deviation, 2),
        "zscore": round((latest_pe - average) / deviation, 2) if deviation else None,
        "percentile": round(_percent_rank(values, latest_pe), 1),
        "band_low": round(average - deviation, 2),
        "band_high": round(average + deviation, 2),
        "minimum": round(min(values), 2),
        "maximum": round(max(values), 2),
        "source": source,
        "valuation_field": valuation_field,
        "series": [
            {"date": day, "pe": round(value[0], 2)}
            for day, value in ordered[-max(1, min(history_limit, len(ordered))):]
        ],
        "note": "市盈率口径以来源披露为准；分位和均值区间描述历史位置，不构成估值买卖信号。",
    }


def _erp_matrix_cell(
    valuation_rows: list[dict[str, Any]], bond_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    result = equity_risk_premium(valuation_rows, bond_rows)
    if not result.get("available"):
        return {
            "available": False,
            "reason": result.get("reason") or "股债收益差不可计算",
        }
    fields = (
        "latest", "latest_date", "latest_pe", "latest_bond_yield", "samples",
        "bond_source", "mean", "std", "zscore", "percentile", "band_low", "band_high",
    )
    return {
        "available": True,
        **{field: result.get(field) for field in fields},
        "valuation_sources": sorted({str(row.get("source")) for row in valuation_rows if row.get("source")}),
        "bond_sources": sorted({str(row.get("source")) for row in bond_rows if row.get("source")}),
    }


def cross_market_erp(
    valuations: dict[str, list[dict[str, Any]]],
    bonds: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Compare registered broad indices against CN and US 10-year curves."""
    benchmarks = []
    for symbol, name, market in BROAD_BENCHMARKS:
        combinations = {
            bond_market: _erp_matrix_cell(valuations.get(symbol, []), bonds.get(bond_market, []))
            for bond_market in ("CN", "US")
        }
        benchmarks.append({
            "symbol": symbol,
            "name": name,
            "market": market,
            "combinations": combinations,
        })
    return {
        "available": any(
            cell.get("available")
            for benchmark in benchmarks
            for cell in benchmark["combinations"].values()
        ),
        "benchmarks": benchmarks,
        "note": "盈利收益率为 1/PE；债券腿分别为中债和美国财政部 10 年期收益率。每个宽基与两种债券形成可选组合，最新日期可能不同，不能把缺失日期补成当日值。",
    }


def _sentiment_matrix_cell(
    daily_rows: list[dict[str, Any]], bond_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    missing_datasets = []
    if not daily_rows:
        missing_datasets.append("daily")
    if not bond_rows:
        missing_datasets.append("yield_curve")
    result = fear_greed(daily_rows, bond_rows)
    if not result.get("available"):
        return {
            "available": False,
            "reason": result.get("reason") or "恐贪指数不可计算",
            "missing_datasets": missing_datasets,
        }
    return {
        "available": True,
        "score": result.get("score"),
        "label": result.get("label"),
        "as_of": result.get("as_of"),
        "observations": result.get("observations"),
        "daily_sources": sorted({str(row.get("source")) for row in daily_rows if row.get("source")}),
        "bond_sources": sorted({str(row.get("source")) for row in bond_rows if row.get("source")}),
        "missing_datasets": missing_datasets,
    }


def cross_market_risk_matrix(
    valuations: dict[str, list[dict[str, Any]]],
    daily: dict[str, list[dict[str, Any]]],
    bonds: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Pair broad-index fear/greed with ERP for the same bond leg."""
    result = cross_market_erp(valuations, bonds)
    for benchmark in result["benchmarks"]:
        symbol = benchmark["symbol"]
        benchmark["sentiment"] = {
            bond_market: _sentiment_matrix_cell(
                daily.get(symbol, []), bonds.get(bond_market, []),
            )
            for bond_market in ("CN", "US")
        }
    return result


def cross_market_index_overview(
    rows_by_symbol: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Rebase the three broad-market indices on dates published by all of them."""
    markets = []
    available = []
    for symbol, name, market in MARKET_BENCHMARKS:
        rows = rows_by_symbol.get(symbol, [])
        points = _closes(rows)
        if len(points) < 2:
            markets.append({
                "symbol": symbol, "name": name, "market": market,
                "available": False,
                "reason": "日线不足，无法比较；请在数据源同步该指数",
            })
            continue
        last = rows[-1]
        metrics = trend_metrics(rows)
        raw_basis = str(last.get("price_basis") or "")
        comparison_basis = "price_index" if raw_basis in {"raw", "price_index"} else raw_basis or None
        item = {
            "symbol": symbol, "name": name, "market": market, "available": True,
            "source": last.get("source"), "currency": last.get("currency"),
            "price_basis": comparison_basis, "latest_date": points[-1][0],
            "observations": len(points),
            "period_return_pct": (points[-1][1] / points[0][1] - 1.0) * 100.0,
            "volatility_20d": metrics.get("volatility_20d"),
            "drawdown_52w": metrics.get("drawdown_52w"),
        }
        markets.append(item)
        available.append((symbol, name, points, item))

    common_dates: set[str] = set()
    if available:
        common_dates = {day for day, _ in available[0][2]}
        for _, _, points, _ in available[1:]:
            common_dates &= {day for day, _ in points}
    ordered = sorted(common_dates)
    reference_date = max((points[-1][0] for _, _, points, _ in available), default=None)
    for _, _, points, item in available:
        common_count = len({day for day, _ in points} & common_dates)
        latest = points[-1][0]
        lag_days = (
            max(0, (date.fromisoformat(reference_date) - date.fromisoformat(latest)).days)
            if reference_date else None
        )
        item["quality"] = {
            "first_date": points[0][0],
            "latest_date": latest,
            "observations": len(points),
            "common_observations": common_count,
            "common_coverage_pct": round(common_count / len(points) * 100.0, 1),
            "latest_lag_days": lag_days,
            "status": (
                "insufficient" if not reference_date
                else "aligned" if lag_days == 0
                else "latest_lag"
            ),
        }
    if len(available) < 2 or len(ordered) < 2:
        return {
            "available": False,
            "reason": "至少需要两个市场各有足够的共同已发布交易日",
            "markets": markets,
            "series": [],
        }

    series = []
    for _, name, points, item in available:
        values = dict(points)
        base = values[ordered[0]]
        series.append({
            "symbol": name,
            "source": item["source"],
            "currency": item["currency"],
            "price_basis": item["price_basis"],
            "points": [
                {"date": day, "value": values[day] / base * 100.0}
                for day in ordered
            ],
        })
    bases = {item.get("price_basis") for item in series}
    return {
        "available": True,
        "common_start": ordered[0],
        "common_end": ordered[-1],
        "common_observations": len(ordered),
        "reference_date": reference_date,
        "markets": markets,
        "series": series,
        "note": "三地交易日历不同，曲线只在三个市场均有已发布收盘的日期上归一为 100；未用前值补齐休市日。",
        **({"warnings": ["价格口径不一致，不能直接解释为同口径超额收益"]} if len(bases) > 1 else {}),
    }


def _return_correlation(
    left: dict[str, float], right: dict[str, float], minimum_observations: int = 20,
) -> dict[str, Any] | None:
    common = sorted(set(left) & set(right))
    if len(common) < minimum_observations + 1:
        return None
    left_returns = []
    right_returns = []
    for previous, current in pairwise(common):
        if left[previous] <= 0 or right[previous] <= 0:
            continue
        left_returns.append(left[current] / left[previous] - 1.0)
        right_returns.append(right[current] / right[previous] - 1.0)
    if len(left_returns) < minimum_observations:
        return None
    left_mean = mean(left_returns)
    right_mean = mean(right_returns)
    covariance = sum(
        (a - left_mean) * (b - right_mean)
        for a, b in zip(left_returns, right_returns, strict=True)
    ) / len(left_returns)
    left_variance = sum((a - left_mean) ** 2 for a in left_returns) / len(left_returns)
    right_variance = sum((b - right_mean) ** 2 for b in right_returns) / len(right_returns)
    correlation = (
        covariance / math.sqrt(left_variance * right_variance)
        if left_variance and right_variance else None
    )
    if correlation is None:
        return None
    return {
        "correlation": round(correlation, 3),
        "samples": len(left_returns),
    }


def _correlation_matrix(
    items: list[dict[str, Any]], rows_by_symbol: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    closes_by_symbol = {
        item["symbol"]: dict(_closes(rows_by_symbol.get(item["symbol"], [])))
        for item in items
    }
    symbols = [
        {"symbol": item["symbol"], "name": item["name"]}
        for item in items
    ]
    matrix: list[list[dict[str, Any] | None]] = []
    pairs = []
    for left_index, left in enumerate(items):
        row: list[dict[str, Any] | None] = []
        for right_index, right in enumerate(items):
            if left_index == right_index:
                row.append({"correlation": 1.0, "samples": left.get("observations")})
                continue
            pair = _return_correlation(
                closes_by_symbol[left["symbol"]], closes_by_symbol[right["symbol"]],
            )
            row.append(pair)
            if right_index > left_index and pair is not None:
                pairs.append({
                    "left": symbols[left_index],
                    "right": symbols[right_index],
                    **pair,
                })
        matrix.append(row)
    if not pairs:
        return {
            "available": False,
            "reason": "当前批次没有足够的共同收益日形成相关性矩阵",
            "symbols": symbols,
            "matrix": matrix,
            "minimum_observations": 20,
        }
    average = mean(pair["correlation"] for pair in pairs)
    highest = max(pairs, key=lambda pair: pair["correlation"])
    lowest = min(pairs, key=lambda pair: pair["correlation"])
    return {
        "available": True,
        "symbols": symbols,
        "matrix": matrix,
        "average_pairwise": round(average, 3),
        "highest_pair": highest,
        "lowest_pair": lowest,
        "minimum_observations": 20,
        "note": "相关性按两者共同已发布交易日上的日收益计算；不同币种、收益版本、交易日时点或停牌间隔未做转换，只用于观察联动，不解释为因果。",
    }


def index_cross_section(
    rows_by_symbol: dict[str, list[dict[str, Any]]],
    catalog_items: list[dict[str, Any]],
    *,
    market: str,
    category: str,
) -> dict[str, Any]:
    """Summarize one index category without inventing values for missing series."""
    items = []
    missing = []
    for entry in catalog_items:
        symbol = str(entry.get("symbol") or "")
        if not symbol:
            continue
        rows = rows_by_symbol.get(symbol, [])
        points = _closes(rows)
        if len(points) < 2:
            missing.append({
                "symbol": symbol,
                "name": entry.get("name") or symbol,
                "reason": "日线不足，无法计算区间收益和风险",
            })
            continue
        metrics = trend_metrics(rows)
        last = rows[-1]
        items.append({
            "symbol": symbol,
            "name": entry.get("name") or symbol,
            "market": market,
            "source": last.get("source"),
            "latest_date": points[-1][0],
            "period_return_pct": round((points[-1][1] / points[0][1] - 1.0) * 100.0, 2),
            "momentum_20d": metrics.get("momentum_20d"),
            "volatility_20d": metrics.get("volatility_20d"),
            "drawdown_52w": metrics.get("drawdown_52w"),
            "observations": len(points),
        })
    items.sort(key=lambda item: (item["period_return_pct"], item["symbol"]), reverse=True)
    returns = [item["period_return_pct"] for item in items]
    volatilities = [
        item["volatility_20d"] for item in items
        if isinstance(item.get("volatility_20d"), (int, float))
    ]
    drawdowns = [
        item["drawdown_52w"] for item in items
        if isinstance(item.get("drawdown_52w"), (int, float))
    ]

    bucket_labels = (
        "≤ -20%", "-20% ~ -10%", "-10% ~ -5%", "-5% ~ 0%",
        "0% ~ 5%", "5% ~ 10%", "10% ~ 20%", "> 20%",
    )
    bucket_counts = [0] * len(bucket_labels)
    for value in returns:
        if value < -20:
            bucket = 0
        elif value < -10:
            bucket = 1
        elif value < -5:
            bucket = 2
        elif value < 0:
            bucket = 3
        elif value < 5:
            bucket = 4
        elif value < 10:
            bucket = 5
        elif value < 20:
            bucket = 6
        else:
            bucket = 7
        bucket_counts[bucket] += 1
    positive_count = sum(value > 0 for value in returns)
    negative_count = sum(value < 0 for value in returns)
    leader = items[0] if items else None
    laggard = items[-1] if items else None
    return {
        "available": bool(items),
        "market": market,
        "category": category,
        "as_of": max((item["latest_date"] for item in items), default=None),
        "available_count": len(items),
        "requested_count": len(catalog_items),
        "items": items,
        "missing": missing,
        "summary": {
            "positive_count": positive_count,
            "negative_count": negative_count,
            "unchanged_count": len(returns) - positive_count - negative_count,
            "up_share_pct": round(positive_count / len(returns) * 100.0, 1) if returns else None,
            "median_return_pct": round(median(returns), 2) if returns else None,
            "average_volatility_20d": round(mean(volatilities), 2) if volatilities else None,
            "average_drawdown_52w": round(mean(drawdowns), 2) if drawdowns else None,
            "leader": {
                "symbol": leader["symbol"], "name": leader["name"],
                "period_return_pct": leader["period_return_pct"],
            } if leader else None,
            "laggard": {
                "symbol": laggard["symbol"], "name": laggard["name"],
                "period_return_pct": laggard["period_return_pct"],
            } if laggard else None,
        },
        "distribution": [
            {
                "label": label,
                "count": count,
                "pct": round(count / len(returns) * 100.0, 1) if returns else 0.0,
            }
            for label, count in zip(bucket_labels, bucket_counts, strict=True)
        ],
        "correlation": _correlation_matrix(items, rows_by_symbol),
        "note": "同一类别内按区间价格变化排序；不同币种收益未做汇率换算，不构成跨市场买卖建议。",
    }


def _rolling_beta_correlation(
    asset_returns: list[float],
    benchmark_returns: list[float],
    dates: list[str],
    *,
    window: int = 60,
    history_limit: int = 126,
) -> dict[str, Any]:
    if len(asset_returns) < window or len(benchmark_returns) != len(asset_returns):
        return {
            "available": False,
            "reason": f"至少需要 {window} 个共同日收益才能计算滚动相关与 Beta",
            "window_days": window,
            "observations": len(asset_returns),
        }
    points = []
    for end in range(window, len(asset_returns) + 1):
        asset_window = asset_returns[end - window:end]
        benchmark_window = benchmark_returns[end - window:end]
        mean_asset = mean(asset_window)
        mean_benchmark = mean(benchmark_window)
        covariance = sum(
            (asset_value - mean_asset) * (benchmark_value - mean_benchmark)
            for asset_value, benchmark_value in zip(asset_window, benchmark_window, strict=True)
        ) / window
        asset_variance = sum((value - mean_asset) ** 2 for value in asset_window) / window
        benchmark_variance = sum((value - mean_benchmark) ** 2 for value in benchmark_window) / window
        correlation = (
            covariance / math.sqrt(asset_variance * benchmark_variance)
            if asset_variance and benchmark_variance else None
        )
        beta = covariance / benchmark_variance if benchmark_variance else None
        points.append({
            "date": dates[end],
            "correlation": round(correlation, 4) if correlation is not None else None,
            "beta": round(beta, 4) if beta is not None else None,
        })
    correlations = [item["correlation"] for item in points if item["correlation"] is not None]
    betas = [item["beta"] for item in points if item["beta"] is not None]
    latest = points[-1]
    return {
        "available": True,
        "window_days": window,
        "rolling_windows": len(points),
        "latest_date": latest["date"],
        "latest_correlation": latest["correlation"],
        "latest_beta": latest["beta"],
        "correlation_min": round(min(correlations), 4) if correlations else None,
        "correlation_max": round(max(correlations), 4) if correlations else None,
        "beta_min": round(min(betas), 4) if betas else None,
        "beta_max": round(max(betas), 4) if betas else None,
        "points": points[-max(1, min(history_limit, len(points))):],
        "note": "滚动窗口使用共同已发布交易日的日收益，窗口之间相互重叠；用于观察联动变化，不解释为因果或稳定关系。",
    }


def relative_index_analysis(
    asset_rows: list[dict[str, Any]],
    benchmark_rows: list[dict[str, Any]],
    *,
    asset_symbol: str,
    benchmark_symbol: str,
) -> dict[str, Any]:
    """Compare an index with a benchmark only on common published dates."""
    asset = dict(_closes(asset_rows))
    benchmark = dict(_closes(benchmark_rows))
    common = sorted(set(asset) & set(benchmark))
    if len(common) < 22:
        return {
            "available": False,
            "reason": "至少需要22个共同已发布交易日才能计算相对强弱",
            "observations": len(common),
        }

    asset_prices = [asset[day] for day in common]
    benchmark_prices = [benchmark[day] for day in common]
    asset_returns = [
        current / previous - 1.0
        for previous, current in pairwise(asset_prices)
    ]
    benchmark_returns = [
        current / previous - 1.0
        for previous, current in pairwise(benchmark_prices)
    ]
    count = len(asset_returns)
    mean_asset = mean(asset_returns)
    mean_benchmark = mean(benchmark_returns)
    covariance = sum(
        (a - mean_asset) * (b - mean_benchmark)
        for a, b in zip(asset_returns, benchmark_returns, strict=True)
    ) / count
    asset_variance = sum((a - mean_asset) ** 2 for a in asset_returns) / count
    benchmark_variance = sum((b - mean_benchmark) ** 2 for b in benchmark_returns) / count
    beta = covariance / benchmark_variance if benchmark_variance else None
    correlation = (
        covariance / math.sqrt(asset_variance * benchmark_variance)
        if asset_variance and benchmark_variance else None
    )
    tracking_error = pstdev(
        [a - b for a, b in zip(asset_returns, benchmark_returns, strict=True)]
    ) * math.sqrt(252) * 100.0
    asset_vol = _annualized_vol(asset_prices)
    benchmark_vol = _annualized_vol(benchmark_prices)
    asset_return = (asset_prices[-1] / asset_prices[0] - 1.0) * 100.0
    benchmark_return = (benchmark_prices[-1] / benchmark_prices[0] - 1.0) * 100.0
    asset_drawdown = _max_drawdown(asset_prices)
    benchmark_drawdown = _max_drawdown(benchmark_prices)
    series = []
    for symbol, prices in ((asset_symbol, asset_prices), (benchmark_symbol, benchmark_prices)):
        base = prices[0]
        series.append({
            "symbol": symbol,
            "points": [
                {"date": day, "value": price / base * 100.0}
                for day, price in zip(common, prices, strict=True)
            ],
        })
    monthly_relative = _monthly_relative_excess(asset, benchmark, common)
    rolling_linkage = _rolling_beta_correlation(asset_returns, benchmark_returns, common)
    return {
        "available": True,
        "common_start": common[0],
        "common_end": common[-1],
        "observations": len(common),
        "asset_return_pct": round(asset_return, 2),
        "benchmark_return_pct": round(benchmark_return, 2),
        "excess_return_pct": round(asset_return - benchmark_return, 2),
        "beta": round(beta, 2) if beta is not None else None,
        "correlation": round(correlation, 2) if correlation is not None else None,
        "tracking_error_pct": round(tracking_error, 2),
        "asset_volatility_20d": round(asset_vol, 2) if asset_vol is not None else None,
        "benchmark_volatility_20d": round(benchmark_vol, 2) if benchmark_vol is not None else None,
        "relative_volatility": round(asset_vol / benchmark_vol, 2) if asset_vol is not None and benchmark_vol else None,
        "asset_drawdown_52w": round(asset_drawdown, 2) if asset_drawdown is not None else None,
        "benchmark_drawdown_52w": round(benchmark_drawdown, 2) if benchmark_drawdown is not None else None,
        "series": series,
        "monthly_relative": monthly_relative,
        "rolling_linkage": rolling_linkage,
        "note": "只在双方共同已发布日期上计算；不同币种、收益版本或价格调整口径未做汇率和口径转换。",
        **({"warnings": ["双方价格口径不完全一致，区间收益和相对指标只按共同日期返回"]}
           if asset_rows and benchmark_rows and {
               str(row.get("price_basis") or "") for row in asset_rows[-1:]
           } != {
               str(row.get("price_basis") or "") for row in benchmark_rows[-1:]
           } else {}),
    }


def _max_drawdown(closes: list[float]) -> float | None:
    if len(closes) < 2:
        return None
    peak = closes[0]
    worst = 0.0
    for value in closes[1:]:
        peak = max(peak, value)
        worst = min(worst, value / peak - 1.0)
    return worst * 100.0


def drawdown_analysis(rows: list[dict[str, Any]], history_limit: int = 756) -> dict[str, Any]:
    """Describe all-history drawdown depth, recovery and underwater duration."""
    points = _closes(rows)
    if len(points) < 2:
        return {"available": False, "reason": "至少需要两个已发布交易日才能分析回撤"}
    closes = [close for _, close in points]
    peak_price = closes[0]
    peak_index = 0
    underwater_start: int | None = None
    longest: dict[str, Any] | None = None
    max_drawdown = 0.0
    max_peak_index = 0
    max_trough_index = 0
    drawdowns = []

    def finish_underwater(end_index: int) -> None:
        nonlocal longest
        if underwater_start is None:
            return
        duration = end_index - underwater_start
        if longest is None or duration > longest["observations"]:
            longest = {
                "start_index": underwater_start,
                "end_index": end_index,
                "observations": duration,
                "ongoing": end_index == len(points) - 1 and closes[-1] < peak_price,
            }

    for index, (_, close) in enumerate(points):
        if close >= peak_price:
            if underwater_start is not None:
                finish_underwater(index)
            peak_price = close
            peak_index = index
            underwater_start = None
            drawdown = 0.0
        else:
            if underwater_start is None:
                underwater_start = peak_index
            drawdown = (close / peak_price - 1.0) * 100.0
            if drawdown < max_drawdown:
                max_drawdown = drawdown
                max_peak_index = peak_index
                max_trough_index = index
        drawdowns.append({"date": points[index][0], "drawdown_pct": round(drawdown, 2)})
    if underwater_start is not None:
        finish_underwater(len(points) - 1)

    recovery_index = None
    if max_drawdown < 0:
        recovery_index = next(
            (
                index for index in range(max_trough_index + 1, len(points))
                if closes[index] >= closes[max_peak_index]
            ),
            None,
        )

    def calendar_days(start: int, end: int) -> int | None:
        try:
            return (date.fromisoformat(points[end][0]) - date.fromisoformat(points[start][0])).days
        except ValueError:
            return None

    current_drawdown = (
        (closes[-1] / closes[peak_index] - 1.0) * 100.0
        if closes[-1] < closes[peak_index] else 0.0
    )
    longest_payload = None
    if longest is not None:
        start_index = longest["start_index"]
        end_index = longest["end_index"]
        longest_payload = {
            "start_date": points[start_index][0],
            "end_date": points[end_index][0],
            "observations": longest["observations"],
            "calendar_days": calendar_days(start_index, end_index),
            "ongoing": longest["ongoing"],
        }
    return {
        "available": True,
        "as_of": points[-1][0],
        "observations": len(points),
        "current_drawdown_pct": round(current_drawdown, 2),
        "current_peak_date": points[peak_index][0],
        "current_underwater_days": calendar_days(peak_index, len(points) - 1) if current_drawdown < 0 else 0,
        "max_drawdown_pct": round(max_drawdown, 2),
        "max_drawdown_peak_date": points[max_peak_index][0],
        "max_drawdown_trough_date": points[max_trough_index][0],
        "max_drawdown_recovery_date": points[recovery_index][0] if recovery_index is not None else None,
        "max_drawdown_recovery_observations": recovery_index - max_peak_index if recovery_index is not None else None,
        "max_drawdown_recovery_calendar_days": (
            calendar_days(max_peak_index, recovery_index) if recovery_index is not None else None
        ),
        "longest_underwater": longest_payload,
        "series": drawdowns[-max(1, history_limit):],
        "note": "回撤按全历史已发布收盘相对此前峰值的跌幅计算；修复日为收盘重新达到原峰值的首个发布日。水下期按峰值日至修复日计算，未修复时截至最新发布日。",
    }


def _next_month(key: str) -> str:
    year, month = (int(part) for part in key.split("-", 1))
    return f"{year + 1}-01" if month == 12 else f"{year}-{month + 1:02d}"


def _monthly_relative_excess(
    asset: dict[str, float], benchmark: dict[str, float], common: list[str],
) -> dict[str, Any]:
    """Split common-range excess return into completed month-end intervals."""
    month_end: dict[str, tuple[str, float, float]] = {}
    for day in common:
        month_end[day[:7]] = (day, asset[day], benchmark[day])
    keys = sorted(month_end)
    if not keys:
        return {"available": False, "reason": "没有共同发布月份", "rows": []}
    latest = keys[-1]
    rows = []
    for previous_key, key in pairwise(keys):
        if key == latest or _next_month(previous_key) != key:
            continue
        previous = month_end[previous_key]
        current = month_end[key]
        if previous[1] <= 0 or previous[2] <= 0:
            continue
        asset_return = (current[1] / previous[1] - 1.0) * 100.0
        benchmark_return = (current[2] / previous[2] - 1.0) * 100.0
        rows.append({
            "year": int(key[:4]),
            "month": int(key[5:7]),
            "asset_return_pct": round(asset_return, 2),
            "benchmark_return_pct": round(benchmark_return, 2),
            "excess_return_pct": round(asset_return - benchmark_return, 2),
        })
    if len(rows) < 3:
        return {
            "available": False,
            "reason": f"至少需要3个完整共同月份才能分解月度超额；当前只有 {len(rows)} 个",
            "samples": len(rows),
            "rows": rows,
        }
    excess = [row["excess_return_pct"] for row in rows]
    best = max(rows, key=lambda row: row["excess_return_pct"])
    worst = min(rows, key=lambda row: row["excess_return_pct"])
    return {
        "available": True,
        "samples": len(rows),
        "positive_month_pct": round(sum(value > 0 for value in excess) / len(excess) * 100.0, 1),
        "mean_excess_pct": round(mean(excess), 2),
        "best_month": best,
        "worst_month": worst,
        "rows": rows,
        "note": "按月末共同已发布日期计算；剔除最后一个未封账月。月度超额为当前指数月收益减基准月收益，用于分解，不替代区间超额收益。",
    }


def _month_point(key: str, values: dict[str, float]) -> dict[str, Any]:
    return {
        "year": int(key[:4]),
        "month": int(key[5:7]),
        "return_pct": round(values[key], 2),
    }


def _monthly_seasonality(
    computed: dict[str, float], latest_month: str,
) -> dict[str, Any]:
    """Summarize completed calendar months without including the open month."""
    completed = {key: value for key, value in computed.items() if key != latest_month}
    if len(completed) < 24:
        return {
            "available": False,
            "reason": f"至少需要24个完整月份才能形成季节性样本；当前只有 {len(completed)} 个",
            "samples": len(completed),
            "excluded_current_month": latest_month if latest_month in computed else None,
        }

    by_month: dict[int, list[str]] = {month: [] for month in range(1, 13)}
    for key in sorted(completed):
        by_month[int(key[5:7])].append(key)
    months = []
    for month, keys in by_month.items():
        values = [completed[key] for key in keys]
        if not values:
            months.append({
                "month": month, "samples": 0, "median_return_pct": None,
                "mean_return_pct": None, "positive_pct": None,
                "best_month": None, "worst_month": None,
            })
            continue
        best_key = max(keys, key=lambda key: completed[key])
        worst_key = min(keys, key=lambda key: completed[key])
        months.append({
            "month": month,
            "samples": len(values),
            "median_return_pct": round(median(values), 2),
            "mean_return_pct": round(mean(values), 2),
            "positive_pct": round(sum(value > 0 for value in values) / len(values) * 100.0, 1),
            "best_month": _month_point(best_key, completed),
            "worst_month": _month_point(worst_key, completed),
        })

    first, last = min(completed), max(completed)
    return {
        "available": True,
        "history_start": first,
        "history_end": last,
        "years": len({key[:4] for key in completed}),
        "samples": len(completed),
        "excluded_current_month": latest_month if latest_month in computed else None,
        "months": months,
        "note": "季节性统计使用全部可用完整月份，剔除最后一个未封账月份；各月样本数可能不同，不补缺月，不把单一年份当稳定规律。",
    }


def monthly_returns(rows: list[dict[str, Any]], years: int = 3) -> dict[str, Any]:
    """Month-end published returns with gaps preserved and no forward filling."""
    points = _closes(rows)
    if len(points) < 2:
        return {"available": False, "reason": "至少需要两个已发布交易日才能计算月度收益"}
    month_end: dict[str, tuple[str, float]] = {}
    for day, close in points:
        month_end[day[:7]] = (day, close)
    computed: dict[str, float] = {}
    for previous_key, key in pairwise(sorted(month_end)):
        if _next_month(previous_key) != key:
            continue
        previous_close = month_end[previous_key][1]
        current_close = month_end[key][1]
        if previous_close > 0 and current_close > 0:
            computed[key] = (current_close / previous_close - 1.0) * 100.0
    if not computed:
        return {"available": False, "reason": "缺少连续月份收盘，暂不能计算月度收益"}

    selected_years = sorted({int(key[:4]) for key in computed}, reverse=True)[:max(1, years)]
    selected_keys = [key for key in sorted(computed) if int(key[:4]) in selected_years]
    if not selected_keys:
        return {"available": False, "reason": "所选年份没有可计算月份"}

    year_end: dict[int, tuple[str, float]] = {}
    for key, value in month_end.items():
        year_end[int(key[:4])] = value

    year_rows = []
    for year in selected_years:
        values = []
        for month in range(1, 13):
            value = computed.get(f"{year}-{month:02d}")
            values.append(round(value, 2) if value is not None else None)
        observed = [value for value in values if value is not None]
        previous_year_end = year_end.get(year - 1)
        current_year_keys = [key for key in month_end if int(key[:4]) == year]
        current_year_end = month_end[max(current_year_keys)] if current_year_keys else None
        annual = None
        if previous_year_end and current_year_end and previous_year_end[1] > 0:
            annual = round((current_year_end[1] / previous_year_end[1] - 1.0) * 100.0, 2)
        year_rows.append({
            "year": year,
            "months": values,
            "annual_return_pct": annual,
            "positive_months": sum(1 for value in observed if value > 0),
            "negative_months": sum(1 for value in observed if value < 0),
            "flat_months": sum(1 for value in observed if value == 0),
            "observed_months": len(observed),
            "through_date": current_year_end[0] if current_year_end else None,
        })

    compounded = 1.0
    for key in selected_keys:
        compounded *= 1.0 + computed[key] / 100.0
    positive = sum(1 for key in selected_keys if computed[key] > 0)
    best_key = max(selected_keys, key=lambda key: computed[key])
    worst_key = min(selected_keys, key=lambda key: computed[key])

    return {
        "available": True,
        "as_of": points[-1][0],
        "latest_month": points[-1][0][:7],
        "samples": len(selected_keys),
        "total_return_pct": round((compounded - 1.0) * 100.0, 2),
        "positive_month_pct": round(positive / len(selected_keys) * 100.0, 1),
        "best_month": _month_point(best_key, computed),
        "worst_month": _month_point(worst_key, computed),
        "years": year_rows,
        "seasonality": _monthly_seasonality(computed, points[-1][0][:7]),
        "note": f"按每个自然月最后一个已发布收盘计算；缺失或不连续月份保留为空，不用前值补齐。最新月份按截至 {points[-1][0]} 的已发布收盘计算。",
    }


def holding_period_analysis(
    rows: list[dict[str, Any]],
    horizons: tuple[tuple[int, str], ...] = HOLDING_PERIOD_HORIZONS,
    min_samples: int = 20,
) -> dict[str, Any]:
    """Describe realized returns for overlapping historical holding windows."""
    points = _closes(rows)
    closes = [close for _, close in points]
    if len(closes) < 2:
        return {"available": False, "reason": "至少需要两个已发布交易日才能分析持有期收益"}

    results = []
    for horizon, label in horizons:
        values: list[float] = []
        first_start = points[0][0]
        first_end = points[horizon][0] if len(points) > horizon else None
        last_end = points[-1][0]
        for index in range(horizon, len(closes)):
            values.append((closes[index] / closes[index - horizon] - 1.0) * 100.0)
        if len(values) < min_samples:
            results.append({
                "horizon_days": horizon,
                "horizon_label": label,
                "available": False,
                "samples": len(values),
                "reason": f"当前仅 {len(values)} 个滚动窗口，少于 {min_samples} 个",
                "first_window_start": first_start,
                "first_window_end": first_end,
                "last_window_end": last_end,
            })
            continue
        counts = [0] * len(HOLDING_PERIOD_BANDS)
        for value in values:
            for position, (lower, upper, _, _) in enumerate(HOLDING_PERIOD_BANDS):
                if value >= lower and value < upper:
                    counts[position] += 1
                    break
        distribution = [
            {
                "label": band_label,
                "tone": tone,
                "count": counts[position],
                "pct": round(counts[position] / len(values) * 100.0, 1),
            }
            for position, (_, _, band_label, tone) in enumerate(HOLDING_PERIOD_BANDS)
        ]
        results.append({
            "horizon_days": horizon,
            "horizon_label": label,
            "available": True,
            "samples": len(values),
            "positive_pct": round(sum(value > 0 for value in values) / len(values) * 100.0, 1),
            "median_return_pct": round(median(values), 2),
            "mean_return_pct": round(mean(values), 2),
            "p10_return_pct": round(_percentile(values, 10.0), 2),
            "p90_return_pct": round(_percentile(values, 90.0), 2),
            "worst_return_pct": round(min(values), 2),
            "best_return_pct": round(max(values), 2),
            "first_window_start": first_start,
            "first_window_end": first_end,
            "last_window_end": last_end,
            "distribution": distribution,
        })

    available = any(item["available"] for item in results)
    if not available:
        return {
            "available": False,
            "reason": "历史日线不足，尚未形成足够的滚动持有期窗口",
            "as_of": points[-1][0],
            "observations": len(points),
            "min_samples": min_samples,
            "horizons": results,
        }
    return {
        "available": True,
        "as_of": points[-1][0],
        "observations": len(points),
        "min_samples": min_samples,
        "horizons": results,
        "note": "按每个历史起点买入并持有固定交易日数计算；滚动窗口相互重叠，分布描述历史体验，不代表未来收益概率。",
    }


def trend_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    points = _closes(rows)
    closes = [close for _, close in points]
    if len(closes) < 2:
        return {"available": False, "reason": "缺少指数日线"}
    def momentum(period: int) -> float | None:
        return (closes[-1] / closes[-period - 1] - 1.0) * 100.0 if len(closes) > period else None
    result = {
        "available": True, "as_of": points[-1][0], "observations": len(closes),
        "close": round(closes[-1], 2),
        "momentum_20d": momentum(20), "momentum_60d": momentum(60),
        "volatility_20d": _annualized_vol(closes),
        "rsi_14": _rsi(closes),
        "drawdown_52w": (closes[-1] / max(closes[-252:]) - 1.0) * 100.0 if len(closes) >= 20 else None,
        "ma20_deviation": (closes[-1] / mean(closes[-20:]) - 1.0) * 100.0 if len(closes) >= 20 else None,
        "ma60_deviation": (closes[-1] / mean(closes[-60:]) - 1.0) * 100.0 if len(closes) >= 60 else None,
    }
    history = []
    start = max(20, len(closes) - 126)
    for index in range(start, len(closes)):
        current = index + 1
        high_52 = max(closes[max(0, index - 251):current])
        history.append({
            "date": points[index][0],
            "momentum_20d": round((closes[index] / closes[index - 20] - 1.0) * 100.0, 2),
            "momentum_60d": round((closes[index] / closes[index - 60] - 1.0) * 100.0, 2) if index >= 60 else None,
            "volatility_20d": round(value, 2) if (value := _annualized_vol(closes[:current])) is not None else None,
            "drawdown_52w": round((closes[index] / high_52 - 1.0) * 100.0, 2),
            "rsi_14": round(value, 2) if (value := _rsi(closes[:current])) is not None else None,
            "ma20_deviation": round((closes[index] / mean(closes[index - 19:current]) - 1.0) * 100.0, 2),
        })
    result["history"] = history
    for key in ("momentum_20d", "momentum_60d", "volatility_20d", "rsi_14", "drawdown_52w", "ma20_deviation", "ma60_deviation"):
        if result[key] is not None:
            result[key] = round(result[key], 2)
    return result


def analyze(
    daily: list[dict[str, Any]], valuation: list[dict[str, Any]], bond: list[dict[str, Any]],
    symbol: str, bond_market: str = "CN",
) -> dict[str, Any]:
    sources = {
        "daily": sorted({str(row.get("source")) for row in daily if row.get("source")}),
        "valuation": sorted({str(row.get("source")) for row in valuation if row.get("source")}),
        "bond": sorted({str(row.get("source")) for row in bond if row.get("source")}),
    }
    result = {
        "symbol": symbol, "bond_market": bond_market,
        "fear_greed": fear_greed(daily, bond),
        "erp": equity_risk_premium(valuation, bond),
        "valuation_history": valuation_history(valuation),
        "metrics": trend_metrics(daily), "drawdown": drawdown_analysis(daily),
        "holding_periods": holding_period_analysis(daily),
        "monthly_returns": monthly_returns(daily), "sources": sources,
    }
    if not daily:
        result["metrics"] = {"available": False, "reason": "没有该指数的日线；请先在数据源同步指数日线"}
    return result
