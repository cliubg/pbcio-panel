from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.pbcio import assistant_tools, routes
from app.custom.pbcio.service import ResearchService
from app.data_providers.pbcio.ifind import normalize_ifind_table

DAY = "2026-01-05"
CODE = "SAMPLE.IB"


def valuation(day=DAY, **fields):
    return {
        "symbol": CODE, "date": day, "date_role": "bond_valuation_date", "value": .021,
        "unit": "ratio", "currency": "CNY", "yield_type": "ytm", "remaining_years": 2,
        "valuation_kind": "valuation", "valuation_provider": "ChinaBond",
        "coupon_type": "fixed", "has_embedded_option": False, **fields,
    }


def curve(day=DAY, **fields):
    return [
        {"symbol": "CGB.CN", "date": day, "term_years": term, "value": value,
         "unit": "ratio", "currency": "CNY", "yield_type": "ytm", "curve_provider": "ChinaBond",
         **fields}
        for term, value in ((1, .016), (3, .018))
    ]


def test_bond_spread_uses_published_valuation_and_bracketing_points_on_the_same_day(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.store.publish("bond_profiles", "ifind", [{
        "symbol": CODE, "asset_type": "bond", "name": "合成中票", "issuer": "合成发行人",
    }])
    service.store.publish("bond_valuation", "ifind", [valuation(), valuation("2026-01-06")])
    service.store.publish("yield_curve", "chinabond", curve() + curve("2026-01-07"))
    assert [item["symbol"] for item in service.catalog(asset_type="bond", q="合成发行人")["items"]] == [CODE]

    result = service.bond_spread(CODE, "CGB.CN", DAY, "2026-01-07")
    row, = result["rows"]
    assert row["date"] == DAY and row["value"] == 40.0 and row["unit"] == "bp"
    assert row["bond_yield"] == .021 and row["benchmark_yield"] == .017
    assert (row["lower_term"], row["upper_term"], row["lower_yield"], row["upper_yield"]) == (1, 3, .016, .018)
    assert (row["source"], row["benchmark_source"], row["curve_provider"]) == ("ifind", "chinabond", "ChinaBond")
    assert [(gap["date"], gap["code"]) for gap in result["gaps"]] == [("2026-01-06", "benchmark_missing")]
    assert result["summary"]["count"] == 1

    service.yield_curves.refresh()
    assert service.bond_spread(CODE, "CGB.CN", DAY, "2026-01-07") == result
    monkeypatch.setattr(routes, "_service", lambda _: service)
    app = FastAPI()
    app.include_router(routes.router)
    params = {"symbol": CODE, "benchmark_symbol": "CGB.CN", "start_date": DAY, "end_date": "2026-01-07"}
    assert TestClient(app).get("/api/custom/pbcio/bond-spread", params=params).json() == result
    assert assistant_tools.research_analysis(
        {"kind": "bond_spread", **params}, SimpleNamespace(data_dir=tmp_path, repo=None),
    ) == result


@pytest.mark.parametrize(("values", "curves", "cause"), [
    ([valuation(valuation_kind="transaction")], curve(), "valuation_basis"),
    ([valuation(valuation_provider=None)], curve(), "valuation_basis"),
    ([valuation(has_embedded_option=None)], curve(), "instrument_terms"),
    ([valuation(has_embedded_option=True)], curve(), "instrument_terms"),
    ([valuation(record_id="prior"), valuation(record_id="other", value=.024)], curve(), "valuation_conflict"),
    ([valuation(currency="USD")], curve(), "benchmark_basis"),
    ([valuation()], curve(curve_provider="CFETS"), "benchmark_basis"),
    ([valuation()], curve(unit="percent"), "benchmark_basis"),
    ([valuation(remaining_years=4)], curve(), "benchmark_range"),
    ([valuation()], [*curve(), {**curve()[0], "record_id": "other", "value": .025}], "benchmark_conflict"),
])
def test_bond_spread_declines_incomparable_or_ambiguous_inputs(tmp_path, values, curves, cause):
    service = ResearchService(tmp_path)
    service.store.publish("bond_valuation", "ifind", values)
    service.store.publish("yield_curve", "chinabond", curves)
    result = service.bond_spread(CODE, "CGB.CN", DAY, DAY)
    assert result["rows"] == []
    assert [(item["date"], item["code"]) for item in result["gaps"]] == [(DAY, cause)]
    assert result["reason"]


def test_valuation_uses_terms_from_the_same_bond_and_source_only_after_their_effective_date(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("bond_profiles", "ifind", [{
        "symbol": CODE, "terms_effective_date": "2026-01-06",
        "coupon_type": "fixed", "has_embedded_option": False,
    }])
    service.store.publish("bond_valuation", "ifind", [
        valuation(coupon_type=None, has_embedded_option=None),
        valuation("2026-01-06", coupon_type=None, has_embedded_option=None),
        valuation("2026-01-07", coupon_type=None, has_embedded_option=True),
    ])
    service.store.publish("yield_curve", "chinabond", [*curve(), *curve("2026-01-06"), *curve("2026-01-07")])
    result = service.bond_spread(CODE, "CGB.CN", DAY, "2026-01-07")
    row, = result["rows"]
    assert (row["date"], row["value"], row["terms_profile_date"]) == ("2026-01-06", 40.0, "2026-01-06")
    assert [(gap["date"], gap["code"]) for gap in result["gaps"]] == [
        (DAY, "instrument_terms"), ("2026-01-07", "instrument_terms"),
    ]


@pytest.mark.parametrize(("symbol", "channel", "compiler"), [
    ("CFETS_CDB.CN", "chinamoney", "CFETS"),
    ("CHINABOND_CDB.CN", "chinabond", "ChinaBond"),
])
def test_same_compiler_policy_bank_reference_uses_the_exact_tenor(tmp_path, symbol, channel, compiler):
    service = ResearchService(tmp_path)
    service.store.publish("bond_valuation", "ifind", [valuation(valuation_provider=compiler)])
    service.store.publish("yield_curve", channel, [
        {"symbol": symbol, "date": DAY, "term_years": 2, "value": .0195,
         "unit": "ratio", "curve_provider": compiler, "currency": "CNY", "yield_type": "ytm"},
    ])
    row, = service.bond_spread(CODE, symbol, DAY, DAY)["rows"]
    assert row["value"] == 15.0
    assert (row["lower_term"], row["upper_term"]) == (2, 2)
    assert row["benchmark_source"] == channel


def test_splits_analysis_at_a_compiler_change_without_mixing_the_trend(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("bond_valuation", "ifind", [valuation(), valuation("2026-01-06", valuation_provider="CFETS")])
    service.store.publish("yield_curve", "sample", [*curve(), *curve("2026-01-06", curve_provider="CFETS")])
    result = service.bond_spread(CODE, "CGB.CN", DAY, "2026-01-06")
    assert result["rows"] == []
    assert [gap["code"] for gap in result["gaps"]] == ["scope_change","scope_change"]


def test_ifind_bond_valuation_keeps_the_vendor_explicit_basis_and_instrument_terms():
    normalized = normalize_ifind_table({
        "answer": (
            "|债券代码|估值日期|中债估值到期收益率（%）|剩余期限（年）|币种|票息类型|是否含权|\n"
            "|---|---|---|---|---|---|---|\n"
            "|SAMPLE.IB|2026-01-05|2.1|2|人民币|固定利率|否|"
        ),
    }, "bond_valuation", {"symbol": CODE, "date": DAY})[0]
    assert {key:normalized.get(key) for key in (
        "date", "date_role", "value", "valuation_kind", "valuation_provider", "yield_type",
        "remaining_years", "currency", "coupon_type", "has_embedded_option",
    )} == {
        "date": DAY, "date_role": "bond_valuation_date", "value": .021, "valuation_kind": "valuation",
        "valuation_provider": "ChinaBond", "yield_type": "ytm", "remaining_years": 2,
        "currency": "CNY", "coupon_type": "fixed", "has_embedded_option": False,
    }
    raw_only = normalize_ifind_table({
        "answer": "|证券代码|交易日期|到期收益率（%）|\n|---|---|---|\n|SAMPLE.IB|2026-01-05|2.1|",
    }, "bond_valuation", {"symbol": CODE, "date": DAY})[0]
    assert raw_only["value"] == .021
    assert not raw_only.get("valuation_kind") and not raw_only.get("valuation_provider")
