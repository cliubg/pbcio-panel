from types import SimpleNamespace

import pytest

from app.custom.pbcio import assistant_tools
from app.custom.pbcio.analytics import observation_summary
from app.custom.pbcio.service import ResearchService


def test_summary_uses_unique_valid_observation_days_and_preserves_a_real_drawdown():
    rows = [
        {"date": "2026-01-03", "value": 90},
        {"date": "2026-01-01", "value": 100},
        {"date": "2026-01-02", "value": 105},
        {"date": "2026-01-02", "value": 110},
        {"date": "2026-01-04", "value": None},
    ]
    result = observation_summary(rows)
    assert result["count"] == 3
    assert result["first"] == 100 and result["last"] == 90
    assert result["change"] == -10 and result["previous_change"] == -20
    assert result["minimum"] == 90 and result["maximum"] == 110
    assert result["max_drawdown_ratio"] == pytest.approx(-2 / 11)
    assert result["end_date"] == "2026-01-03"


def test_summary_does_not_mix_units_or_make_percentage_returns_from_nonpositive_levels():
    mixed = observation_summary([{"date": "2026-01-01", "value": 1, "unit": "USD"}, {"date": "2026-01-02", "value": 2, "unit": "CNY"}])
    assert mixed["comparable"] is False
    assert mixed["change_ratio"] is None and mixed["change"] is None
    negative = observation_summary([{"date": "2026-01-01", "value": -1}, {"date": "2026-01-02", "value": 0}])
    assert negative["last"] == 0 and negative["change"] == 1
    assert negative["change_ratio"] is None and negative["max_drawdown_ratio"] is None


def test_rate_summary_is_specific_to_the_selected_tenor_and_shared_with_spread(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("yield_curve", "chinabond", [
        {"symbol": "CGB.CN", "date": "2026-01-01", "term_years": 3, "value": 0.01, "unit": "ratio"},
        {"symbol": "CGB.CN", "date": "2026-01-02", "term_years": 3, "value": 0.012, "unit": "ratio"},
        {"symbol": "CGB.CN", "date": "2026-01-02", "term_years": 30, "value": 0.03, "unit": "ratio"},
        {"symbol": "MTN_AAA.CN", "date": "2026-01-01", "term_years": 3, "value": 0.02, "unit": "ratio"},
        {"symbol": "MTN_AAA.CN", "date": "2026-01-02", "term_years": 3, "value": 0.025, "unit": "ratio"},
    ])
    summary = service.observations("yield_curve", "CGB.CN", filters={"term_years": 3})["summary"]
    assert summary["count"] == 2 and summary["last"] == 0.012
    assert summary["change"] * 10000 == pytest.approx(20)
    assert summary["change_ratio"] is None
    limited = service.observations("yield_curve", "CGB.CN", limit=1, filters={"term_years": 3})
    assert len(limited["rows"]) == 1 and limited["summary"]["count"] == 2
    spread = service.spread("MTN_AAA.CN", "CGB.CN", 3, "", "")["summary"]
    assert spread["last"] == 130 and spread["change"] == 30


def test_fund_comparison_exposes_both_windows_and_keeps_the_official_benchmark_distinct(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("fund_nav", "tushare", [
        {"symbol": "SAMPLE.OF", "date": "2026-01-01", "unit_nav": 1, "adj_nav": 1},
        {"symbol": "SAMPLE.OF", "date": "2026-01-02", "unit_nav": 1.2, "adj_nav": 1.2},
    ])
    service.store.publish("daily", "sample", [
        {"symbol": "INDEX", "date": "2026-01-01", "close": 100, "price_basis": "price_index"},
        {"symbol": "INDEX", "date": "2026-01-02", "close": 105, "price_basis": "price_index"},
    ])
    result = service.fund_performance("SAMPLE.OF", "INDEX", "", "")
    assert result["fund_summary"]["change_ratio"] == pytest.approx(.2)
    assert result["benchmark_summary"]["change_ratio"] == pytest.approx(.05)
    assert result["benchmark_price_basis"] == "price_index"
    assert "价格指数" in result["comparison_note"]


def test_holdings_summary_never_adds_different_periods_or_weight_denominators(tmp_path):
    service = ResearchService(tmp_path)
    rows = [
        {"symbol": "SAMPLE.OF", "date": "2026-03-31", "period_end": "2026-03-31", "holding_code": "OLD", "weight_nav_ratio": .9},
        {"symbol": "SAMPLE.OF", "date": "2026-06-30", "period_end": "2026-06-30", "holding_code": "A", "weight_nav_ratio": .2},
        {"symbol": "SAMPLE.OF", "date": "2026-06-30", "period_end": "2026-06-30", "holding_code": "B", "weight_nav_ratio": .15},
        {"symbol": "SAMPLE.OF", "date": "2026-06-30", "period_end": "2026-06-30", "holding_code": "C", "weight_stock_assets_ratio": .1},
    ]
    for row in rows:
        row["record_id"] = row["period_end"] + "|" + row["holding_code"]
    service.store.publish("fund_holdings", "eastmoney", rows)
    result = service.observations("fund_holdings", "SAMPLE.OF")["summary"]["by_period"]
    assert result["2026-06-30"]["count"] == 3
    assert result["2026-06-30"]["nav_weight_sum"] == pytest.approx(.35)
    assert result["2026-06-30"]["stock_assets_weight_sum"] == pytest.approx(.1)
    assert result["2026-03-31"]["nav_weight_sum"] == .9


def test_one_series_update_plan_does_not_borrow_the_latest_date_of_another_series(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("series", "fred", [
        {"symbol": "DEXCHUS", "date": "2026-11-23", "value": 7},
        {"symbol": "OIL", "date": "2026-12-04", "value": 60},
    ])
    service.set_schedules([{"id": "fx-one", "enabled": False, "interval_minutes": 1440, "request": {"source": "fred", "dataset": "series", "params": {"symbol": "DEXCHUS"}}}])
    status = service.sources()["plan_coverage"]["fx-one"]
    assert status["last_date"] == "2026-11-23"
    assert status["scope"] == "symbol"


def test_assistant_can_compare_the_same_four_active_futures_contracts_as_the_page(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    codes = ["IM2612.CFX", "IM2701.CFX", "IM2703.CFX", "IM2706.CFX"]
    expiries = ["2026-12-18", "2027-01-15", "2027-03-19", "2027-06-18"]
    service.store.publish("futures_contracts", "tushare", [{"symbol": code, "list_date": "2026-01-01", "last_trade_date": expiry} for code, expiry in zip(codes, expiries, strict=True)])
    service.store.publish("daily", "tushare", [{"symbol": "000852.SH", "date": "2026-12-04", "close": 1000}])
    service.store.publish("futures_daily", "tushare", [{"symbol": code, "date": "2026-12-04", "close": 980 - index * 5} for index, code in enumerate(codes)])
    monkeypatch.setattr(assistant_tools, "_service", lambda _ctx: service)
    result = assistant_tools.research_analysis({"kind": "futures_matrix", "product": "IM", "as_of": "2026-12-06"}, SimpleNamespace())
    assert [row["symbol"] for row in result["rows"]] == codes
    assert result["rows"][0]["basis"] == -20
    assert all(row["status"] == "同日收盘已核算" for row in result["rows"])
