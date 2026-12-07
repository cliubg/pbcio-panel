"""Contract checks for the host's direct TickFlow HTTP connection."""

import json

import httpx
import pytest
from app.tickflow.http_client import (
    AsyncTickFlowHTTPClient,
    TickFlowHTTPClient,
    TickFlowRequestError,
)

SYMBOL = "600000.SH"
SECOND = "000001.SZ"
BASE = "https://market.example.test"
BAR = {"timestamp": [1796083200000], "open": [10.0], "close": [11.0]}


def test_existing_operations_use_their_documented_http_endpoints():
    cases = [
        (lambda api: api.klines.get(SYMBOL, period="1d", count=2),
         "GET", "/v1/klines", {"symbol": SYMBOL, "period": "1d", "count": "2"}, None, BAR),
        (lambda api: api.klines.batch([SYMBOL, SECOND], period="1m", start_time=1700000000000,
                                    adjust="none", show_progress=False),
         "GET", "/v1/klines/batch", {"symbols": f"{SYMBOL},{SECOND}", "period": "1m",
                                      "start_time": "1700000000000", "adjust": "none"}, None, {SYMBOL: BAR}),
        (lambda api: api.klines.intraday(SYMBOL, count=3),
         "GET", "/v1/klines/intraday", {"symbol": SYMBOL, "count": "3"}, None, BAR),
        (lambda api: api.klines.intraday_batch([SYMBOL], count=3),
         "GET", "/v1/klines/intraday/batch", {"symbols": SYMBOL, "count": "3"}, None, {SYMBOL: BAR}),
        (lambda api: api.klines.intraday_universe("CN_Equity_A", count=3),
         "GET", "/v1/klines/intraday/universe", {"universes": "CN_Equity_A", "count": "3"}, None, {SYMBOL: BAR}),
        (lambda api: api.klines.ex_factors([SYMBOL], end_time=1797000000000),
         "GET", "/v1/klines/ex-factors", {"symbols": SYMBOL, "end_time": "1797000000000"}, None, {SYMBOL: []}),
        (lambda api: api.quotes.get(symbols=[SYMBOL]),
         "GET", "/v1/quotes", {"symbols": SYMBOL}, None, [{"symbol": SYMBOL}]),
        (lambda api: api.quotes.get_by_symbols([SYMBOL]),
         "POST", "/v1/quotes", {}, {"symbols": [SYMBOL]}, [{"symbol": SYMBOL}]),
        (lambda api: api.quotes.get_by_universes(["CN_Index"]),
         "POST", "/v1/quotes", {}, {"universes": ["CN_Index"]}, [{"symbol": SYMBOL}]),
        (lambda api: api.depth.get(SYMBOL),
         "GET", "/v1/depth", {"symbol": SYMBOL}, None, {"symbol": SYMBOL, "asks": []}),
        (lambda api: api.depth.batch([SYMBOL]),
         "GET", "/v1/depth/batch", {"symbols": SYMBOL}, None, {SYMBOL: {"asks": []}}),
        (lambda api: api.exchanges.get_instruments("SH", instrument_type="stock"),
         "GET", "/v1/exchanges/SH/instruments", {"type": "stock"}, None, [{"symbol": SYMBOL}]),
        (lambda api: api.universes.list(),
         "GET", "/v1/universes", {}, None, [{"id": "CN_Index"}]),
        (lambda api: api.instruments.batch([SYMBOL]),
         "POST", "/v1/instruments", {}, {"symbols": [SYMBOL]}, [{"symbol": SYMBOL}]),
    ]
    for call, method, path, params, body, result in cases:
        def respond(request, expected=(method, path, params, body), response_data=result):
            assert request.url.host == "market.example.test"
            assert request.headers["x-api-key"] == "fixture-key"
            actual_body = json.loads(request.content) if request.content else None
            assert (request.method, request.url.path, dict(request.url.params), actual_body) == expected
            return httpx.Response(200, json={"data": response_data})

        with TickFlowHTTPClient(api_key="fixture-key", base_url=BASE,
                                transport=httpx.MockTransport(respond)) as api:
            assert call(api) == result


@pytest.mark.parametrize(("operation", "path"), [
    ("income", "income"), ("balance_sheet", "balance-sheet"), ("cash_flow", "cash-flow"),
    ("metrics", "metrics"), ("shares", "shares"),
])
def test_financial_dates_and_latest_flag_are_passed_without_conversion(operation, path):
    rows = {SYMBOL: [{"report_date": "2026-09-30"}]}

    def respond(request):
        assert (request.method, request.url.path) == ("GET", f"/v1/financials/{path}")
        assert dict(request.url.params) == {"symbols": SYMBOL, "start_date": "2026-01-01", "latest": "false"}
        return httpx.Response(200, json={"data": rows})

    with TickFlowHTTPClient(transport=httpx.MockTransport(respond)) as api:
        assert getattr(api.financials, operation)([SYMBOL], start_date="2026-01-01", latest=False) == rows


def test_quote_dataframe_preserves_flattened_extensions_and_the_market_wallclock():
    row = {"symbol": SYMBOL, "timestamp": 1796083200000, "last_price": 11.0,
           "ext": {"name": "样本", "change_pct": 0.02}}
    with TickFlowHTTPClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"data": [row]}))) as api:
        frame = api.quotes.get(symbols=[SYMBOL], as_dataframe=True)
    assert frame.to_dict("records") == [
        {"symbol": SYMBOL, "timestamp": 1796083200000, "last_price": 11.0, "trade_date": "2026-12-01",
         "trade_time": "2026-12-01 08:00:00", "ext.name": "样本", "ext.change_pct": 0.02}
    ]


def test_batch_limits_keep_the_result_keyed_by_symbol_and_empty_batches_make_no_request():
    requested = []

    def respond(request):
        symbols = request.url.params["symbols"].split(",")
        requested.append(symbols)
        return httpx.Response(200, json={"data": {symbol: BAR for symbol in symbols}})

    with TickFlowHTTPClient(transport=httpx.MockTransport(respond)) as api:
        assert api.klines.batch([]) == {}
        result = api.klines.batch([SYMBOL, SECOND], batch_size=1)
    assert sorted(requested) == sorted([[SYMBOL], [SECOND]])
    assert list(result) == [SYMBOL, SECOND]


def test_credentials_are_omitted_on_free_host_and_permission_errors_do_not_retry():
    requested = []

    def respond(request):
        requested.append(request)
        if "x-api-key" not in request.headers:
            return httpx.Response(200, json={"data": BAR})
        return httpx.Response(403, json={"code": "NO_PERMISSION", "message": "权限不足 fixture-key"})

    transport = httpx.MockTransport(respond)
    with TickFlowHTTPClient.free(transport=transport) as api:
        assert api.klines.get(SYMBOL) == BAR
    with TickFlowHTTPClient(api_key="fixture-key", transport=transport) as api, pytest.raises(TickFlowRequestError) as caught:
        api.klines.get(SYMBOL)
    assert caught.value.status_code == 403
    assert caught.value.code == "NO_PERMISSION"
    assert "fixture-key" not in str(caught.value)
    assert len(requested) == 2
    assert requested[0].url.host == "free-api.tickflow.org"
    assert requested[1].url.host == "api.tickflow.org"


def test_retry_after_is_respected_and_a_long_cooldown_is_returned_to_the_caller(monkeypatch):
    delays = []
    monkeypatch.setattr("app.tickflow.http_client.time.sleep", delays.append)
    responses = iter([
        httpx.Response(429, headers={"Retry-After": "2"}, json={"code": "LIMIT", "message": "限流"}),
        httpx.Response(200, json={"data": BAR}),
        httpx.Response(429, headers={"Retry-After": "95"}, json={"code": "LIMIT", "message": "限流"}),
    ])
    with TickFlowHTTPClient(transport=httpx.MockTransport(lambda _: next(responses))) as api:
        assert api.klines.get(SYMBOL) == BAR
        with pytest.raises(TickFlowRequestError) as caught:
            api.klines.get(SYMBOL)
    assert delays == [2.0]
    assert caught.value.retry_after == 95


async def test_async_client_uses_the_same_endpoint_and_result_contract():
    def respond(request):
        assert request.url.path == "/v1/klines/batch"
        assert request.url.params["period"] == "1d"
        symbol = request.url.params["symbols"]
        return httpx.Response(200, json={"data": {symbol: BAR}})

    async with AsyncTickFlowHTTPClient.free(transport=httpx.MockTransport(respond)) as api:
        assert await api.klines.batch([SYMBOL, SECOND], period="1d", batch_size=1) == {SYMBOL: BAR, SECOND: BAR}
