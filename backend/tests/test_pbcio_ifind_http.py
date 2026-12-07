import json

import httpx
import pytest

from app.custom.pbcio.service import ResearchService
from app.custom.pbcio.store import write_json
from app.data_providers.pbcio import SourceError, create_provider


def test_ifind_http_trades_use_explicit_unadjusted_daily_series_and_operator_credential():
    requests = []

    def respond(request):
        requests.append(request)
        assert request.url.host == "quantapi.51ifind.com"
        if request.url.path == "/api/v1/get_access_token":
            assert request.headers["refresh_token"] == "fixture-refresh"
            assert "access_token" not in request.headers
            return httpx.Response(200, json={"errorcode": 0, "data": {"access_token": "fixture-access"}})
        assert request.url.path == "/api/v1/cmd_history_quotation"
        assert request.headers["access_token"] == "fixture-access"
        assert "refresh_token" not in request.headers
        query = json.loads(request.content)
        assert query == {
            "codes": "600000.SH,000001.SZ", "indicators": "open,high,low,close",
            "startdate": "2026-12-01", "enddate": "2026-12-03",
            "functionpara": {"Interval": "D", "CPS": "1", "Currency": "YSHB", "Fill": "Omit"},
        }
        return httpx.Response(200, json={"errorcode": 0, "tables": [{
            "thscode": symbol, "time": ["2026-12-01", "2026-12-03"],
            "table": {"open": [4, 5], "high": [5, 6], "low": [4, 5], "close": [5, 6]},
        } for symbol in ("600000.SH", "000001.SZ")]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = create_provider("ifind", {"http_api": True, "refresh_token": "fixture-refresh"}, client=client)
        result = adapter.fetch("daily", {
            "symbols": ["600000.SH", "000001.SZ"], "start_date": "2026-12-01", "end_date": "2026-12-03",
        })
    assert len(requests) == 2
    assert len(result.rows) == 4 and result.metadata["transport"] == "http"
    assert {row["symbol"] for row in result.rows} == {"600000.SH", "000001.SZ"}
    assert {row["date"] for row in result.rows} == {"2026-12-01", "2026-12-03"}
    assert all(row["price_basis"] == "raw" and row["currency"] == "CNY" for row in result.rows)


def test_ifind_http_does_not_reuse_an_existing_mcp_token_or_retry_an_invalid_refresh():
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(401, json={"errorcode": -1301, "errmsg": "Refresh_Token is expired or illegal."})

    params = {"symbol": "600000.SH", "date": "2026-12-03"}
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = create_provider("ifind", {
            "http_api": True, "authorization": "fixture-mcp", "mcp_url": "https://fixture.invalid/mcp",
        }, client=client)
        with pytest.raises(SourceError) as missing:
            adapter.fetch("daily", params)
        assert missing.value.category == "credential" and requests == []

        adapter = create_provider("ifind", {"http_api": True, "refresh_token": "fixture-expired"}, client=client)
        with pytest.raises(SourceError) as invalid:
            adapter.fetch("daily", params)
        assert invalid.value.category == "credential" and len(requests) == 1
        assert "fixture-expired" not in str(invalid.value)


def test_ifind_http_rejects_unrequested_symbol_before_publication():
    def respond(request):
        if request.url.path.endswith("/get_access_token"):
            return httpx.Response(200, json={"errorcode": 0, "data": {"access_token": "fixture-access"}})
        return httpx.Response(200, json={"errorcode": 0, "tables": [{
            "thscode": "000002.SZ", "time": ["2026-12-03"],
            "table": {"open": [4], "high": [5], "low": [4], "close": [5]},
        }]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        source = create_provider("ifind", {"http_api": True, "refresh_token": "fixture-identity"}, client=client)
        with pytest.raises(SourceError) as invalid:
            source.fetch("daily", {"symbol": "000001.SZ", "date": "2026-12-03"})
        assert invalid.value.category == "identity"


def test_ifind_source_card_shows_http_scope_and_pauses_mcp_only_schedules(tmp_path):
    service = ResearchService(tmp_path)
    service.configure_source("ifind", {"mcp_config_path": "/fixture/ifind.toml"}, True)
    existing = {"status": "succeeded", "dataset": "capabilities"}
    write_json(service.store.root / "connection_tests" / "ifind.json", existing)
    service.set_schedules([
        {"id": dataset, "enabled": True, "interval_minutes": 1440, "request": {
            "source": "ifind", "dataset": dataset, "params": {"symbol": "600000.SH"},
        }}
        for dataset in ("daily", "fund_nav")
    ])
    service.configure_source("ifind", {"http_api": True}, True)
    sources = service.sources()
    card = next(row for row in sources["sources"] if row["name"] == "ifind")
    assert card["datasets"] == ["daily"]
    assert card["connection_test"] is None
    assert {plan["id"]: plan["enabled"] for plan in sources["schedules"]} == {"daily": True, "fund_nav": False}
    result = service.test_source_connection("ifind")
    assert result["dataset"] == "daily" and result["transport"] == "http" and result["error_category"] == "credential"
