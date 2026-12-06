from app.custom.pbcio.analytics import (
    credit_spread,
    derive_quarter_cashflows,
    financial_comparison,
    financial_snapshot,
    futures_basis,
)


def test_credit_spread_uses_decimal_yields_and_basis_points():
    # ChinaBond 2026-12-04, three-year AAA notes minus government curve.
    assert credit_spread(0.016221, 0.011851) == 43.70


def test_futures_discount_and_near_expiry_annualization():
    result = futures_basis(3980, 4000, 30)
    assert result["basis"] == -20
    assert result["basis_ratio"] == -0.005
    assert result["annualized_ratio"] == -0.06083333
    assert futures_basis(3980, 4000, 4)["annualized_ratio"] is None


def test_financial_growth_matches_duration_currency_and_announcement_cutoff():
    base = {"currency": "USD", "accounting_standard": "US GAAP", "table": "income", "form": "10-Q"}
    current = {**base, "period_start": "2025-07-01", "period_end": "2025-09-30", "filing_date": "2025-11-01", "revenue": 120, "net_profit": 30}
    correct = {**base, "period_start": "2024-07-01", "period_end": "2024-09-30", "filing_date": "2024-11-01", "revenue": 100, "net_profit": 20}
    cumulative = {**correct, "period_start": "2024-01-01", "revenue": 300}
    future_revision = {**correct, "filing_date": "2026-01-01", "revenue": 110}
    result = financial_comparison([correct, cumulative, future_revision, {**correct, "currency": "TWD", "revenue": 1000}], [current])
    assert result["comparison_rows"] == [correct]
    assert round(result["metrics"][0]["value"], 8) == 20
    assert result["metrics"][1]["value"] == 50


def test_financial_cash_and_eps_units_do_not_mix_quarter_with_cumulative_cashflow():
    current = [
        {"table": "income", "revenue": 100, "eps": 2, "currency": "USD", "period_start": "2025-07-01", "period_end": "2025-09-30"},
        {"table": "cash_flow", "net_operating_cash_flow": 60, "capital_expenditure": 10, "currency": "USD", "period_start": "2025-01-01", "period_end": "2025-09-30"},
    ]
    rows = financial_snapshot(current)
    assert not any(row["label"] == "经营现金流 / 收入" for row in rows)
    assert next(row for row in rows if row["label"] == "自由现金流")["value"] == 50
    assert next(row for row in rows if row["label"] == "基本每股收益")["unit"] == "USD/原报表每股"


def test_quarter_cashflow_uses_only_same_fiscal_start_currency_and_prior_publication():
    prior = {"symbol": "A.US", "table": "cash_flow", "period_start": "2025-01-01", "period_end": "2025-06-30", "filing_date": "2025-08-01", "accession": "q2", "currency": "USD", "net_operating_cash_flow": 20, "capital_expenditure": 3}
    current = {**prior, "period_end": "2025-09-30", "filing_date": "2025-11-01", "accession": "q3", "net_operating_cash_flow": 35, "capital_expenditure": 5}
    late_revision = {**prior, "filing_date": "2026-01-01", "net_operating_cash_flow": 100}
    rows = derive_quarter_cashflows([prior, late_revision, current, {**prior, "currency": "TWD", "net_operating_cash_flow": 200}])
    derived = [row for row in rows if row.get("is_derived") and row["accession"] == "q3"]
    assert len(derived) == 1
    assert derived[0]["period_start"] == "2025-07-01"
    assert derived[0]["net_operating_cash_flow"] == 15
    assert derived[0]["capital_expenditure"] == 2
    assert "eps" not in derived[0]
    assert not any(row.get("is_derived") for row in derive_quarter_cashflows([current, {**prior, "period_start": "2025-04-01"}]))
