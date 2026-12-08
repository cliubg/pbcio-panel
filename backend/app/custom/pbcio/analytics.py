"""Financial calculations shared by research pages and assistant tools."""
from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Sequence
from datetime import date, timedelta


def _finite(value: float, label: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{label}必须是有限数值")
    return number


def derive_quarter_cashflows(rows: list[dict]) -> list[dict]:
    """Derive cash flows only from comparable, already-filed fiscal YTD values."""
    fields = ("net_operating_cash_flow", "net_investing_cash_flow", "net_financing_cash_flow", "capital_expenditure")
    flows = [row for row in rows if row.get("table") == "cash_flow" and row.get("period_start") and row.get("period_end") and row.get("filing_date") and row.get("currency") and not row.get("is_derived")]
    output = list(rows)
    existing = {(row.get("period_end"), row.get("period_start"), row.get("currency"), row.get("accession")) for row in flows}
    for current in flows:
        end = date.fromisoformat(current["period_end"])
        start = date.fromisoformat(current["period_start"])
        if not 110 < (end - start).days <= 400:
            continue
        candidates = [prior for prior in flows if
                      prior.get("symbol") == current.get("symbol")
                      and prior.get("source") == current.get("source")
                      and prior.get("accounting_standard") == current.get("accounting_standard")
                      and prior["period_start"] == current["period_start"]
                      and prior["currency"] == current["currency"]
                      and prior["filing_date"] <= current["filing_date"]
                      and 70 <= (end - date.fromisoformat(prior["period_end"])).days <= 110]
        if not candidates:
            continue
        previous = max(candidates, key=lambda row: (row["period_end"], row["filing_date"]))
        quarter_start = (date.fromisoformat(previous["period_end"]) + timedelta(days=1)).isoformat()
        identity = (current["period_end"], quarter_start, current["currency"], current.get("accession"))
        if identity in existing:
            continue
        values = {field: current[field] - previous[field] for field in fields
                  if isinstance(current.get(field), (int, float)) and math.isfinite(current[field])
                  and isinstance(previous.get(field), (int, float)) and math.isfinite(previous[field])}
        if "net_operating_cash_flow" not in values:
            continue
        derived = {key: value for key, value in current.items() if key not in fields}
        derived.update(values, period_start=quarter_start, is_derived=True, period_kind="derived_quarter",
                       record_id="derived-quarter|" + str(current.get("record_id") or current.get("accession")) + "|" + quarter_start,
                       derivation="本期累计现金流减同一财年上期累计现金流；未推算余额或每股收益",
                       derivation_inputs={"current_period_start": current["period_start"], "previous_period_end": previous["period_end"], "previous_accession": previous.get("accession"), "previous_filing_date": previous["filing_date"], "previous_source_url": previous.get("source_url")},
                       field_provenance={field: {"calculation": "current_ytd_minus_previous_ytd", "current_ytd": current[field], "previous_ytd": previous[field], "unit": current["currency"]} for field in values})
        if current.get("source_precision") or previous.get("source_precision"):
            derived["source_precision"] = "两期累计原值相减，精度受两期披露及舍入影响"
        output.append(derived)
        existing.add(identity)
    return output


def credit_spread(credit_yield: float, benchmark_yield: float) -> float:
    """Both yields are decimal fractions; the result is in basis points."""
    credit = _finite(credit_yield, "信用收益率")
    benchmark = _finite(benchmark_yield, "基准收益率")
    return round((credit - benchmark) * 10_000, 4)


_DIRECT_CURVE_DEFINITIONS = {
    "chinabond": ("ChinaBond", "CNY", "ytm"),
    "chinamoney": ("CFETS", "CNY", "ytm"),
    "treasury": ("US Treasury", "USD", "par_yield"),
}


def curve_yield_point(row: dict) -> tuple[tuple[str, str, str, str], float] | None:
    source, value = row.get("source"), row.get("value")
    if (not isinstance(source, str) or not source or row.get("unit") != "ratio"
            or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
        return None
    compiler, currency, yield_type = _DIRECT_CURVE_DEFINITIONS.get(source, (None, None, None))
    # Direct publishers have a fixed convention in older archives.
    basis = (source, row.get("curve_provider") or compiler,
             row.get("currency") or currency, row.get("yield_type") or yield_type)
    if not all(isinstance(field, str) and field.strip() for field in basis):
        return None
    return basis, value


def spread_curve_points(rows: list[dict]) -> dict[str, tuple[tuple[str, str, str, str], float]]:
    """Return unambiguous daily yields that identify their convention and compiler."""
    points = {}
    conflicted = set()
    for row in rows:
        day, point = row.get("date"), curve_yield_point(row)
        if day and point is not None and points.setdefault(day, point) != point:
            conflicted.add(day)
    return {day: point for day, point in points.items() if day not in conflicted}

def futures_basis(future_close: float, spot_close: float, remaining_days: int) -> dict:
    future = _finite(future_close, "期货收盘")
    spot = _finite(spot_close, "现货收盘")
    if spot <= 0 or future <= 0 or remaining_days < 0:
        raise ValueError("价格须为正数，剩余天数须为非负数")
    ratio = (future - spot) / spot
    annualized = ratio * 365 / remaining_days if remaining_days >= 5 else None
    return {
        "basis": round(future - spot, 8),
        "basis_ratio": round(ratio, 8),
        "annualized_ratio": round(annualized, 8) if annualized is not None else None,
        "remaining_days": remaining_days,
    }


def interpolate_yield(points: Sequence[dict], remaining_years: float) -> dict:
    """Linear interpolation within a curve's published maturity range."""
    years = _finite(remaining_years, "剩余年限")
    terms = sorted(
        (_finite(p["term_years"], "期限"), _finite(p["value"], "收益率"))
        for p in points
    )
    if not terms or len({term for term, _ in terms}) != len(terms):
        raise ValueError("曲线缺少数据或包含重复期限")
    maturities = [term for term, _ in terms]
    index = bisect_left(maturities, years)
    if index < len(terms) and maturities[index] == years:
        return {"value": terms[index][1], "lower_term": years, "upper_term": years}
    if index == 0 or index == len(terms):
        raise ValueError("剩余期限超出该基准曲线范围")
    lower, upper = terms[index - 1], terms[index]
    value = lower[1] + (upper[1] - lower[1]) * (years - lower[0]) / (upper[0] - lower[0])
    return {"value": round(value, 10), "lower_term": lower[0], "upper_term": upper[0]}


def price_summary(rows: Sequence[dict], field: str = "close") -> dict:
    observations = sorted(
        ((str(row.get("date", "")), float(row[field])) for row in rows if row.get(field) is not None),
    )
    values = [(day, value) for day, value in observations if math.isfinite(value) and value > 0]
    if not values:
        return {"count": 0}
    peak = values[0][1]
    drawdown = 0.0
    for _, value in values:
        peak = max(peak, value)
        drawdown = min(drawdown, value / peak - 1)
    return {
        "count": len(values),
        "start_date": values[0][0],
        "end_date": values[-1][0],
        "first": values[0][1],
        "last": values[-1][1],
        "change_ratio": round(values[-1][1] / values[0][1] - 1, 8) if len(values) > 1 else None,
        "max_drawdown_ratio": round(drawdown, 8) if len(values) > 1 else None,
    }


def observation_summary(rows: Sequence[dict], field: str = "value", *, relative: bool = True) -> dict:
    """Describe an observed window without filling dates or mixing units/tenors."""
    by_date = {}
    valid_rows = []
    for row in rows:
        value = row.get(field)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and row.get("date"):
            by_date[str(row["date"])] = row
            valid_rows.append(row)
    selected = [by_date[day] for day in sorted(by_date)]
    if not selected:
        return {"count": 0}
    first, last = selected[0], selected[-1]
    comparable = all(len({row[key] for row in valid_rows if row.get(key) not in (None, "")}) <= 1
                     for key in ("symbol", "currency", "unit", "price_basis", "term_years"))
    values = [float(row[field]) for row in selected]
    multiple = len(values) > 1
    output = {"count": len(values), "start_date": first["date"], "end_date": last["date"],
              "first": values[0], "last": values[-1], "comparable": comparable,
              "unit": last.get("unit"), "currency": last.get("currency"), "price_basis": last.get("price_basis"),
              "change": None, "previous_change": None, "change_ratio": None, "max_drawdown_ratio": None,
              "minimum": None, "maximum": None}
    if not comparable:
        return {**output, "reason": "所选记录的标的、单位、币种、价基或期限不同，未合并计算区间变化"}
    output.update(minimum=min(values), maximum=max(values),
                  change=round(values[-1] - values[0], 12) if multiple else None,
                  previous_change=round(values[-1] - values[-2], 12) if multiple else None)
    if relative and multiple and all(value > 0 for value in values):
        peak, drawdown = values[0], 0.0
        for value in values:
            peak = max(peak, value)
            drawdown = min(drawdown, value / peak - 1)
        output.update(change_ratio=round(values[-1] / values[0] - 1, 8), max_drawdown_ratio=round(drawdown, 8))
    return output


def holdings_summary(rows: Sequence[dict]) -> dict:
    """Sum only disclosed rows in one report and one denominator at a time."""
    if len({row.get("symbol") for row in rows if row.get("symbol")}) > 1:
        return {"periods": [], "by_period": {}, "reason": "不同基金的持仓权重不能合计"}
    periods: dict[str, dict] = {}
    for row in rows:
        period = str(row.get("period_end") or "")
        identity = str(row.get("holding_code") or row.get("holding_name") or row.get("record_id") or "")
        if period and identity:
            periods.setdefault(period, {})[identity] = row
    output = {}
    for period, entries in periods.items():
        item = {"count": len(entries)}
        for field, key in (("weight_nav_ratio", "nav_weight_sum"), ("weight_stock_assets_ratio", "stock_assets_weight_sum")):
            values = [row[field] for row in entries.values() if isinstance(row.get(field), (int, float)) and math.isfinite(row[field])]
            item[key] = round(sum(values), 10) if values else None
            item[key + "_count"] = len(values)
        output[period] = item
    return {"periods": sorted(output, reverse=True), "by_period": output,
            "basis": "仅合计该报告期已披露列表，同一分母分别合计，不代表完整组合仓位"}


def financial_snapshot(rows: Sequence[dict]) -> list[dict]:
    """Derive figures only from matching statements in the chosen report/currency."""
    tables = {}
    for row in sorted(rows, key=lambda item: str(item.get("filing_date", ""))):
        tables[str(row.get("table", ""))] = row
    income = tables.get("income", {})
    balance = tables.get("balance_sheet", {})
    cash = tables.get("cash_flow", {})
    output = []

    def ratio(label: str, numerator: dict, key: str, denominator: dict, divisor: str, definition: str):
        a, b = numerator.get(key), denominator.get(divisor)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and math.isfinite(a) and math.isfinite(b) and b:
            output.append({"label": label, "value": round(a / b * 100, 6), "unit": "%", "definition": definition, "period_start": numerator.get("period_start"), "period_end": numerator.get("period_end")})

    ratio("净利率", income, "net_profit", income, "revenue", "同期间净利润 / 营业收入")
    ratio("毛利率", income, "gross_profit", income, "revenue", "同期间毛利润 / 营业收入")
    ratio("资产负债率", balance, "total_liabilities", balance, "total_assets", "期末负债 / 期末资产")
    if cash.get("period_start") and cash.get("period_start") == income.get("period_start"):
        ratio("经营现金流 / 收入", cash, "net_operating_cash_flow", income, "revenue", "相同起止期间经营现金流 / 收入")
    for table, key, label in (
        (income, "revenue", "营业收入"), (income, "net_profit", "净利润"),
        (income, "eps", "基本每股收益"), (income, "diluted_eps", "稀释每股收益"),
        (balance, "total_assets", "总资产"), (balance, "total_equity", "股东权益"),
        (cash, "net_operating_cash_flow", "经营现金流"),
    ):
        value = table.get(key)
        if isinstance(value, (int, float)) and math.isfinite(value):
            output.append({"label": label, "value": value, "unit": str(table.get("currency", "")) + ("/原报表每股" if key in {"eps", "diluted_eps"} else ""), "definition": "原报告披露", "period_start": table.get("period_start"), "period_end": table.get("period_end")})
    capex, operating = cash.get("capital_expenditure"), cash.get("net_operating_cash_flow")
    if isinstance(capex, (int, float)):
        output.append({"label": "资本支出", "value": capex, "unit": cash.get("currency"), "definition": "原报告现金流字段", "period_start": cash.get("period_start"), "period_end": cash.get("period_end")})
        if isinstance(operating, (int, float)):
            output.append({"label": "自由现金流", "value": operating - abs(capex), "unit": cash.get("currency"), "definition": "同期间经营现金流减资本支出现金流出绝对值", "period_start": cash.get("period_start"), "period_end": cash.get("period_end")})
    return output


def financial_comparison(all_rows: Sequence[dict], current: Sequence[dict]) -> dict:
    """Match durations, currencies and disclosures before deriving growth or ROE."""
    comparisons = []
    metrics = []
    current_tables = {row["table"]: row for row in current if row.get("table") != "shares"}
    for table, row in current_tables.items():
        ending = date.fromisoformat(row["period_end"])
        beginning = date.fromisoformat(row["period_start"]) if row.get("period_start") else None
        candidates = []
        for prior in all_rows:
            if prior.get("table") != table or prior.get("currency") != row.get("currency") or prior.get("accounting_standard") != row.get("accounting_standard"):
                continue
            if not prior.get("period_end") or str(prior.get("filing_date", "")) > str(row.get("filing_date", "")):
                continue
            old_end = date.fromisoformat(prior["period_end"])
            if not 350 <= (ending - old_end).days <= 380:
                continue
            if beginning:
                if not prior.get("period_start"):
                    continue
                old_start = date.fromisoformat(prior["period_start"])
                if abs((ending - beginning).days - (old_end - old_start).days) > 10:
                    continue
            elif table != "balance_sheet":
                continue
            candidates.append(prior)
        if not candidates:
            continue
        prior = max(candidates, key=lambda item: (item.get("accession") == row.get("accession"), str(item.get("filing_date", "")), str(item["period_end"])))
        comparisons.append(prior)
        if table == "income":
            for field, label in (("revenue", "营业收入同比"), ("net_profit", "净利润同比")):
                a, b = row.get(field), prior.get(field)
                if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b > 0:
                    metrics.append({"label": label, "value": (a / b - 1) * 100, "unit": "%", "definition": "同币种、同期间长度、当时已披露的上年同期比较", "period_start": row.get("period_start"), "period_end": row["period_end"]})
    income, balance = current_tables.get("income", {}), current_tables.get("balance_sheet", {})
    if income.get("period_start") and isinstance(income.get("net_profit"), (int, float)) and isinstance(balance.get("total_equity"), (int, float)):
        beginning = date.fromisoformat(income["period_start"])
        opening = [row for row in all_rows if row.get("table") == "balance_sheet" and row.get("currency") == income.get("currency")
                   and row.get("accounting_standard") == income.get("accounting_standard") and row.get("period_end")
                   and 0 <= (beginning - date.fromisoformat(row["period_end"])).days <= 10
                   and str(row.get("filing_date", "")) <= str(income.get("filing_date", "")) and isinstance(row.get("total_equity"), (int, float))]
        if opening:
            equity = max(opening, key=lambda row: str(row.get("filing_date", "")))["total_equity"]
            average = (equity + balance["total_equity"]) / 2
            if average > 0:
                metrics.append({"label": "ROE（报告期间，未年化）", "value": income["net_profit"] / average * 100, "unit": "%", "definition": "报告期间净利润 / 期初期末平均股东权益", "period_start": income["period_start"], "period_end": income["period_end"]})
    return {"comparison_rows": comparisons, "metrics": metrics}
