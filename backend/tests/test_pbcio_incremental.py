from copy import deepcopy
from datetime import date, timedelta

import pytest

from app.custom.pbcio.incremental import date_batches, scope_watermark_key, watermark_after_publish


def test_fourteen_day_outage_replays_missing_days_and_late_nav_overlap():
    params = {"latest_business_days": 3, "market": "O"}
    plan = date_batches(params, "2026-11-20", "2026-12-04")
    assert plan["dates"][0] == "2026-11-12"
    assert plan["dates"][-1] == "2026-12-04"
    assert {"2026-11-23", "2026-11-24", "2026-11-25", "2026-12-01"} <= set(plan["dates"])
    assert len(plan["dates"]) == 17
    assert plan["last_successful_date"] == "2026-11-20"
    assert plan["remaining"] is False
    assert all(request["market"] == "O" for request in plan["requests"])


def test_weekend_request_defaults_to_seven_weekdays_not_three():
    plan = date_batches({"latest_business_days": 3}, None, date(2026, 12, 6))
    assert plan["dates"] == ["2026-11-26", "2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
    assert all(date.fromisoformat(day).weekday() < 5 for day in plan["dates"])


def test_explicit_overlap_is_configurable_and_child_params_are_independent():
    params = {"latest_business_days": 3, "overlap_business_days": 9, "rolling_days": 7,
              "symbols": ["A"], "start_date": "2020-01-01", "end_date": "2026-12-06"}
    original = deepcopy(params)
    plan = date_batches(params, None, "2026-12-06")
    assert len(plan["dates"]) == 9
    assert not ({"latest_business_days", "overlap_business_days", "rolling_days", "start_date", "end_date"} & plan["requests"][0].keys())
    plan["requests"][0]["symbols"].append("B")
    assert params == original
    assert plan["requests"][1]["symbols"] == ["A"]


def test_long_outage_uses_at_most_ninety_calendar_days_and_cursor_has_no_gap():
    params = {"latest_business_days": 3}
    first = date_batches(params, "2025-01-03", "2026-12-04")
    assert first["remaining"] is True
    start, end = date.fromisoformat(first["window_start"]), date.fromisoformat(first["window_end"])
    assert (end - start).days + 1 <= 90
    assert len(first["requests"]) <= 65
    second = date_batches({**params, "backfill_cursor": first["backfill_cursor"]}, "2026-11-30", "2026-12-04")
    expected = date.fromisoformat(first["dates"][-1]) + timedelta(days=1)
    while expected.weekday() >= 5:
        expected += timedelta(days=1)
    assert second["dates"][0] == expected.isoformat()
    assert set(first["dates"]).isdisjoint(second["dates"])
    assert second["dates"][0] < "2026-11-01"


def test_all_recovery_segments_cover_every_weekday_through_now():
    params = {"latest_business_days": 3}
    plans = []
    for _ in range(20):
        plan = date_batches(params, "2025-01-03", "2026-12-04")
        plans.extend(plan["dates"])
        if not plan["remaining"]:
            break
        params["backfill_cursor"] = plan["backfill_cursor"]
    else:
        pytest.fail("有界恢复游标未取得进展")
    first, last = date.fromisoformat(plans[0]), date(2026, 12, 4)
    expected = []
    while first <= last:
        if first.weekday() < 5:
            expected.append(first.isoformat())
        first += timedelta(days=1)
    assert plans == expected


@pytest.mark.parametrize("kwargs", [
    {"published": False, "rows_received": 10},
    {"published": True, "rows_received": 0},
    {"published": True, "rows_received": 10, "skipped": True},
    {"published": True, "rows_received": 10, "partial": True},
])
def test_no_publication_or_incomplete_result_never_advances_watermark(kwargs):
    assert watermark_after_publish("2026-11-20", "2026-12-04", **kwargs) == "2026-11-20"


def test_success_uses_actual_observation_date_and_never_moves_backwards():
    assert watermark_after_publish(None, "2026-12-03", published=True, rows_received=20) == "2026-12-03"
    assert watermark_after_publish("2026-12-04", "2026-12-03", published=True, rows_received=20) == "2026-12-04"


def test_nav_watermark_scopes_do_not_mix_markets_or_individual_funds():
    o = scope_watermark_key("tushare", "fund_nav", {"market": "O", "date": "2026-12-04"})
    e = scope_watermark_key("tushare", "fund_nav", {"market": "E", "date": "2026-12-04"})
    single = scope_watermark_key("tushare", "fund_nav", {"market": "O", "symbol": "000001.OF"})
    assert len({o, e, single}) == 3
    assert o == scope_watermark_key("tushare", "fund_nav", {"market": "O", "latest_business_days": 3, "backfill_cursor": "2020-01-01", "token": "never-in-key"})
    assert "never-in-key" not in o


def test_scope_separates_exchanges_filters_sources_and_datasets():
    base = {"exchange": "CFFEX", "actual_equity_contracts": True}
    keys = {
        scope_watermark_key("tushare", "futures_daily", base),
        scope_watermark_key("tushare", "futures_daily", {**base, "exchange": "SHFE"}),
        scope_watermark_key("tushare", "futures_daily", {"exchange": "CFFEX"}),
        scope_watermark_key("other", "futures_daily", base),
        scope_watermark_key("tushare", "daily", base),
    }
    assert len(keys) == 5


def test_explicit_group_order_does_not_change_scope_but_group_is_not_market_batch():
    first = scope_watermark_key("tushare", "fund_nav", {"market": "O", "symbols": ["B", "A", "A"]})
    second = scope_watermark_key("tushare", "fund_nav", {"market": "O", "symbols": ["A", "B"]})
    assert first == second
    assert first != scope_watermark_key("tushare", "fund_nav", {"market": "O"})


@pytest.mark.parametrize("params", [{"latest_business_days": 0}, {"latest_business_days": True}, {"overlap_business_days": 1.5}])
def test_invalid_controls_fail_instead_of_silently_skipping_history(params):
    with pytest.raises(ValueError):
        date_batches(params, None, "2026-12-04")


def test_future_watermark_is_rejected():
    with pytest.raises(ValueError):
        date_batches({}, "2027-01-01", "2026-12-04")
