from datetime import date, timedelta

from app.custom.pbcio.index_analysis import equity_risk_premium, fear_greed, trend_metrics

START = date(2025, 1, 1)


def daily_rows(count: int, *, rising: bool = True):
    rows = []
    price = 100.0
    for index in range(count):
        price *= 1.001 if rising else 0.999
        rows.append({"date": (START + timedelta(days=index)).isoformat(), "close": price})
    return rows


def bond_rows(count: int = 300, level: float = 2.0):
    return [{"date": (START + timedelta(days=index)).isoformat(), "term_years": 10.0, "yield": level}
            for index in range(count)]


def valuation_rows(count: int = 60, pe: float = 15.0):
    return [{"date": (START + timedelta(days=index * 5)).isoformat(), "pe": pe} for index in range(count)]


def test_fear_greed_returns_components_and_score():
    result = fear_greed(daily_rows(300), bond_rows())
    assert result["available"] is True
    assert 0 <= result["score"] <= 100
    assert {component["key"] for component in result["components"]} >= {"momentum", "volatility", "strength", "rsi", "safe_haven"}
    assert result["components"][-1]["key"] == "safe_haven"


def test_erp_is_earnings_yield_minus_bond_yield():
    result = equity_risk_premium(valuation_rows(pe=20.0), bond_rows(level=2.5))
    assert result["available"] is True
    assert result["latest"] == 2.5
    assert result["latest_pe"] == 20.0


def test_trend_metrics_report_momentum_and_drawdown():
    result = trend_metrics(daily_rows(120))
    assert result["available"] is True
    assert result["momentum_20d"] > 0
    assert result["rsi_14"] == 100.0
    assert result["drawdown_52w"] <= 0
