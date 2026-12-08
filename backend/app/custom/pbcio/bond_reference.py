"""Same-date reference spreads using source-confirmed bond valuations."""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from datetime import date

from .analytics import credit_spread, curve_yield_point, interpolate_yield

GAP_REASONS = {
    "valuation_basis": "缺少来源明确披露的估值日、编制方、币种或到期收益率。",
    "instrument_terms": "只计算含权状态已核实的无含权固定利率债，且需源报剩余年限。",
    "valuation_conflict": "同日个券估值或剩余期限存在冲突。",
    "benchmark_missing": "所选基准曲线在估值日无数据。",
    "benchmark_basis": "估值与基准的编制方、币种或到期收益率口径不一致。",
    "benchmark_conflict": "同日基准曲线的同一期限存在不同收益率。",
    "benchmark_range": "已发布的基准期限不能覆盖个券剩余年限。",
    "scope_change": "区间跨越不同的编制方、币种或数据渠道，请分开查询。",
}


def _finite(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _dated(rows: list[dict]) -> dict[str, list[dict]]:
    days = defaultdict(list)
    for row in rows:
        if row.get("date"):
            days[row["date"]].append(row)
    return days


def _valuation_basis(row: dict) -> bool:
    return (row.get("valuation_kind") == "valuation"
            and row.get("date_role") == "bond_valuation_date"
            and row.get("unit") == "ratio" and row.get("yield_type") == "ytm"
            and _finite(row.get("value"))
            and all(isinstance(row.get(key), str) and row[key].strip()
                    for key in ("valuation_provider", "currency", "source")))


def _instrument_terms(row: dict) -> bool:
    years = row.get("remaining_years")
    return (row.get("coupon_type") == "fixed" and row.get("has_embedded_option") is False
            and _finite(years) and years > 0)


def _profile_terms(profiles: list[dict]) -> dict[str, tuple[list[str], dict[str, set[tuple[str, bool]]]]]:
    by_source = defaultdict(lambda: defaultdict(set))
    for row in profiles:
        source, stamp = row.get("source"), row.get("terms_effective_date")
        coupon, embedded = row.get("coupon_type"), row.get("has_embedded_option")
        if not source or not isinstance(stamp, str) or not isinstance(coupon, str) or not isinstance(embedded, bool):
            continue
        try:
            stamp = date.fromisoformat(stamp).isoformat()
        except ValueError:
            continue
        by_source[source][stamp].add((coupon, embedded))
    return {source: (sorted(versions), versions) for source, versions in by_source.items()}


def _complete_instrument_terms(row: dict, history: tuple[list[str], dict] | None) -> dict:
    if history is None or (row.get("coupon_type") and row.get("has_embedded_option") is not None):
        return row
    dates, versions = history
    index = bisect_right(dates, row["date"]) - 1
    if index < 0 or len(versions[dates[index]]) != 1:
        return row
    coupon, embedded = next(iter(versions[dates[index]]))
    if row.get("coupon_type") not in (None, "", coupon) or row.get("has_embedded_option") not in (None, embedded):
        return row
    return {**row, "coupon_type": coupon, "has_embedded_option": embedded, "terms_profile_date": dates[index]}


def _match_day(valuations: list[dict], benchmark: list[dict], profiles: dict) -> tuple[dict | None, str]:
    rows = [row for row in valuations if _valuation_basis(row)]
    if not rows:
        return None, "valuation_basis"
    rows = [_complete_instrument_terms(row, profiles.get(row["source"])) for row in rows]
    if not all(_instrument_terms(row) for row in rows):
        return None, "instrument_terms"
    identities = {
        (row["source"], row["valuation_provider"], row["currency"], row["remaining_years"], row["value"])
        for row in rows
    }
    if len(identities) != 1:
        return None, "valuation_conflict"
    source, compiler, currency, years, value = identities.pop()
    if not benchmark:
        return None, "benchmark_missing"

    terms: dict[float, float] = {}
    sources = set()
    for row in benchmark:
        point, term = curve_yield_point(row), row.get("term_years")
        if point is None or not _finite(term) or term <= 0:
            continue
        basis, rate = point
        if basis[1:] != (compiler, currency, "ytm"):
            return None, "benchmark_basis"
        if terms.setdefault(term, rate) != rate:
            return None, "benchmark_conflict"
        sources.add(basis[0])
    if not terms or len(sources) != 1:
        return None, "benchmark_basis"
    try:
        reference = interpolate_yield(
            [{"term_years": term, "value": rate} for term, rate in terms.items()], years,
        )
    except ValueError:
        return None, "benchmark_range"
    profile_date = max((row.get("terms_profile_date", "") for row in rows), default="")
    return {
        "value": credit_spread(value, reference["value"]), "unit": "bp",
        "bond_yield": value, "benchmark_yield": reference["value"], "remaining_years": years,
        "curve_provider": compiler, "currency": currency, "source": source,
        "benchmark_source": sources.pop(), "yield_type": "ytm",
        "lower_term": reference["lower_term"], "upper_term": reference["upper_term"],
        "lower_yield": terms[reference["lower_term"]], "upper_yield": terms[reference["upper_term"]],
        **({"terms_profile_date": profile_date} if profile_date else {}),
    }, ""


def bond_reference_rows(valuations: list[dict], benchmark: list[dict],
                        profiles: list[dict]) -> tuple[list[dict], list[dict]]:
    curves = _dated(benchmark)
    instrument_terms = _profile_terms(profiles)
    rows, gaps = [], []
    for day, values in sorted(_dated(valuations).items()):
        result, reason = _match_day(values, curves.get(day, []), instrument_terms)
        if result is None:
            gaps.append({"date": day, "code": reason, "reason": GAP_REASONS[reason]})
        else:
            rows.append({"date": day, **result})
    conventions = {(row["source"], row["benchmark_source"], row["curve_provider"], row["currency"]) for row in rows}
    if len(conventions) > 1:
        gaps.extend({"date": row["date"], "code": "scope_change", "reason": GAP_REASONS["scope_change"]} for row in rows)
        return [], sorted(gaps, key=lambda gap: gap["date"])
    return rows, gaps
