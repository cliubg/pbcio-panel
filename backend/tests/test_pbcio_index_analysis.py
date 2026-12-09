from datetime import date, timedelta

import pytest

from app.custom.pbcio.index_analysis import (
    analyze,
    cross_market_erp,
    cross_market_index_overview,
    cross_market_risk_matrix,
    drawdown_analysis,
    equity_risk_premium,
    fear_greed,
    holding_period_analysis,
    index_cross_section,
    monthly_returns,
    observation_input_status,
    relative_index_analysis,
    trend_metrics,
    valuation_history,
)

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
    assert len(result["history"]) == 126
    assert result["history"][-1]["score"] == result["score"]
    assert all(0 <= point["score"] <= 100 for point in result["history"])
    assert sum(item["count"] for item in result["regime_distribution"]) == len(result["history"])
    assert result["history_change_20d"] is not None


def test_erp_is_earnings_yield_minus_bond_yield():
    result = equity_risk_premium(valuation_rows(pe=20.0), bond_rows(level=2.5))
    assert result["available"] is True
    assert result["latest"] == 2.5
    assert result["latest_pe"] == 20.0


def test_valuation_history_reports_pe_percentile_and_band():
    rows = valuation_rows(count=24, pe=10.0)
    rows[-1]["pe"] = 25.0

    result = valuation_history(rows)

    assert result["available"] is True
    assert result["latest_pe"] == 25.0
    assert result["samples"] == 24
    assert result["start_date"] == rows[0]["date"]
    assert result["latest_date"] == rows[-1]["date"]
    assert result["percentile"] == 100.0
    assert result["minimum"] == 10.0
    assert result["maximum"] == 25.0
    assert result["median"] < result["mean"] < result["maximum"]
    assert result["band_low"] < result["mean"] < result["band_high"]
    assert result["series"][-1] == {"date": rows[-1]["date"], "pe": 25.0}


def test_valuation_history_keeps_insufficient_samples_explicit():
    result = valuation_history(valuation_rows(count=5, pe=15.0))

    assert result["available"] is False
    assert result["observations"] == 5
    assert "至少需要 12 个" in result["reason"]


def test_trend_metrics_report_momentum_and_drawdown():
    result = trend_metrics(daily_rows(120))
    assert result["available"] is True
    assert result["momentum_20d"] > 0
    assert result["rsi_14"] == 100.0
    assert result["drawdown_52w"] <= 0
    assert len(result["history"]) == 100
    assert result["history"][-1]["date"] == result["as_of"]
    assert result["history"][-1]["momentum_20d"] == result["momentum_20d"]


def test_drawdown_analysis_reports_peak_trough_and_recovery():
    rows = [
        {"date": "2025-01-01", "close": 100.0},
        {"date": "2025-01-02", "close": 120.0},
        {"date": "2025-01-03", "close": 90.0},
        {"date": "2025-01-06", "close": 100.0},
        {"date": "2025-01-07", "close": 130.0},
        {"date": "2025-01-08", "close": 117.0},
        {"date": "2025-01-09", "close": 104.0},
        {"date": "2025-01-10", "close": 130.0},
    ]

    result = drawdown_analysis(rows)

    assert result["available"] is True
    assert result["current_drawdown_pct"] == 0.0
    assert result["max_drawdown_pct"] == -25.0
    assert result["max_drawdown_peak_date"] == "2025-01-02"
    assert result["max_drawdown_trough_date"] == "2025-01-03"
    assert result["max_drawdown_recovery_date"] == "2025-01-07"
    assert result["max_drawdown_recovery_observations"] == 3
    assert result["max_drawdown_recovery_calendar_days"] == 5
    assert result["longest_underwater"]["start_date"] == "2025-01-02"
    assert result["longest_underwater"]["end_date"] == "2025-01-07"
    assert result["longest_underwater"]["ongoing"] is False


def test_drawdown_analysis_keeps_an_ongoing_underwater_period():
    rows = [
        {"date": "2025-01-01", "close": 100.0},
        {"date": "2025-01-02", "close": 120.0},
        {"date": "2025-01-03", "close": 90.0},
        {"date": "2025-01-06", "close": 95.0},
        {"date": "2025-01-07", "close": 92.0},
    ]

    result = drawdown_analysis(rows)

    assert result["current_drawdown_pct"] == pytest.approx(-23.33)
    assert result["current_peak_date"] == "2025-01-02"
    assert result["current_underwater_days"] == 5
    assert result["max_drawdown_recovery_date"] is None
    assert result["longest_underwater"]["ongoing"] is True
    assert result["longest_underwater"]["end_date"] == "2025-01-07"


def test_drawdown_analysis_handles_a_series_without_a_drawdown():
    result = drawdown_analysis(daily_rows(20))

    assert result["current_drawdown_pct"] == 0.0
    assert result["max_drawdown_pct"] == 0.0
    assert result["max_drawdown_recovery_date"] is None
    assert result["longest_underwater"] is None
    assert all(point["drawdown_pct"] == 0.0 for point in result["series"])


def test_monthly_returns_preserve_missing_months_and_year_to_date():
    rows = [
        {"date": "2024-12-31", "close": 100.0},
        {"date": "2025-01-31", "close": 110.0},
        {"date": "2025-02-28", "close": 99.0},
        {"date": "2025-04-30", "close": 108.9},
        {"date": "2025-05-30", "close": 120.0},
        {"date": "2025-12-31", "close": 132.0},
        {"date": "2026-01-30", "close": 138.6},
    ]

    result = monthly_returns(rows)

    assert result["available"] is True
    assert result["as_of"] == "2026-01-30"
    assert result["latest_month"] == "2026-01"
    assert result["samples"] == 4
    assert result["best_month"] == {"year": 2025, "month": 5, "return_pct": 10.19}
    assert result["worst_month"] == {"year": 2025, "month": 2, "return_pct": -10.0}
    years = {row["year"]: row for row in result["years"]}
    assert years[2025]["months"][2] is None
    assert years[2025]["months"][3] is None
    assert years[2025]["months"][4] == 10.19
    assert years[2025]["annual_return_pct"] == 32.0
    assert years[2026]["annual_return_pct"] == 5.0


def test_monthly_returns_limit_the_heatmap_to_three_years():
    rows = []
    price = 100.0
    for year in range(2021, 2025):
        for month in range(1, 13):
            price *= 1.001
            rows.append({"date": f"{year}-{month:02d}-28", "close": price})

    result = monthly_returns(rows)

    assert [row["year"] for row in result["years"]] == [2024, 2023, 2022]
    assert sum(row["observed_months"] for row in result["years"]) == 36


def test_monthly_returns_summarize_completed_month_seasonality():
    rows = []
    price = 100.0
    for year in range(2022, 2026):
        for month in range(1, 13):
            if year == 2025 and month > 1:
                break
            price *= 1.0 + (month - 6.5) * 0.001 + (year - 2024) * 0.003
            rows.append({"date": f"{year}-{month:02d}-28", "close": price})

    result = monthly_returns(rows)
    seasonality = result["seasonality"]

    assert seasonality["available"] is True
    assert seasonality["samples"] == 35
    assert seasonality["excluded_current_month"] == "2025-01"
    assert seasonality["history_start"] == "2022-02"
    assert seasonality["history_end"] == "2024-12"
    assert seasonality["years"] == 3
    january = seasonality["months"][0]
    december = seasonality["months"][11]
    assert january["samples"] == 2
    assert december["samples"] == 3
    assert january["positive_pct"] == 0.0
    assert december["positive_pct"] == 66.7
    assert january["best_month"]["year"] == 2024
    assert december["worst_month"]["year"] == 2022


def test_holding_period_analysis_summarizes_rolling_windows_and_distribution():
    rows = [
        {"date": f"2025-01-{index + 1:02d}", "close": close}
        for index, close in enumerate([100.0, 110.0, 99.0, 120.0, 90.0, 130.0, 80.0, 150.0])
    ]

    result = holding_period_analysis(
        rows,
        horizons=((2, "2 个交易日"), (3, "3 个交易日")),
        min_samples=6,
    )

    assert result["available"] is True
    assert result["as_of"] == "2025-01-08"
    assert result["horizons"][0]["available"] is True
    first = result["horizons"][0]
    assert first["samples"] == 6
    assert first["positive_pct"] == 50.0
    assert first["median_return_pct"] == pytest.approx(3.67)
    assert first["p10_return_pct"] == pytest.approx(-10.1)
    assert first["p90_return_pct"] == pytest.approx(12.24)
    assert first["worst_return_pct"] == pytest.approx(-11.11)
    assert first["best_return_pct"] == pytest.approx(15.38)
    assert sum(item["count"] for item in first["distribution"]) == first["samples"]
    assert [item["count"] for item in first["distribution"]] == [0, 1, 1, 1, 0, 2, 1, 0, 0]
    assert result["horizons"][1]["available"] is False
    assert "少于 6 个" in result["horizons"][1]["reason"]


def test_holding_period_analysis_keeps_short_horizons_when_long_horizons_are_insufficient():
    result = holding_period_analysis(
        daily_rows(45),
        horizons=((20, "20 个交易日"), (40, "40 个交易日")),
        min_samples=20,
    )

    assert result["available"] is True
    assert result["horizons"][0]["samples"] == 25
    assert result["horizons"][0]["available"] is True
    assert result["horizons"][1]["samples"] == 5
    assert result["horizons"][1]["available"] is False


def test_analyze_exposes_monthly_returns_with_the_same_snapshot():
    result = analyze(daily_rows(500), valuation_rows(count=24, pe=15.0), bond_rows(), "SAMPLE.CN")

    assert result["monthly_returns"]["available"] is True
    assert result["monthly_returns"]["as_of"] == result["metrics"]["as_of"]
    assert result["drawdown"]["available"] is True
    assert result["drawdown"]["as_of"] == result["metrics"]["as_of"]
    assert result["holding_periods"]["available"] is True
    assert result["holding_periods"]["as_of"] == result["metrics"]["as_of"]
    assert result["valuation_history"]["available"] is True
    assert result["valuation_history"]["latest_date"] == valuation_rows(count=24)[-1]["date"]
    assert result["sources"]["daily"] == []


def test_observation_input_status_reports_the_rows_actually_read():
    result = observation_input_status("daily", {
        "source": "tsp",
        "rows": [
            {"date": "2025-01-02", "source": "tsp"},
            {"date": "2025-01-03", "source": "tsp"},
        ],
    })

    assert result == {
        "dataset": "daily",
        "available": True,
        "source": "tsp",
        "sources": ["tsp"],
        "available_sources": [],
        "source_registered": True,
        "row_count": 2,
        "first_date": "2025-01-02",
        "latest_date": "2025-01-03",
        "reason": None,
    }


def test_observation_input_status_distinguishes_registered_source_from_empty_rows():
    result = observation_input_status("index_valuation", {
        "source": "csi",
        "rows": [],
        "reason": "来源已登记但没有估值记录",
    })

    assert result["available"] is False
    assert result["source_registered"] is True
    assert result["row_count"] == 0
    assert result["latest_date"] is None
    assert result["reason"] == "来源已登记但没有估值记录"


def test_cross_market_erp_compares_registered_broad_indices_with_two_bond_markets():
    result = cross_market_erp(
        {"000300.SH": valuation_rows(pe=20.0), "SPX.US": valuation_rows(pe=25.0)},
        {"CN": bond_rows(level=2.0), "US": bond_rows(level=4.0)},
    )

    assert result["available"] is True
    by_symbol = {benchmark["symbol"]: benchmark for benchmark in result["benchmarks"]}
    assert by_symbol["000300.SH"]["combinations"]["CN"]["latest"] == 3.0
    assert by_symbol["000300.SH"]["combinations"]["US"]["latest"] == 1.0
    assert by_symbol["SPX.US"]["combinations"]["CN"]["latest"] == 2.0
    assert by_symbol["SPX.US"]["combinations"]["US"]["latest"] == 0.0
    assert by_symbol["SPX.US"]["combinations"]["US"]["latest_date"] == valuation_rows()[-1]["date"]
    assert set(by_symbol) == {
        "000300.SH", "000016.SH", "000510.SH", "000905.SH", "000852.SH", "000688.SH", "SPX.US",
    }


def test_cross_market_erp_preserves_the_missing_valuation_reason():
    result = cross_market_erp(
        {"000300.SH": valuation_rows(pe=20.0), "SPX.US": []},
        {"CN": bond_rows(level=2.0), "US": bond_rows(level=4.0)},
    )

    by_symbol = {benchmark["symbol"]: benchmark for benchmark in result["benchmarks"]}
    assert by_symbol["SPX.US"]["combinations"]["CN"]["available"] is False
    assert "市盈率" in by_symbol["SPX.US"]["combinations"]["CN"]["reason"]


def test_cross_market_risk_matrix_pairs_fear_greed_with_the_same_bond_leg():
    daily = {
        "000300.SH": [{**row, "source": "test"} for row in daily_rows(300)],
        "SPX.US": [{**row, "source": "test"} for row in daily_rows(300)],
    }
    bonds = {
        "CN": [{**row, "source": "test"} for row in bond_rows(level=2.0)],
        "US": [{**row, "source": "test"} for row in bond_rows(level=4.0)],
    }
    result = cross_market_risk_matrix(
        {"000300.SH": valuation_rows(pe=20.0), "SPX.US": valuation_rows(pe=25.0)},
        daily,
        bonds,
    )

    by_symbol = {benchmark["symbol"]: benchmark for benchmark in result["benchmarks"]}
    sentiment = by_symbol["000300.SH"]["sentiment"]
    assert sentiment["CN"]["available"] is True
    assert sentiment["US"]["available"] is True
    assert 0 <= sentiment["CN"]["score"] <= 100
    assert sentiment["CN"]["as_of"] == daily_rows(300)[-1]["date"]
    assert sentiment["CN"]["daily_sources"] == ["test"]
    assert sentiment["CN"]["bond_sources"] == ["test"]
    assert sentiment["CN"]["missing_datasets"] == []
    assert by_symbol["SPX.US"]["sentiment"]["CN"]["available"] is True


def test_cross_market_risk_matrix_preserves_sentiment_gap():
    result = cross_market_risk_matrix(
        {"000300.SH": valuation_rows(pe=20.0), "SPX.US": valuation_rows(pe=25.0)},
        {"000300.SH": daily_rows(300), "SPX.US": []},
        {"CN": bond_rows(level=2.0), "US": bond_rows(level=4.0)},
    )

    by_symbol = {benchmark["symbol"]: benchmark for benchmark in result["benchmarks"]}
    assert by_symbol["SPX.US"]["sentiment"]["CN"]["available"] is False
    assert by_symbol["SPX.US"]["sentiment"]["CN"]["missing_datasets"] == ["daily"]
    assert "130" in by_symbol["SPX.US"]["sentiment"]["CN"]["reason"]


def test_cross_market_risk_matrix_uses_only_empty_datasets_for_source_routing():
    daily = {
        "000300.SH": daily_rows(300),
        "000905.SH": daily_rows(100),
        "SPX.US": [],
    }
    result = cross_market_risk_matrix(
        {
            "000300.SH": valuation_rows(pe=20.0),
            "000905.SH": valuation_rows(pe=18.0),
            "SPX.US": valuation_rows(pe=25.0),
        },
        daily,
        {"CN": bond_rows(level=2.0), "US": []},
    )

    by_symbol = {benchmark["symbol"]: benchmark for benchmark in result["benchmarks"]}
    assert by_symbol["SPX.US"]["sentiment"]["CN"]["missing_datasets"] == ["daily"]
    assert by_symbol["SPX.US"]["sentiment"]["US"]["missing_datasets"] == ["daily", "yield_curve"]
    assert by_symbol["000300.SH"]["sentiment"]["US"]["missing_datasets"] == ["yield_curve"]
    assert by_symbol["000905.SH"]["sentiment"]["CN"]["available"] is False
    assert by_symbol["000905.SH"]["sentiment"]["CN"]["missing_datasets"] == []
    assert "130" in by_symbol["000905.SH"]["sentiment"]["CN"]["reason"]


def test_cross_market_index_overview_rebases_all_markets_on_common_published_dates():
    result = cross_market_index_overview({
        "000300.SH": [
            {"date": "2026-01-01", "close": 100, "source": "csi", "price_basis": "raw"},
            {"date": "2026-01-02", "close": 110, "source": "csi", "price_basis": "raw"},
            {"date": "2026-01-03", "close": 115, "source": "csi", "price_basis": "raw"},
            {"date": "2026-01-04", "close": 121, "source": "csi", "price_basis": "raw"},
        ],
        "HSI.HK": [
            {"date": "2026-01-01", "close": 200, "source": "yahoo", "price_basis": "price_index"},
            {"date": "2026-01-02", "close": 210, "source": "yahoo", "price_basis": "price_index"},
            {"date": "2026-01-04", "close": 220, "source": "yahoo", "price_basis": "price_index"},
        ],
        "SPX.US": [
            {"date": "2026-01-01", "close": 300, "source": "yahoo", "price_basis": "price_index"},
            {"date": "2026-01-02", "close": 300, "source": "yahoo", "price_basis": "price_index"},
            {"date": "2026-01-03", "close": 315, "source": "yahoo", "price_basis": "price_index"},
            {"date": "2026-01-04", "close": 330, "source": "yahoo", "price_basis": "price_index"},
        ],
    })

    assert result["available"] is True
    assert (result["common_start"], result["common_end"], result["common_observations"]) == (
        "2026-01-01", "2026-01-04", 3,
    )
    by_name = {series["symbol"]: series for series in result["series"]}
    assert [point["value"] for point in by_name["沪深300"]["points"]] == pytest.approx([100, 110, 121])
    assert [point["value"] for point in by_name["恒生指数"]["points"]] == pytest.approx([100, 105, 110])
    assert [point["value"] for point in by_name["标普500"]["points"]] == pytest.approx([100, 100, 110])
    assert {series["price_basis"] for series in result["series"]} == {"price_index"}
    by_market = {market["name"]: market for market in result["markets"]}
    assert by_market["沪深300"]["quality"]["common_observations"] == 3
    assert by_market["沪深300"]["quality"]["common_coverage_pct"] == 75.0
    assert by_market["恒生指数"]["quality"]["common_coverage_pct"] == 100.0
    assert all(market["quality"]["status"] == "aligned" for market in result["markets"])
    assert "warnings" not in result


def test_cross_market_index_overview_marks_a_lagged_market_with_its_common_sample():
    result = cross_market_index_overview({
        "000300.SH": [
            {"date": "2026-01-01", "close": 100},
            {"date": "2026-01-02", "close": 101},
        ],
        "HSI.HK": [
            {"date": "2026-01-01", "close": 200},
            {"date": "2026-01-02", "close": 202},
        ],
        "SPX.US": [
            {"date": "2026-01-01", "close": 300},
            {"date": "2026-01-02", "close": 303},
            {"date": "2026-01-03", "close": 306},
        ],
    })

    by_name = {market["name"]: market for market in result["markets"]}
    assert result["common_end"] == "2026-01-02"
    assert by_name["沪深300"]["quality"]["latest_lag_days"] == 1
    assert by_name["沪深300"]["quality"]["status"] == "latest_lag"
    assert by_name["恒生指数"]["quality"]["latest_lag_days"] == 1
    assert by_name["恒生指数"]["quality"]["common_observations"] == 2
    assert by_name["标普500"]["quality"]["latest_lag_days"] == 0
    assert by_name["标普500"]["quality"]["status"] == "aligned"


def test_cross_market_index_overview_names_a_missing_market_instead_of_filling_it():
    result = cross_market_index_overview({
        "000300.SH": daily_rows(30),
        "HSI.HK": [],
        "SPX.US": daily_rows(30),
    })

    by_name = {market["name"]: market for market in result["markets"]}
    assert by_name["恒生指数"]["available"] is False
    assert "日线" in by_name["恒生指数"]["reason"]


def test_relative_index_analysis_uses_only_common_published_dates():
    asset = []
    benchmark = []
    asset_price = 100.0
    benchmark_price = 200.0
    for index in range(140):
        day = (START + timedelta(days=index)).isoformat()
        change = 0.01 if index % 2 else -0.004
        asset_price *= 1.0 + change
        benchmark_price *= 1.0 + change * 0.7
        asset.append({"date": day, "close": asset_price})
        benchmark.append({"date": day, "close": benchmark_price})

    result = relative_index_analysis(
        asset[:-3], benchmark, asset_symbol="ASSET.SH", benchmark_symbol="BENCH.SH",
    )

    assert result["available"] is True
    assert result["common_start"] == asset[0]["date"]
    assert result["common_end"] == asset[-4]["date"]
    assert result["observations"] == 137
    assert result["excess_return_pct"] != 0
    assert result["series"][0]["points"][0]["value"] == 100.0
    assert result["series"][1]["points"][0]["value"] == 100.0
    assert result["tracking_error_pct"] >= 0
    monthly = result["monthly_relative"]
    assert monthly["available"] is True
    assert monthly["samples"] == 3
    assert len(monthly["rows"]) == 3
    assert all(
        row["excess_return_pct"] == pytest.approx(
            row["asset_return_pct"] - row["benchmark_return_pct"], abs=0.01,
        )
        for row in monthly["rows"]
    )
    assert 0 <= monthly["positive_month_pct"] <= 100
    rolling = result["rolling_linkage"]
    assert rolling["available"] is True
    assert rolling["window_days"] == 60
    assert rolling["rolling_windows"] == 77
    assert rolling["latest_correlation"] == pytest.approx(1.0)
    assert rolling["latest_beta"] == pytest.approx(1 / 0.7, rel=1e-3)
    assert len(rolling["points"]) == 77
    assert rolling["points"][-1]["date"] == result["common_end"]


def test_relative_index_analysis_marks_rolling_linkage_unavailable_with_short_history():
    asset = daily_rows(50)
    benchmark = [
        {"date": row["date"], "close": 100.0 + index}
        for index, row in enumerate(asset)
    ]

    result = relative_index_analysis(
        asset, benchmark, asset_symbol="ASSET.SH", benchmark_symbol="BENCH.SH",
    )

    assert result["available"] is True
    assert result["rolling_linkage"]["available"] is False
    assert result["rolling_linkage"]["observations"] == 49
    assert "至少需要 60 个共同日收益" in result["rolling_linkage"]["reason"]


def test_index_cross_section_sorts_returns_and_keeps_missing_items_explicit():
    result = index_cross_section(
        {"A.SH": daily_rows(30), "B.SH": daily_rows(30, rising=False)},
        [{"symbol": "A.SH", "name": "A指数"}, {"symbol": "B.SH", "name": "B指数"}, {"symbol": "C.SH", "name": "C指数"}],
        market="CN", category="行业",
    )

    assert result["available"] is True
    assert [item["symbol"] for item in result["items"]] == ["A.SH", "B.SH"]
    assert result["items"][0]["period_return_pct"] > 0
    assert result["items"][1]["period_return_pct"] < 0
    assert result["missing"] == [{"symbol": "C.SH", "name": "C指数", "reason": "日线不足，无法计算区间收益和风险"}]
    assert result["summary"]["positive_count"] == 1
    assert result["summary"]["negative_count"] == 1
    assert result["summary"]["median_return_pct"] == pytest.approx(
        (result["items"][0]["period_return_pct"] + result["items"][1]["period_return_pct"]) / 2,
    )
    assert sum(item["count"] for item in result["distribution"]) == 2
    assert result["summary"]["leader"]["symbol"] == "A.SH"
    assert result["summary"]["laggard"]["symbol"] == "B.SH"


def test_index_cross_section_builds_pairwise_correlation_matrix():
    asset = []
    benchmark = []
    asset_price = 100.0
    benchmark_price = 100.0
    for index in range(40):
        if index:
            change = (0.012, -0.006, 0.004, -0.003)[index % 4]
            asset_price *= 1.0 + change
            benchmark_price *= 1.0 - change * 0.7
        day = (START + timedelta(days=index)).isoformat()
        asset.append({"date": day, "close": asset_price})
        benchmark.append({"date": day, "close": benchmark_price})

    result = index_cross_section(
        {"A.SH": asset, "B.SH": benchmark},
        [{"symbol": "A.SH", "name": "A指数"}, {"symbol": "B.SH", "name": "B指数"}],
        market="CN", category="宽基",
    )

    correlation = result["correlation"]
    assert correlation["available"] is True
    assert correlation["average_pairwise"] < -0.99
    assert correlation["matrix"][0][0]["correlation"] == 1.0
    assert correlation["matrix"][1][1]["correlation"] == 1.0
    assert correlation["matrix"][0][1]["samples"] == 39
    assert correlation["lowest_pair"]["correlation"] == correlation["matrix"][0][1]["correlation"]
