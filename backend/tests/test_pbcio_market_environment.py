from __future__ import annotations

import copy
import json
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.pbcio import routes
from app.custom.pbcio.index_analysis import (
    BOND_10Y,
    BROAD_BENCHMARKS,
    equity_risk_premium,
    fear_greed,
)
from app.custom.pbcio.market_environment import build_market_environment
from app.custom.pbcio.service import ResearchService
from app.custom.pbcio.store import write_json

START = date(2025, 1, 1)
ALL_BENCHMARKS = [(symbol, market) for symbol, _, market in BROAD_BENCHMARKS]
ALL_COMBINATIONS = [
    (symbol, bond_market)
    for symbol, _, _ in BROAD_BENCHMARKS
    for bond_market in ("CN", "US")
]


def _daily_rows(count: int = 180, *, start: date = START, source: str = "fixture") -> list[dict]:
    price = 100.0
    rows = []
    for index in range(count):
        price *= 1.001
        rows.append({
            "date": (start + timedelta(days=index)).isoformat(),
            "close": price,
            "source": source,
        })
    return rows


def _valuation_rows(
    count: int = 24,
    *,
    pe: float = 20.0,
    start: date = START,
    source: str = "fixture",
) -> list[dict]:
    return [
        {
            "date": (start + timedelta(days=index * 3)).isoformat(),
            "pe": pe + index * 0.1,
            "source": source,
        }
        for index in range(count)
    ]


def _bond_rows(
    market: str,
    count: int = 45,
    *,
    start: date = START,
    source: str = "fixture",
) -> list[dict]:
    level = 2.0 if market == "CN" else 4.0
    slope = 0.01 if market == "CN" else -0.01
    return [
        {
            "date": (start + timedelta(days=index * 4)).isoformat(),
            "term_years": 10.0,
            "yield": level + index * slope,
            "source": source,
        }
        for index in range(count)
    ]


def _observation(dataset: str, rows: list[dict], *, source: str = "fixture") -> dict:
    return {
        "dataset": dataset,
        "source": source,
        "rows": rows,
        "available_sources": [source] if source else [],
        "generation": 7,
    }


def _bundle(
    *,
    daily_by_symbol: dict[str, list[dict]] | None = None,
    valuations_by_symbol: dict[str, list[dict]] | None = None,
    bonds_by_market: dict[str, list[dict]] | None = None,
    combinations: list[tuple[str, str]] | None = None,
    requested_as_of: str | None = None,
) -> dict:
    if daily_by_symbol is None:
        daily_by_symbol = {
            symbol: _daily_rows() for symbol, _, _ in BROAD_BENCHMARKS
        }
    if valuations_by_symbol is None:
        valuations_by_symbol = {
            symbol: _valuation_rows() for symbol, _, _ in BROAD_BENCHMARKS
        }
    if bonds_by_market is None:
        bonds_by_market = {
            market: _bond_rows(market) for market in ("CN", "US")
        }
    return build_market_environment(
        daily_by_symbol={
            symbol: _observation("daily", rows)
            for symbol, rows in daily_by_symbol.items()
        },
        valuations_by_symbol={
            symbol: _observation("index_valuation", rows)
            for symbol, rows in valuations_by_symbol.items()
        },
        bonds_by_market={
            market: _observation("yield_curve", rows)
            for market, rows in bonds_by_market.items()
        },
        requested_combinations=ALL_COMBINATIONS if combinations is None else combinations,
        generation=7,
        requested_as_of=requested_as_of,
    )


def _service_client(monkeypatch, service: ResearchService) -> TestClient:
    monkeypatch.setattr(routes, "_service", lambda _: service)
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 12345))


def _publish_market_fixture(service: ResearchService) -> None:
    service.store.publish(
        "daily",
        "fixture",
        [
            {**row, "symbol": symbol, "provider_private": {"api_key": "never-return"}}
            for symbol, _, _ in BROAD_BENCHMARKS
            for row in _daily_rows()
        ],
    )
    service.store.publish(
        "index_valuation",
        "fixture",
        [
            {**row, "symbol": symbol}
            for symbol, _, _ in BROAD_BENCHMARKS
            for row in _valuation_rows()
        ],
    )
    service.store.publish(
        "yield_curve",
        "fixture",
        [
            {**row, "symbol": symbol}
            for market, symbol in BOND_10Y.items()
            for row in _bond_rows(market)
        ],
    )


def test_me01_t01_all_seven_benchmarks_and_two_bond_legs_have_stable_independent_order():
    result = _bundle()

    assert result["status"] == "ready"
    assert result["requested_combinations"] == [
        {"benchmark_symbol": symbol, "bond_market": market}
        for symbol, market in ALL_COMBINATIONS
    ]
    assert len(result["items"]) == 14
    assert [
        (item["benchmark_symbol"], item["bond_leg"]["market"])
        for item in result["items"]
    ] == ALL_COMBINATIONS


def test_me01_t02_same_benchmark_has_independent_bond_legs_without_averaging():
    fixtures = {
        "daily_by_symbol": {"000300.SH": _daily_rows()},
        "valuations_by_symbol": {"000300.SH": _valuation_rows(pe=20.0)},
        "bonds_by_market": {"CN": _bond_rows("CN"), "US": _bond_rows("US")},
        "combinations": [("000300.SH", "CN"), ("000300.SH", "US")],
    }

    result = _bundle(**fixtures)

    cn_item, us_item = result["items"]
    assert cn_item["benchmark_symbol"] == us_item["benchmark_symbol"] == "000300.SH"
    assert cn_item["bond_leg"]["market"] == "CN"
    assert us_item["bond_leg"]["market"] == "US"
    assert cn_item["erp"]["current_spread_pct"] != us_item["erp"]["current_spread_pct"]
    assert cn_item["fear_greed"]["score"] != us_item["fear_greed"]["score"]
    assert "average" not in result
    assert "signal" not in result


def test_me01_t03_erp_keeps_valuation_and_actual_bond_observation_dates_separate():
    valuation = [{"date": "2025-01-10", "pe": 20.0, "source": "valuation-source"}]
    bond = [{
        "date": "2025-01-05",
        "term_years": 10.0,
        "yield": 2.0,
        "source": "bond-source",
    }]

    direct = equity_risk_premium(valuation, bond)
    result = _bundle(
        daily_by_symbol={"000300.SH": _daily_rows()},
        valuations_by_symbol={"000300.SH": valuation},
        bonds_by_market={"CN": bond},
        combinations=[("000300.SH", "CN")],
    )
    payload = result["items"][0]["erp"]

    assert direct["latest_bond_observation_date"] == "2025-01-05"
    assert direct["series"][0]["bond_observation_date"] == "2025-01-05"
    assert payload["valuation_date"] == "2025-01-10"
    assert payload["bond_observation_date"] == "2025-01-05"
    assert payload["history"][0]["valuation_date"] == "2025-01-10"
    assert payload["history"][0]["bond_observation_date"] == "2025-01-05"
    assert payload["status"] == "partial"


def test_me01_t04_fear_greed_keeps_market_and_bond_observation_dates_separate():
    daily = _daily_rows(count=140)
    previous_market_date = date.fromisoformat(daily[-21]["date"])
    current_market_date = date.fromisoformat(daily[-1]["date"])
    bond = [
        {
            "date": (previous_market_date - timedelta(days=1)).isoformat(),
            "term_years": 10.0,
            "yield": 2.0,
            "source": "bond-source",
        },
        {
            "date": (current_market_date - timedelta(days=1)).isoformat(),
            "term_years": 10.0,
            "yield": 2.2,
            "source": "bond-source",
        },
    ]

    direct = fear_greed(daily, bond)
    result = _bundle(
        daily_by_symbol={"000300.SH": daily},
        valuations_by_symbol={"000300.SH": _valuation_rows()},
        bonds_by_market={"CN": bond},
        combinations=[("000300.SH", "CN")],
    )
    payload = result["items"][0]["fear_greed"]

    assert direct["market_observation_date"] == current_market_date.isoformat()
    assert direct["bond_observation_date"] == (current_market_date - timedelta(days=1)).isoformat()
    assert direct["previous_bond_observation_date"] == (
        previous_market_date - timedelta(days=1)
    ).isoformat()
    assert payload["market_observation_date"] == current_market_date.isoformat()
    assert payload["bond_observation_date"] == direct["bond_observation_date"]
    assert payload["previous_bond_observation_date"] == direct["previous_bond_observation_date"]


def test_me01_t05_missing_valuation_keeps_erp_missing_and_fear_greed_available():
    result = _bundle(
        daily_by_symbol={"000300.SH": _daily_rows()},
        valuations_by_symbol={},
        bonds_by_market={"CN": _bond_rows("CN")},
        combinations=[("000300.SH", "CN")],
    )
    item = result["items"][0]

    assert item["erp"]["status"] == "missing"
    assert item["erp"]["available"] is False
    assert item["erp"]["current_spread_pct"] is None
    assert item["fear_greed"]["status"] == "ready"
    assert item["status"] == "partial"
    assert any(gap["panel"] == "erp" and gap["dataset"] == "index_valuation" for gap in item["gaps"])


def test_me01_t06_missing_bond_leg_keeps_erp_missing_and_fear_greed_partial():
    valuations = _valuation_rows()
    for row in valuations:
        row["long_rate"] = 3.0
    result = _bundle(
        daily_by_symbol={"000300.SH": _daily_rows()},
        valuations_by_symbol={"000300.SH": valuations},
        bonds_by_market={},
        combinations=[("000300.SH", "CN")],
    )
    item = result["items"][0]

    assert item["erp"]["status"] == "missing"
    assert item["fear_greed"]["available"] is True
    assert item["fear_greed"]["status"] == "partial"
    assert item["fear_greed"]["score"] != 50
    assert "safe_haven" in item["fear_greed"]["omitted_inputs"]
    assert item["status"] == "partial"


def test_me01_t07_short_daily_history_missing_does_not_block_erp():
    result = _bundle(
        daily_by_symbol={"000300.SH": _daily_rows(count=129)},
        valuations_by_symbol={"000300.SH": _valuation_rows()},
        bonds_by_market={"CN": _bond_rows("CN")},
        combinations=[("000300.SH", "CN")],
    )
    item = result["items"][0]

    assert item["fear_greed"]["status"] == "missing"
    assert item["fear_greed"]["score"] is None
    assert item["erp"]["status"] == "ready"
    assert item["status"] == "partial"


def test_me01_t08_no_erp_overlap_returns_missing_instead_of_zero_or_neutral():
    result = _bundle(
        daily_by_symbol={"000300.SH": _daily_rows()},
        valuations_by_symbol={
            "000300.SH": [{"date": "2025-01-01", "pe": 20.0, "source": "fixture"}],
        },
        bonds_by_market={
            "CN": [{
                "date": "2025-02-01",
                "term_years": 10.0,
                "yield": 2.0,
                "source": "fixture",
            }],
        },
        combinations=[("000300.SH", "CN")],
    )
    erp = result["items"][0]["erp"]

    assert erp["status"] == "missing"
    assert erp["current_spread_pct"] is None
    assert erp["historical_percentile"] is None
    assert "没有重叠" in erp["reason"]


@pytest.mark.parametrize("benchmark", ["000001.SH", "399006.SZ", "931079.CSI"])
def test_me01_t09_t14_unknown_industry_theme_or_other_symbol_is_http_400(
    tmp_path, monkeypatch, benchmark,
):
    service = ResearchService(tmp_path)
    with _service_client(monkeypatch, service) as client:
        response = client.get(
            "/api/custom/pbcio/index-market-environment",
            params={"benchmark": benchmark},
        )

    assert response.status_code == 400
    assert "宽基" in response.json()["detail"]


@pytest.mark.parametrize("params", [{"benchmark": ""}, {"bond_market": ""}])
def test_me01_empty_query_values_are_http_400(tmp_path, monkeypatch, params):
    service = ResearchService(tmp_path)
    with _service_client(monkeypatch, service) as client:
        response = client.get(
            "/api/custom/pbcio/index-market-environment",
            params=params,
        )

    assert response.status_code == 400
    assert "不能为空" in response.json()["detail"]


def test_me01_t10_repeated_parameters_are_deduplicated_in_first_seen_order(
    tmp_path, monkeypatch,
):
    service = ResearchService(tmp_path)
    monkeypatch.setattr(
        service,
        "_observations",
        lambda dataset, symbol, **_: _observation(dataset, [], source=""),
    )
    with _service_client(monkeypatch, service) as client:
        response = client.get(
            "/api/custom/pbcio/index-market-environment",
            params=[
                ("benchmark", "000905.SH"),
                ("benchmark", "000300.SH"),
                ("benchmark", "000905.SH"),
                ("bond_market", "US"),
                ("bond_market", "CN"),
                ("bond_market", "US"),
            ],
        )

    assert response.status_code == 200
    assert response.json()["requested_combinations"] == [
        {"benchmark_symbol": "000905.SH", "bond_market": "US"},
        {"benchmark_symbol": "000905.SH", "bond_market": "CN"},
        {"benchmark_symbol": "000300.SH", "bond_market": "US"},
        {"benchmark_symbol": "000300.SH", "bond_market": "CN"},
    ]


def test_me01_t11_as_of_never_uses_later_daily_valuation_or_bond_rows(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.store.publish(
        "daily",
        "fixture",
        [
            {
                "symbol": "000300.SH",
                "date": day,
                "close": 100 + index,
            }
            for index, day in enumerate(
                (START + timedelta(days=offset)).isoformat() for offset in range(180)
            )
        ],
    )
    service.store.publish(
        "index_valuation",
        "fixture",
        [
            {
                "symbol": "000300.SH",
                "date": (START + timedelta(days=index * 3)).isoformat(),
                "pe": 20 + index * 0.1,
            }
            for index in range(30)
        ],
    )
    service.store.publish(
        "yield_curve",
        "fixture",
        [
            {
                "symbol": "CGB.CN",
                "date": (START + timedelta(days=index * 2)).isoformat(),
                "term_years": 10.0,
                "yield": 2.0 + index * 0.01,
            }
            for index in range(60)
        ],
    )
    cutoff = (START + timedelta(days=45)).isoformat()
    with _service_client(monkeypatch, service) as client:
        response = client.get(
            "/api/custom/pbcio/index-market-environment",
            params=[("benchmark", "000300.SH"), ("bond_market", "CN"), ("as_of", cutoff)],
        )

    assert response.status_code == 200
    item = response.json()["items"][0]
    evidence_dates = [entry["as_of"] for entry in item["evidence"] if entry["as_of"]]
    assert item["inputs"]["daily"]["latest_date"] <= cutoff
    assert item["inputs"]["valuation"]["latest_date"] <= cutoff
    assert item["inputs"]["bond"]["latest_date"] <= cutoff
    assert all(day <= cutoff for day in evidence_dates)
    assert response.json()["requested_as_of"] == cutoff


def test_me01_t12_response_keeps_one_generation_when_manifest_is_replaced_mid_read(
    tmp_path, monkeypatch,
):
    service = ResearchService(tmp_path)
    _publish_market_fixture(service)
    captured_generation = service.store.manifest()["generation"]
    original = service._observations
    calls = 0

    def replace_after_first_read(dataset, symbol, **kwargs):
        nonlocal calls
        calls += 1
        result = original(dataset, symbol, **kwargs)
        if calls == 1:
            snapshot = copy.deepcopy(service.store.manifest())
            snapshot["generation"] = captured_generation + 100
            write_json(service.store.manifest_path, snapshot, compact=True)
        return result

    monkeypatch.setattr(service, "_observations", replace_after_first_read)
    with _service_client(monkeypatch, service) as client:
        response = client.get(
            "/api/custom/pbcio/index-market-environment",
            params=[("benchmark", "000300.SH"), ("bond_market", "CN")],
        )

    payload = response.json()
    assert response.status_code == 200
    assert calls >= 3
    assert payload["generation"] == captured_generation
    assert {entry["generation"] for entry in payload["items"][0]["evidence"]} == {
        captured_generation,
    }
    assert service.store.manifest()["generation"] == captured_generation + 100


def test_me01_t13_existing_index_endpoints_keep_old_fields_and_values(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    _publish_market_fixture(service)
    with _service_client(monkeypatch, service) as client:
        analysis = client.get(
            "/api/custom/pbcio/index-analysis",
            params={"symbol": "000300.SH", "bond_market": "CN"},
        )
        risk_matrix = client.get("/api/custom/pbcio/index-risk-matrix")

    assert analysis.status_code == 200
    analysis_payload = analysis.json()
    expected_erp = equity_risk_premium(_valuation_rows(pe=20.0), _bond_rows("CN"))
    assert analysis_payload["erp"]["available"] is True
    assert analysis_payload["erp"]["latest"] == expected_erp["latest"]
    assert analysis_payload["fear_greed"]["available"] is True
    assert 0 <= analysis_payload["fear_greed"]["score"] <= 100
    assert analysis_payload["inputs"]["daily"]["latest_date"]
    assert risk_matrix.status_code == 200
    risk_payload = risk_matrix.json()
    assert len(risk_payload["benchmarks"]) == 7
    assert risk_payload["available"] is True
    assert (
        risk_payload["benchmarks"][0]["combinations"]["CN"]["latest"]
        == expected_erp["latest"]
    )


def test_me01_t15_success_json_does_not_leak_paths_credentials_or_private_provider_fields(
    tmp_path, monkeypatch,
):
    service = ResearchService(tmp_path)
    _publish_market_fixture(service)
    with _service_client(monkeypatch, service) as client:
        response = client.get(
            "/api/custom/pbcio/index-market-environment",
            params=[("benchmark", "000300.SH"), ("bond_market", "CN")],
        )

    assert response.status_code == 200
    body = response.text
    assert str(tmp_path) not in body
    assert "api_key" not in body
    assert "credential" not in body
    assert "provider_private" not in body
    json.loads(body)


def test_me01_t16_every_item_has_three_auditable_evidence_refs():
    result = _bundle(
        daily_by_symbol={"000300.SH": _daily_rows()},
        valuations_by_symbol={"000300.SH": _valuation_rows()},
        bonds_by_market={"CN": _bond_rows("CN")},
        combinations=[("000300.SH", "CN")],
    )
    item = result["items"][0]

    assert {entry["dataset"] for entry in item["evidence"]} == {
        "daily",
        "index_valuation",
        "yield_curve",
    }
    for entry in item["evidence"]:
        assert entry["symbol"]
        assert entry["source"] == "fixture"
        assert entry["as_of"]
        assert entry["fields"]
        assert entry["generation"] == result["generation"]
        assert entry["evidence_id"]


def test_build_market_environment_has_no_joint_signal_or_cross_benchmark_aggregate_output():
    result = _bundle()
    payload_text = json.dumps(result, ensure_ascii=False)

    assert "signal" not in payload_text
    assert "position" not in payload_text
    assert "quadrant" not in payload_text
    assert "average" not in payload_text
    assert result["scope_mode"] == "standalone"
    assert result["snapshot_id"] is None
    assert result["research_set_revision"] is None
    assert isinstance(result["environment_id"], str)
    assert len(result["environment_id"]) <= 32


def test_market_environment_service_with_no_published_rows_returns_200_missing(
    tmp_path, monkeypatch,
):
    service = ResearchService(tmp_path)
    with _service_client(monkeypatch, service) as client:
        response = client.get(
            "/api/custom/pbcio/index-market-environment",
            params=[("benchmark", "000300.SH"), ("bond_market", "CN")],
        )

    assert response.status_code == 200
    assert response.json()["status"] == "missing"
    assert response.json()["items"][0]["status"] == "missing"
    assert response.json()["items"][0]["erp"]["current_spread_pct"] is None
    assert response.json()["items"][0]["fear_greed"]["score"] is None
