from __future__ import annotations

import json
from urllib.parse import unquote

import httpx
import polars as pl
import pytest

from app.data_providers.pbcio import SourceError, create_provider, provider_specs
from app.data_providers.pbcio.chinamoney import curve_catalog, normalize_curve_history
from app.data_providers.pbcio.choice import normalize_choice
from app.data_providers.pbcio.csi import normalize_csi_constituents
from app.data_providers.pbcio.eastmoney import parse_fund_classifications, parse_fund_holdings
from app.data_providers.pbcio.hsi import normalize_hsi_catalog, normalize_hsi_history
from app.data_providers.pbcio.ifind import (
    normalize_ifind_table,
    parse_mcp_response,
    unwrap_ifind_result,
)
from app.data_providers.pbcio.macro import parse_chinabond_table, parse_treasury_xml
from app.data_providers.pbcio.market import normalize_yahoo
from app.data_providers.pbcio.nasdaq import normalize_nasdaq_history, parse_directory
from app.data_providers.pbcio.sec import financial_statement_coverage, normalize_companyfacts
from app.data_providers.pbcio.sina import normalize_sina_us_history
from app.data_providers.pbcio.tickflow_free import normalize_tickflow_daily
from app.data_providers.pbcio.tushare import normalize_daily, normalize_fund


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_specs_have_stable_factory_contract():
    specs = provider_specs()
    assert len({row["name"] for row in specs}) == len(specs)
    for spec in specs:
        source = create_provider(spec["name"], {"min_interval": 0})
        assert list(source.datasets) == spec["datasets"]
        assert list(source.valuation_markets) == spec["valuation_markets"]
        assert list(source.valuation_categories) == spec["valuation_categories"]
        for field in spec["config_fields"]:
            assert {"name", "label", "secret", "required", "default"} <= field.keys()


def test_fund_asset_class_is_not_an_operation_type():
    row = normalize_fund({"ts_code": "000001.OF", "fund_type": "股票型", "type": "股票型", "invest_type": "增强指数型"})
    assert row["operation_type"] is None
    assert row["source_reported_type"] == "股票型"
    assert row["invest_type"] == "增强指数型"


def test_only_complete_fund_requests_declare_a_replaceable_population():
    def handler(request):
        api = json.loads(request.content)["api_name"]
        if api == "fund_basic":
            return httpx.Response(200, json={"code": 0, "data": {"fields": ["ts_code", "market", "status", "fund_type", "type"], "items": [["001001.OF", "O", "L", "股票型", "契约型开放式"]]}})
        return httpx.Response(200, json={"code": 0, "data": {"fields": ["ts_code", "name", "begin_date"], "items": [["001001.OF", "经理甲", "20200101"]]}})

    source = create_provider("tushare", {"token": "test", "min_interval": 0}, client=client(handler))
    assert source.fetch("fund_profiles", {"market": "O"}).metadata["snapshot_scope"] == {"fund_market": "O", "source_reported_status": "L"}
    assert "snapshot_scope" not in source.fetch("fund_profiles", {"market": "O", "limit": 1}).metadata
    assert source.fetch("fund_managers", {"symbol": "001001.OF"}).metadata["snapshot_scope"] == {"symbol": "001001.OF"}
    assert "snapshot_scope" not in source.fetch("fund_managers", {"symbol": "001001.OF", "limit": 1}).metadata


def test_tushare_fund_holdings_uses_the_selected_report_period():
    requests = []

    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(200, json={"code": 0, "data": {"fields": ["ts_code", "end_date", "ann_date", "symbol"],
                                                               "items": [["001001.OF", "20260331", "20260420", "600000.SH"]]}})

    source = create_provider("tushare", {"token": "test", "min_interval": 0}, client=client(handler))
    result = source.fetch("fund_holdings", {"symbol": "001001.OF", "period_end": "2026-03-31"})
    assert requests[0]["params"]["ts_code"] == "001001.OF"
    assert requests[0]["params"]["period"] == "20260331"
    assert "period_end" not in requests[0]["params"]
    assert result.rows[0]["period_end"] == "2026-03-31"


def test_sec_profile_batch_is_bounded_cached_and_keeps_identity_failures():
    queried = []

    def handler(request):
        queried.append(request.url.path)
        if request.url.path.endswith("company_tickers_exchange.json"):
            return httpx.Response(200, json={"fields": ["cik", "name", "ticker", "exchange"], "data": [[1, "One", "ONE", "NYSE"], [2, "Bad", "BAD", "NYSE"]]})
        if request.url.path.endswith("CIK0000000001.json"):
            return httpx.Response(200, json={"cik": 1, "name": "One", "tickers": ["ONE"], "sic": "6798", "sicDescription": "Real Estate Investment Trusts"})
        if request.url.path.endswith("CIK0000000002.json"):
            return httpx.Response(200, json={"cik": 2, "name": "Changed", "tickers": ["OTHER"]})
        return httpx.Response(200, json={"hits": {"hits": []}})

    source = create_provider("sec", {"min_interval": 0}, client=client(handler))
    result = source.fetch("company_profiles", {"symbols": ["ONE.US", "BAD.US"]})
    assert [row["symbol"] for row in result.rows] == ["ONE.US"]
    assert result.rows[0]["observed_at"]
    assert result.metadata["failed_symbols"] == [{"symbol": "BAD.US", "category": "identity"}]
    assert result.metadata["partial"] is True
    assert sum(path.endswith("company_tickers_exchange.json") for path in queried) == 1
    with pytest.raises(SourceError) as error:
        source.fetch("company_profiles", {"symbols": ["ONE.US"] * 26})
    assert error.value.category == "input"


@pytest.mark.parametrize(("ticker", "hint", "catalog_calls"), [("ONE", "1", 0), ("TWO", "1", 1), ("TWO", "9", 1)])
def test_sec_archived_locator_is_reused_and_revalidated_before_discovery(ticker, hint, catalog_calls):
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path.endswith("company_tickers_exchange.json"):
            return httpx.Response(200, json={"fields": ["cik", "name", "ticker", "exchange"], "data": [[1, "One", "ONE", "NYSE"], [2, "Two", "TWO", "NYSE"]]})
        if request.url.path.endswith("CIK0000000009.json"):
            return httpx.Response(404)
        cik = 1 if request.url.path.endswith("CIK0000000001.json") else 2
        return httpx.Response(200, json={"cik": cik, "name": "Issuer", "tickers": ["ONE" if cik == 1 else "TWO"]})

    source = create_provider("sec", {"min_interval": 0, "cik_hints": {ticker: hint}}, client=client(handler))
    result = source.fetch("company_profiles", {"symbol": ticker + ".US"})
    assert result.rows[0]["tickers"] == [ticker]
    assert sum(path.endswith("company_tickers_exchange.json") for path in paths) == catalog_calls


def test_sec_batch_stops_at_the_first_rate_limit_and_preserves_the_retry_delay():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(429, headers={'Retry-After': '90'})

    source = create_provider('sec', {'min_interval': 0, 'retries': 0, 'cik_hints': {'ONE': '1', 'TWO': '2'}}, client=client(handler))
    with pytest.raises(SourceError) as error:
        source.fetch('financials', {'symbols': ['ONE.US', 'TWO.US']})
    assert error.value.category == 'rate_limit'
    assert error.value.retry_after == 90
    assert error.value.details['failed_symbols'] == [{'symbol': 'ONE.US', 'category': 'rate_limit', 'access_stage': '发行人档案'}]
    assert error.value.details['deferred_symbols'] == ['TWO.US']
    assert paths == ['/submissions/CIK0000000001.json']


def test_csi_snapshot_date_is_not_individual_constituent_effective_date():
    rows = [{
        "日期Date": "20261204", "指数代码 Index Code": "000300", "指数名称 Index Name": "沪深300",
        "成份券代码Constituent Code": f"{index:06d}", "成份券名称Constituent Name": "示例证券",
        "交易所Exchange": "深圳证券交易所",
    } for index in range(1, 301)]
    result = normalize_csi_constituents(rows, "000300", requested_date="2026-12-04")
    assert len(result) == 300
    assert result[0]["symbol"] == "000300.SH"
    assert result[0]["constituent_symbol"] == "000001.SZ"
    assert result[0]["snapshot_date"] == "2026-12-04"
    assert result[0]["membership_start_date"] is None
    with pytest.raises(SourceError) as old_date:
        normalize_csi_constituents(rows, "000300", requested_date="2026-11-30")
    assert old_date.value.category == "date_mismatch"
    with pytest.raises(SourceError) as partial:
        normalize_csi_constituents(rows[:2], "000300")
    assert partial.value.category == "coverage"


def test_csi_constituent_fetch_returns_the_normalized_snapshot(monkeypatch):
    import app.data_providers.pbcio.csi as csi

    frame = pl.DataFrame([{
        "日期Date": "20261204", "指数代码 Index Code": "000300",
        "指数名称 Index Name": "沪深300", "成份券代码Constituent Code": f"{index:06d}",
        "成份券名称Constituent Name": "示例证券", "交易所Exchange": "深圳证券交易所",
    } for index in range(1, 301)])
    monkeypatch.setattr(csi.pl, "read_excel", lambda *_args, **_kwargs: frame)
    source = create_provider(
        "csi", {"min_interval": 0},
        client=client(lambda _request: httpx.Response(200, content=b"workbook")),
    )
    result = source.fetch("index_constituents", {"symbol": "000300.SH"})
    assert result is not None
    assert len(result.rows) == 300
    assert result.rows[0]["snapshot_date"] == "2026-12-04"
    assert result.metadata["snapshot_only"] is True


def test_hsi_daily_preserves_close_only_and_validates_original_identity():
    instrument = normalize_hsi_catalog([{
        "indexCode": "00011.00", "indexName": "Hang Seng Composite Index",
        "indexShortName": "HSCI", "indexType": "PI", "regionId": "hongkong",
    }])[0]
    records = [{"indexCode": "00011.00", "valueHistory": [
        {"date": "2026-12-03", "close": "100.5"},
        {"date": "2026-12-04", "close": "101.2"},
    ]}]
    rows = normalize_hsi_history(records, instrument, start_date="2026-12-04")
    assert len(rows) == 1
    assert rows[0]["symbol"] == "HSCI.HK"
    assert rows[0]["close"] == 101.2
    assert rows[0]["open"] is None
    assert rows[0]["high"] is None
    assert rows[0]["volume"] is None
    assert rows[0]["unit"] == "index_points"
    with pytest.raises(SourceError, match="原指数"):
        normalize_hsi_history([{"indexCode": "00012.00", "valueHistory": []}], instrument)


def test_fund_top_holdings_use_nav_weight_and_explicit_table_units():
    html = '<div>截止至：2026-09-30</div><table><tr><th>序号</th><th>股票代码</th><th>股票名称</th><th>占净值比例</th><th>持股数（万股）</th><th>持仓市值（万元）</th></tr><tr><td>1</td><td>600000</td><td>示例股票</td><td>5.20%</td><td>12.50</td><td>1,234.56</td></tr></table>'
    content = 'var apidata={content:' + json.dumps(html, ensure_ascii=False) + ',arryear:[]};'
    rows = parse_fund_holdings(content, "000001.OF")
    assert len(rows) == 1
    row = rows[0]
    assert row["weight_nav_ratio"] == pytest.approx(0.052)
    assert row["holding_shares"] == 125000
    assert row["market_value"] == 12345600
    assert row["announcement_date"] is None
    assert row["holdings_scope"] == "published_top_equity_holdings"
    assert not parse_fund_holdings(content, "000001.OF", period="2026-06-30")


def test_fund_assets_are_disclosed_yuan_and_tushare_shares_remain_distinct():
    source = create_provider("eastmoney", {"min_interval": 0}, client=client(
        lambda request: httpx.Response(200, text='净资产规模：<span>2.50亿元（截止至：2026-09-30）</span>')
    ))
    row = source.fetch("fund_assets", {"symbol": "000001.OF"}).rows[0]
    assert row["net_asset"] == 250_000_000
    assert row["unit"] == "CNY"
    assert row["asset_data_kind"] == "net_asset_value"
    ts = create_provider("tushare", {"token": "test", "min_interval": 0}, client=client(
        lambda request: httpx.Response(200, json={"code": 0, "data": {
            "fields": ["ts_code", "trade_date", "fd_share"],
            "items": [["510300.SH", "20261204", 1.5]],
        }})
    ))
    shares = ts.fetch("fund_assets", {"symbol": "510300.SH", "limit": 1}).rows[0]
    assert shares["value"] == 15000
    assert shares["unit"] == "shares"
    assert shares["asset_data_kind"] == "fund_shares"


def test_fund_notices_paginate_and_preserve_original_document_identity():
    pages = []

    def handler(request):
        page = int(request.url.params["pageIndex"])
        pages.append(page)
        code = str(request.url.params["fundcode"])
        items = [{"FUNDCODE": code, "TITLE": "示例基金经理公告", "NEWCATEGORY": "4",
                  "PUBLISHDATEDesc": "2026-12-01", "ATTACHTYPE": "0", "ID": f"AN2026120{page}"}]
        return httpx.Response(200, json={"ErrCode": 0, "Data": items, "TotalCount": 2})

    source = create_provider("eastmoney", {"min_interval": 0}, client=client(handler))
    result = source.fetch("fund_filings", {"symbol": "000001.OF", "page_size": 1})
    assert pages == [1, 2]
    assert result.metadata["limited"] is False
    assert result.rows[0]["pdf_url"] == "https://pdf.dfcfw.com/pdf/H2_AN20261201_1.pdf"
    assert result.rows[0]["manager_record_linkage"] == "fund_level_notice_not_person_identity_match"


def test_fund_dividends_are_per_share_and_date_query_is_ex_date():
    captured = []

    def handler(request):
        captured.append(json.loads(request.content)["params"])
        return httpx.Response(200, json={"code": 0, "data": {
            "fields": ["ts_code", "ann_date", "ex_date", "pay_date", "div_cash", "div_proc"],
            "items": [["000001.OF", "20261201", "20261204", "20261208", 0.15, "实施"]],
        }})

    source = create_provider("tushare", {"token": "test", "min_interval": 0}, client=client(handler))
    row = source.fetch("fund_dividends", {"symbol": "000001.OF", "date": "2026-12-04", "limit": 1}).rows[0]
    assert captured[0]["ex_date"] == "20261204"
    assert "trade_date" not in captured[0]
    assert row["cash_per_share"] == 0.15
    assert row["cash_unit"] == "yuan/share"
    assert row["cash_currency"] is None
    assert row["ex_date"] == "2026-12-04"
    assert row["distribution_status"] == "实施"


@pytest.mark.parametrize(("offset", "expected_date", "expected_cash"), [(0, "2026-01-02", 0.2), (1, "2026-02-02", 0.3)])
def test_fund_dividend_window_is_filtered_before_the_result_limit(offset, expected_date, expected_cash):
    rows = [
        ["000001.OF", "20190101", "20190102", 0.1],
        ["000001.OF", "20260101", "20260102", 0.2],
        ["000001.OF", "20260201", "20260202", 0.3],
    ]

    def handler(request):
        params = json.loads(request.content)["params"]
        offset, limit = params.get("offset", 0), params.get("limit", 2000)
        return httpx.Response(200, json={"code": 0, "data": {
            "fields": ["ts_code", "ann_date", "ex_date", "div_cash"],
            "items": rows[offset:offset + limit],
        }})

    source = create_provider("tushare", {"token": "test", "min_interval": 0}, client=client(handler))
    result = source.fetch("fund_dividends", {"symbol": "000001.OF", "start_date": "2026-01-01", "end_date": "2026-12-31", "offset": offset, "limit": 1})
    assert len(result.rows) == 1
    assert result.rows[0]["ex_date"] == expected_date
    assert result.rows[0]["cash_per_share"] == expected_cash


def test_tushare_price_limits_preserve_actual_reported_limits():
    source = create_provider("tushare", {"token": "test", "min_interval": 0}, client=client(
        lambda request: httpx.Response(200, json={"code": 0, "data": {
            "fields": ["ts_code", "trade_date", "up_limit", "down_limit", "pre_close"],
            "items": [["000001.SZ", "20261204", 12.31, 10.07, 11.19]],
        }})
    ))
    row = source.fetch("price_limits", {"date": "2026-12-04", "limit": 1}).rows[0]
    assert row["up_limit"] == 12.31
    assert row["down_limit"] == 10.07
    assert row["price_basis"] == "raw"
    assert row["limit_basis"] == "source_reported_exchange_limit"


def test_ifind_date_parameters_must_not_silently_use_latest():
    payload = {"answer": "|证券代码|日期|到期收益率（单位：%）|\\n|---|---|---|\\n|019827.SH|20261204|1.5|",
               "indicators_params": {"到期收益率": {"交易日期": "最新"}}}
    with pytest.raises(SourceError) as error:
        normalize_ifind_table(payload, "bond_valuation", {"symbol": "019827.SH", "date": "2026-12-04"})
    assert error.value.category == "date_contract"
    payload["indicators_params"] = {"到期收益率": {"交易日期": "20261204"}}
    row = normalize_ifind_table(payload, "bond_valuation", {"symbol": "019827.SH", "date": "2026-12-04"})[0]
    assert row["value"] == 0.015
    assert row["unit"] == "ratio"
    with pytest.raises(SourceError) as wrong_security:
        normalize_ifind_table(payload, "bond_valuation", {"symbol": "019828.SH", "date": "2026-12-04"})
    assert wrong_security.value.category == "identity"


def test_ifind_protocol_accepts_sse_without_logging_private_headers():
    body = 'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2024-11-05"}}\n\n'
    assert parse_mcp_response(body)["result"]["protocolVersion"] == "2024-11-05"
    with pytest.raises(SourceError):
        parse_mcp_response('{"error":{"message":"private response text"}}')


def test_ifind_business_quota_is_not_misreported_as_http_or_tool_success():
    payload = {"content": [{"type": "text", "text": json.dumps({
        "code": 1, "msg": "success", "data": {"answer": "当前账户MCP请求用量已耗尽"},
    }, ensure_ascii=False)}]}
    with pytest.raises(SourceError) as error:
        unwrap_ifind_result(payload)
    assert error.value.category == "quota"


def test_tickflow_us_date_uses_new_york_and_no_a_share_quantity_multiplier():
    data = {"timestamp": [1796360400000], "open": [10], "high": [11], "low": [9],
            "close": [10.5], "volume": [12345], "amount": [0]}
    row = normalize_tickflow_daily(data, "EXAMPLE.US")[0]
    assert row["date"] == "2026-12-04"
    assert row["source_volume"] == 12345
    assert row["volume"] is None
    assert row["amount"] is None
    assert row["currency"] == "USD"
    assert row["price_basis"] == "raw"


def test_tickflow_batches_separately_by_local_market_date_and_reports_omissions():
    requested = [f"TEST{index}.US" for index in range(6)] + ["00001.HK", "00002.HK"]
    missing = requested[2]
    venue_start = {"US": 1796360400000, "HK": 1796313600000}
    requests = []

    def handler(request):
        params = request.url.params
        symbols = (params.get("symbols") or params["symbol"]).split(",")
        market = symbols[0].split(".")[-1]
        assert 1 <= len(symbols) <= 5 and all(symbol.endswith("." + market) for symbol in symbols)
        assert int(params["start_time"]) == venue_start[market]
        assert int(params["end_time"]) == venue_start[market] + 86400000 - 1
        assert params["adjust"] == "forward"
        bars = {"timestamp": [venue_start[market]], "open": [10], "high": [11], "low": [9], "close": [10.5]}
        requests.append((request.url.path, symbols))
        response = bars if len(symbols) == 1 else {symbol: bars for symbol in symbols if symbol != missing}
        return httpx.Response(200, json={"data": response})

    source = create_provider("tickflow_free", {"min_interval": 0}, client=client(handler))
    result = source.fetch("daily", {"symbols": requested, "date": "2026-12-04", "adjustment": "forward"})

    assert requests == [
        ("/v1/klines/batch", requested[:5]),
        ("/v1/klines", requested[5:6]),
        ("/v1/klines/batch", requested[6:]),
    ]
    assert {row["symbol"] for row in result.rows} == set(requested) - {missing}
    assert {row["date"] for row in result.rows} == {"2026-12-04"}
    assert {row["price_basis"] for row in result.rows} == {"forward_adjusted"}
    assert result.metadata["upstream_requests"] == 3
    assert (result.metadata["returned_symbols"], result.metadata["requested_symbols"]) == (7, 8)
    assert result.metadata["latest_trade_dates"] == {"US": "2026-12-04", "HK": "2026-12-04"}
    assert result.metadata["partial"]
    assert result.metadata["failed_symbols"] == [{"symbol": missing, "category": "no_data", "message": "来源未返回这个标的"}]


def test_tickflow_unrequested_batch_symbol_is_a_source_error():
    source = create_provider(
        "tickflow_free", {"min_interval": 0},
        client=client(lambda _request: httpx.Response(200, json={"data": {"OTHER.US": {}}})),
    )
    with pytest.raises(SourceError) as error:
        source.fetch("daily", {"symbols": ["ONE.US", "TWO.US"]})
    assert error.value.category == "identity"


def test_tickflow_batch_surfaces_rate_limit_and_retry_time():
    source = create_provider(
        "tickflow_free", {"min_interval": 0, "retries": 0},
        client=client(lambda _request: httpx.Response(429, headers={"Retry-After": "60"})),
    )
    with pytest.raises(SourceError) as error:
        source.fetch("daily", {"symbols": ["ONE.US", "TWO.US"]})
    assert error.value.category == "rate_limit"
    assert error.value.retry_after == 60


def test_official_directory_excludes_nonordinary_and_keeps_adr_reit():
    text = "\n".join((
        "Symbol|Security Name|Test Issue|ETF",
        "ABC|Example Inc. Common Stock|N|N",
        "ADR|Example plc American Depositary Shares|N|N",
        "RIT|Example Real Estate Investment Trust Common Shares|N|N",
        "ABCW|Example Warrants|N|N",
        "ABCP|Example Preferred Shares|N|N",
        "ZZZ|Example Common Stock|Y|N",
        "ETF|Example ETF|N|Y",
        "File Creation Time: 1204202621:32|||",
    ))
    rows, stamp = parse_directory(text, "nasdaqlisted")
    assert [(row["symbol"], row["type"]) for row in rows] == [
        ("ABC.US", "common"), ("ADR.US", "adr"), ("RIT.US", "reit"),
    ]
    assert stamp == "1204202621:32"
    assert rows[0]["exchange"] == "NASDAQ"


def test_conflicting_preferred_and_ordinary_source_name_is_not_silently_excluded():
    content = 'Symbol|Security Name|Test Issue|ETF\nEXAMPLE|Example Pfd 3 Ordinary Shares|N|N\n'
    rows, _ = parse_directory(content, "nasdaqlisted")
    assert len(rows) == 1
    assert rows[0]["type"] == "unclassified"
    assert rows[0]["classification_status"] == "source_name_conflict_requires_verification"


def test_nasdaq_texas_stock_exchange_code_uses_official_definition_and_preserves_raw_code():
    content = (
        "ACT Symbol|Security Name|Exchange|Test Issue|ETF\n"
        "EXAMPLE|Example Common Stock|F|N|N\n"
        "UNKNOWN|Unknown Common Stock|X|N|N\n"
    )
    rows, _ = parse_directory(content, "otherlisted")
    assert rows[0]["exchange"] == "Texas Stock Exchange"
    assert rows[0]["exchange_code"] == "F"
    assert "DTN2026-10" in rows[0]["exchange_definition_source"]
    assert rows[1]["exchange"] == "X"
    assert rows[1]["exchange_code"] == "X"


def test_official_preferred_symbology_and_explicit_structured_income_are_not_common_stocks():
    content = 'ACT Symbol|Security Name|Test Issue|ETF\nEX$A|Example Depositary Shares|N|N\nSTR|Synthetic Fixed-Income STRATS Trust|N|N\nABC|Example Common Stock|N|N\n'
    rows, _ = parse_directory(content, 'otherlisted')
    assert [row['symbol'] for row in rows] == ['ABC.US']
    nasdaq = 'Symbol|Security Name|Test Issue|ETF\nABCDP|Example Inc. Depositary Shares|N|N\n'
    assert parse_directory(nasdaq, 'nasdaqlisted')[0] == []


def test_nasdaq_trading_status_reports_halt_and_explicit_not_reported_state():
    rss = '''<rss xmlns:n="http://www.nasdaqtrader.com/"><channel><title>NASDAQTrader.com</title>
    <description>NASDAQ Trade Halts</description><n:numItems>1</n:numItems><item>
    <n:IssueSymbol>EXAMPLE</n:IssueSymbol><n:IssueName>Example ordinary shares</n:IssueName>
    <n:HaltDate>02/22/2019</n:HaltDate><n:HaltTime>16:02:01</n:HaltTime><n:ReasonCode>T12</n:ReasonCode>
    <n:ResumptionDate></n:ResumptionDate></item></channel></rss>'''
    source = create_provider('nasdaq', {'min_interval': 0}, client=client(lambda request: httpx.Response(200, text=rss)))
    result = source.fetch('trading_status', {'symbols': ['EXAMPLE.US', 'OTHER.US']})
    assert result.rows[0]['halted'] is True
    assert result.rows[0]['halt_start_date'] == '2019-02-22'
    assert result.rows[1]['halted'] is False
    assert result.rows[1]['status'] == 'not_reported_halted'
    assert result.rows[1]['resumption_date'] is None
    assert result.rows[1]['observed_at']


def test_official_nasdaq_history_parses_currency_and_leaves_adjustment_unverified():
    row=normalize_nasdaq_history([{'date':'12/04/2026','open':'$10.00','high':'$11.00','low':'$9.00','close':'$10.50','volume':'1,234'}],'EXAMPLE.US')[0]
    assert row['close']==10.5
    assert row['volume']==1234
    assert row['date']=='2026-12-04'
    assert row['price_basis']=='source_adjustment_basis_unverified'
    assert row['currency']=='USD'


def test_sina_retains_verified_lof_rows_when_advertised_count_contains_unreturned_entries():
    def handler(request):
        if request.url.path.endswith("getHQNodeStockCount"):
            return httpx.Response(200, json="2")
        records = [{"symbol": "sz161725", "name": "原目录名称"}] if request.url.params["page"] == "1" else []
        return httpx.Response(200, json=records)
    source = create_provider("sina", {"min_interval": 0}, client=client(handler))
    result = source.fetch("catalog")
    assert result.rows[0]["symbol"] == "161725.SZ"
    assert result.rows[0]["operation_type"] == "LOF"
    assert result.metadata["partial"] is True
    assert result.metadata["unreturned_advertised_records"] == 1


def test_fred_index_daily_rejects_monthly_data_and_never_fills_four_prices():
    def handler(request):
        if request.url.path.endswith('/series'):
            return httpx.Response(200, json={'seriess': [{'id': 'INDEXTEST', 'title': 'Original Index',
                                                         'units': 'Index', 'frequency_short': 'D'}]})
        return httpx.Response(200, json={'observations': [{'date': '2026-12-04', 'value': '120.5'}]})
    source = create_provider('fred', {'api_key': 'test-only', 'min_interval': 0}, client=client(handler))
    row = source.fetch('daily', {'symbol': 'INDEXTEST'}).rows[0]
    assert row['close'] == 120.5
    assert row['unit'] == 'index_points'
    assert row['open'] is None
    assert row['price_basis']=='index_return_basis_unverified'
    monthly = create_provider('fred', {'api_key': 'test-only', 'min_interval': 0}, client=client(
        lambda request: httpx.Response(200, json={'seriess': [{'id': 'INDEXTEST', 'units': 'Index', 'frequency_short': 'M'}]})
    ))
    with pytest.raises(SourceError) as error:
        monthly.fetch('daily', {'symbol': 'INDEXTEST'})
    assert error.value.category == 'frequency'


def test_hxc_fred_mapping_keeps_original_index_identifier_and_canonical_symbol():
    requested = []
    def handler(request):
        requested.append(request.url.params.get('series_id'))
        if request.url.path.endswith('/series'):
            return httpx.Response(200, json={'seriess': [{'id':'NASDAQHXC','title':'NASDAQ Golden Dragon China Index','units':'Index','frequency_short':'D'}]})
        return httpx.Response(200, json={'observations': [{'date':'2026-12-04','value':'120.5'}]})
    source = create_provider('fred', {'api_key':'test-only','min_interval':0}, client=client(handler))
    row = source.fetch('daily', {'symbol':'HXC.US'}).rows[0]
    assert set(requested) == {'NASDAQHXC'}
    assert row['symbol'] == 'HXC.US'
    assert row['native_symbol'] == 'NASDAQHXC'
    assert row['price_basis'] == 'price_index'


def test_tushare_pagination_reads_more_than_first_page():
    offsets = []

    def handler(request):
        body = json.loads(request.content)
        offset = body["params"]["offset"]
        offsets.append(offset)
        items = [["A", 1], ["B", 2]] if offset == 0 else [["C", 3]]
        return httpx.Response(200, json={"code": 0, "data": {"fields": ["code", "value"], "items": items}})

    source = create_provider("tushare", {"token": "test-only", "min_interval": 0}, client=client(handler))
    rows = source.call("sample", {}, page_size=2)
    assert [row["code"] for row in rows] == ["A", "B", "C"]
    assert offsets == [0, 2]


def test_tushare_repeated_page_is_explicit_failure():
    payload = {"code": 0, "data": {"fields": ["code"], "items": [["A"]]}}
    source = create_provider("tushare", {"token": "test-only", "min_interval": 0}, client=client(
        lambda request: httpx.Response(200, json=payload)
    ))
    with pytest.raises(SourceError) as error:
        source.call("sample", {}, page_size=1)
    assert error.value.category == "pagination"


def test_permission_failure_never_echoes_source_secret():
    private = "secret-value-never-log"
    source = create_provider("tushare", {"token": private, "min_interval": 0}, client=client(
        lambda request: httpx.Response(200, json={"code": 40203, "msg": "无权限 " + private})
    ))
    with pytest.raises(SourceError) as error:
        source.fetch("fund_profiles", {"market": "O", "limit": 1})
    assert error.value.category == "permission"
    assert private not in str(error.value)


def test_empty_fund_result_is_not_an_exception():
    source = create_provider("tushare", {"token": "test-only", "min_interval": 0}, client=client(
        lambda request: httpx.Response(200, json={"code": 0, "data": {"fields": ["ts_code"], "items": []}})
    ))
    assert source.fetch("fund_profiles", {"market": "O"}).rows == []


def test_tushare_units_are_asset_specific():
    raw = {"ts_code": "000300.SH", "trade_date": "20261204", "vol": 12, "amount": 3, "close": 4}
    index = normalize_daily(raw, asset_type="index")
    future = normalize_daily(raw, asset_type="future")
    industry = normalize_daily(raw, asset_type="index", api_name="sw_daily")
    assert index["volume"] == 1200
    assert index["amount"] == 3000
    assert future["volume"] == 12
    assert future["amount"] == 30000
    assert future["volume_unit"] == "contracts"
    assert industry["volume"] == 120000
    assert industry["amount"] == 30000
    assert index["date"] == "2026-12-04"


def test_tushare_index_batch_uses_single_security_queries_and_keeps_partial_success():
    queried=[]
    def handler(request):
        code=json.loads(request.content)['params']['ts_code']
        queried.append(code)
        if code=='BAD.SH':
            return httpx.Response(200,json={'code':40203,'msg':'no permission'})
        return httpx.Response(200,json={'code':0,'data':{'fields':['ts_code','trade_date','close'],'items':[[code,'20261204',100]]}})
    source=create_provider('tushare',{'token':'test-only','min_interval':0},client=client(handler))
    result=source.fetch('daily',{'symbols':['GOOD.SH','BAD.SH'],'asset_type':'index'})
    assert queried==['GOOD.SH','BAD.SH']
    assert result.rows[0]['symbol']=='GOOD.SH'
    assert result.metadata['partial'] is True
    assert result.metadata['failed_symbols'][0]['symbol']=='BAD.SH'


def test_sina_us_history_is_explicit_raw_and_filters_requested_window():
    records=[{'d':'2026-12-03','o':'100','h':'110','l':'90','c':'105','v':'1234','a':'130000'},
             {'d':'2026-12-04','o':'10','h':'11','l':'9','c':'10.5','v':'2345','a':'25000'}]
    rows=normalize_sina_us_history(records,'EXAMPLE.US',start_date='2026-12-04')
    assert len(rows)==1
    assert rows[0]['close']==10.5
    assert rows[0]['volume']==2345
    assert rows[0]['source_amount']==25000
    assert rows[0]['amount'] is None
    assert rows[0]['currency']=='USD'
    assert rows[0]['price_basis']=='raw'


def test_fund_manager_retains_announcement_and_effective_dates():
    payload = {"code": 0, "data": {
        "fields": ["ts_code", "name", "ann_date", "begin_date", "end_date"],
        "items": [["000001.OF", "示例经理", "20260106", "20260105", " "]],
    }}
    source = create_provider("tushare", {"token": "test-only", "min_interval": 0}, client=client(
        lambda request: httpx.Response(200, json=payload)
    ))
    result = source.fetch("fund_managers", {"symbol": "000001.OF", "limit": 1})
    assert result.rows[0]["date"] == "2026-01-06"
    assert result.rows[0]["begin_date"] == "2026-01-05"
    assert result.rows[0]["end_date"] is None


def test_sec_periods_revisions_and_currencies_remain_separate():
    facts = {"cik": 123, "entityName": "Test", "facts": {"us-gaap": {
        "Assets": {"units": {"USD": [
            {"end": "2025-12-31", "val": 100, "filed": "2026-02-01", "form": "10-K", "accn": "a"},
            {"end": "2025-12-31", "val": 110, "filed": "2026-03-01", "form": "10-K/A", "accn": "b"},
        ]}},
        "Revenues": {"units": {"USD": [
            {"start": "2025-01-01", "end": "2025-12-31", "val": 50, "filed": "2026-02-01", "form": "10-K", "accn": "a"},
        ]}},
    }}}
    rows = normalize_companyfacts(facts, "EXAMPLE.US")
    assets = [row for row in rows if row["table"] == "balance_sheet"]
    assert [row["total_assets"] for row in assets] == [100, 110]
    assert len({row["record_id"] for row in rows}) == 3
    historical = normalize_companyfacts(facts, "EXAMPLE.US", as_of="2026-02-15")
    assert len([row for row in historical if row["table"] == "balance_sheet"]) == 1


def test_sec_same_filing_quarter_and_ytd_do_not_merge():
    facts = {"cik": 123, "facts": {"us-gaap": {
        "Revenues": {"units": {"USD": [
            {"start": "2025-01-01", "end": "2025-09-30", "val": 90, "filed": "2025-11-01", "form": "10-Q", "accn": "a"},
            {"start": "2025-07-01", "end": "2025-09-30", "val": 35, "filed": "2025-11-01", "form": "10-Q", "accn": "a"},
        ]}},
    }}}
    rows = normalize_companyfacts(facts, "EXAMPLE.US")
    assert len(rows) == 2
    assert {row["period_start"] for row in rows} == {"2025-01-01", "2025-07-01"}


def test_sec_latest_share_count_does_not_hide_missing_annual_three_statements():
    def observation(table, end, accession="old", currency="TWD", **fields):
        return {"table": table, "period_end": end, "accession": accession, "currency": currency, **fields}

    rows = [
        observation("income", "2024-12-31", revenue=100),
        observation("balance_sheet", "2024-12-31", total_assets=200),
        observation("cash_flow", "2024-12-31", net_operating_cash_flow=0),
        observation("shares", "2025-12-31", "new", None, total_shares=20),
    ]
    submissions = {"cik": "0000000123", "filings": {"recent": {
        "form": ["20-F"], "filingDate": ["2026-04-16"], "reportDate": ["2025-12-31"],
        "accessionNumber": ["0000000123-26-000001"], "primaryDocument": ["annual.htm"],
    }}}
    metadata = financial_statement_coverage(rows, submissions)
    assert metadata["structured_through"] == "2024-12-31"
    assert metadata["latest_annual_filing_period"] == "2025-12-31"
    assert set(metadata["financial_gap"]["missing_tables"]) == {"income", "balance_sheet", "cash_flow"}
    assert metadata["latest_annual_filing_url"].endswith("/123/000000012326000001/annual.htm")
    assert financial_statement_coverage(rows, submissions, as_of="2026-04-15")["latest_annual_filing_period"] is None
    rows += [observation(table, "2025-12-31", "new", **{field: 0}) for table, field in (
        ("income", "revenue"), ("balance_sheet", "total_assets"), ("cash_flow", "net_operating_cash_flow"),
    )]
    complete = financial_statement_coverage(rows, submissions)
    assert complete["structured_through"] == "2025-12-31"
    assert complete["financial_gap"] is None


def test_sec_statement_coverage_never_combines_different_filings_or_currencies():
    rows = [
        {"table": "income", "period_end": "2025-12-31", "currency": "TWD", "accession": "a", "revenue": 1},
        {"table": "balance_sheet", "period_end": "2025-12-31", "currency": "TWD", "accession": "a", "total_assets": 1},
        {"table": "cash_flow", "period_end": "2025-12-31", "currency": "USD", "accession": "a", "net_operating_cash_flow": 1},
    ]
    assert financial_statement_coverage(rows, {})["structured_through"] is None
    rows[-1].update(currency="TWD", accession="b")
    assert financial_statement_coverage(rows, {})["structured_through"] is None


def test_yahoo_bar_uses_exchange_date_and_explicit_adjustment():
    # Midnight UTC is still the previous New York calendar day.
    payload = {"chart": {"result": [{
        "meta": {"exchangeTimezoneName": "America/New_York", "currency": "USD"},
        "timestamp": [1764892800],
        "indicators": {
            "quote": [{"open": [10], "high": [12], "low": [9], "close": [11], "volume": [100]}],
            "adjclose": [{"adjclose": [5.5]}],
        },
    }]}}
    row = normalize_yahoo(payload, "EXAMPLE.US", price_basis="adjusted")[0]
    assert row["date"] == "2025-12-04"
    assert row["open"] == 5
    assert row["close"] == 5.5
    assert row["split_adjusted_close"] == 11
    assert row["price_basis"] == "split_dividend_adjusted"
    assert row["volume"] == 100


def test_yahoo_batch_keeps_success_with_failed_symbol_metadata():
    def handler(request):
        if "BAD" in str(request.url):
            return httpx.Response(404)
        return httpx.Response(200, json={"chart": {"result": [{
            "meta": {"exchangeTimezoneName": "America/New_York", "currency": "USD"},
            "timestamp": [1796389200],
            "indicators": {"quote": [{"open": [10], "high": [11], "low": [9], "close": [10], "volume": [5]}]},
        }]}})
    source = create_provider("yahoo", {"min_interval": 0, "retries": 0}, client=client(handler))
    result = source.fetch("daily", {"symbols": ["GOOD.US", "BAD.US"], "start_date": "2026-12-01", "end_date": "2026-12-05"})
    assert len(result.rows) == 1
    assert result.rows[0]["symbol"] == "GOOD.US"
    assert result.metadata["partial"] is True
    assert result.metadata["failed_symbols"][0]["symbol"] == "BAD.US"


def test_yahoo_ignores_conflicting_caret_override_and_keeps_declared_mapping():
    requested = []

    def handler(request):
        requested.append(str(request.url))
        native = unquote(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, json={"chart": {"result": [{
            "meta": {"symbol": native, "exchangeTimezoneName": "Asia/Hong_Kong", "currency": "HKD"},
            "timestamp": [1796389200],
            "indicators": {"quote": [{"open": [10], "high": [11], "low": [9], "close": [10], "volume": [5]}]},
        }]}})

    source = create_provider("yahoo", {"min_interval": 0, "retries": 0}, client=client(handler))
    result = source.fetch("daily", {
        "symbol": "HSTECH.HK",
        "native_symbols": {"HSTECH.HK": "^HSTECH"},
        "start_date": "2026-12-01", "end_date": "2026-12-05",
    })
    assert "/chart/HSTECH.HK" in requested[-1]
    assert "%5EHSTECH" not in requested[-1]
    assert result.metadata["failed_symbols"] == []
    assert result.rows[0]["symbol"] == "HSTECH.HK"
    # 与声明映射一致的 ^ 覆盖不受影响：HSI.HK 仍请求 ^HSI
    source.fetch("daily", {
        "symbol": "HSI.HK",
        "native_symbols": {"HSI.HK": "^HSI"},
        "start_date": "2026-12-01", "end_date": "2026-12-05",
    })
    assert "%5EHSI" in requested[-1]
    assert source.fetch("daily", {
        "symbol": "HSI.HK", "start_date": "2026-12-01", "end_date": "2026-12-05",
    }).metadata["failed_symbols"] == []


def test_chinabond_curves_use_ratio_and_keep_date_tenor_identity():
    html = """<table><tr><th>2026-12-04(%)</th><th>1年</th><th>3年</th></tr>
    <tr><td>中债国债收益率曲线</td><td>1.1552</td><td>1.1851</td></tr>
    <tr><td>中债中短期票据收益率曲线(AAA)</td><td>1.4504</td><td>1.6221</td></tr></table>"""
    rows = parse_chinabond_table(html)
    values = {(row["symbol"], row["term_years"]): row["value"] for row in rows}
    assert values[("MTN_AAA.CN", 3)] == pytest.approx(0.016221)
    assert (values[("MTN_AAA.CN", 3)] - values[("CGB.CN", 3)]) * 10000 == pytest.approx(43.70)
    assert all(row["unit"] == "ratio" for row in rows)
    assert len({row["record_id"] for row in rows}) == 4


def test_treasury_yield_ratio_not_percentage_or_price_return():
    xml = """<feed xmlns:m="m" xmlns:d="d"><entry><m:properties>
    <d:NEW_DATE>2026-12-04T00:00:00</d:NEW_DATE><d:BC_10YEAR>4.50</d:BC_10YEAR>
    </m:properties></entry></feed>"""
    row = parse_treasury_xml(xml)[0]
    assert row["symbol"] == "UST.US"
    assert row["value"] == 0.045
    assert row["unit"] == "ratio"
    assert row["term_years"] == 10


def test_treasury_preserves_published_one_and_a_half_month_tenor_and_prior_absence():
    xml = """<feed xmlns:m="m" xmlns:d="d">
    <entry><m:properties>
      <d:NEW_DATE>2025-02-14T00:00:00</d:NEW_DATE>
      <d:BC_1MONTH>4.30</d:BC_1MONTH><d:BC_1_5MONTH m:null="true"/>
    </m:properties></entry>
    <entry><m:properties>
      <d:NEW_DATE>2025-02-18T00:00:00</d:NEW_DATE>
      <d:BC_1MONTH>4.30</d:BC_1MONTH><d:BC_1_5MONTH>4.25</d:BC_1_5MONTH>
    </m:properties></entry></feed>"""
    source = create_provider("treasury", {"min_interval": 0}, client=client(lambda request: httpx.Response(200, text=xml)))
    catalog = source.fetch("catalog").rows[0]
    assert 0.125 in catalog["available_terms_years"]
    curve = source.fetch("yield_curve", {"start_date": "2025-02-14", "end_date": "2025-02-18"}).rows
    selected = [row for row in curve if row["term_years"] == 0.125]
    assert len(selected) == 1
    assert {
        field: selected[0][field]
        for field in ("date", "tenor", "value", "raw_value_percent", "record_id")
    } == {
        "date": "2025-02-18", "tenor": "1.5M", "value": 0.0425, "raw_value_percent": 4.25,
        "record_id": "UST.US|2025-02-18|0.125",
    }
    assert sum(row["tenor"] == "1M" for row in curve) == 2


def test_treasury_uses_official_monthly_feed_for_one_month_and_keeps_wider_history():
    xml = """<feed xmlns:m="m" xmlns:d="d"><entry><m:properties>
    <d:NEW_DATE>2026-12-03T00:00:00</d:NEW_DATE><d:BC_10YEAR>4.50</d:BC_10YEAR>
    </m:properties></entry></feed>"""
    requested = []

    def respond(request):
        requested.append(dict(request.url.params))
        return httpx.Response(200, text=xml)

    provider = create_provider("treasury", {"min_interval": 0}, client=client(respond))
    day = provider.fetch("yield_curve", {"symbol": "UST.US", "date": "2026-12-03"}).rows
    period = provider.fetch("yield_curve", {
        "symbol": "UST.US", "start_date": "2026-11-26", "end_date": "2026-12-03",
    }).rows
    assert requested == [
        {"data": "daily_treasury_yield_curve", "field_tdr_date_value_month": "202612"},
        {"data": "daily_treasury_yield_curve", "field_tdr_date_value": "2026"},
    ]
    assert len(day) == 1 and day == period
    assert (day[0]["date"], day[0]["term_years"], day[0]["value"], day[0]["curve_provider"]) == (
        "2026-12-03", 10, .045, "US Treasury",
    )


def test_curve_request_rejects_wrong_returned_observation_date():
    html = "<table><tr><th>2026-12-04(%)</th><th>3年</th></tr><tr><td>中债国债收益率曲线</td><td>1.1851</td></tr></table>"
    provider = create_provider("chinabond", {"min_interval": 0}, client=client(lambda request: httpx.Response(200, text=html)))
    with pytest.raises(SourceError) as error:
        provider.fetch("yield_curve", {"date": "2026-12-03"})
    assert error.value.category == "date_mismatch"


def test_cfets_curve_identity_is_distinct_from_chinabond():
    definitions = curve_catalog([
        {"value": "CYCC021", "cnLabel": "政策性金融债(国开)"},
        {"value": "CYCC82E", "cnLabel": "中短期票据(AA)"},
    ])
    assert definitions[0]["symbol"] == "CFETS_CDB.CN"
    assert definitions[1]["rating"] == "AA"
    row = normalize_curve_history([{
        "newDateValueCN": "2026-12-04", "yearTermStr": "3",
        "maturityYieldStr": "2.25",
    }], definitions[1], "2026-12-04", "2026-12-04")[0]
    assert row["value"] == 0.0225
    assert row["curve_provider"] == "CFETS"
    assert row["unit"] == "ratio"


def test_cfets_history_pages_are_complete_and_preserve_missing_values():
    def handler(request):
        if request.url.path.endswith("ClsYldCurvCurvGO"):
            return httpx.Response(200, json={
                "head": {"rep_code": "200"},
                "records": [{"value": "CYCC021", "cnLabel": "政策性金融债(国开)"}],
            })
        return httpx.Response(200, json={
            "head": {"rep_code": "200"},
            "data": {"pageTotal": 1, "total": 2, "firstBondType": "CYCC021"},
            "records": [
                {"newDateValueCN": "2026-12-04", "yearTermStr": "3", "maturityYieldStr": "1.8"},
                {"newDateValueCN": "2026-12-04", "yearTermStr": "5", "maturityYieldStr": "---"},
            ],
        })
    source = create_provider("chinamoney", {"min_interval": 0}, client=client(handler))
    result = source.fetch("yield_curve", {"symbol": "CFETS_CDB.CN", "date": "2026-12-04"})
    assert len(result.rows) == 1
    assert result.rows[0]["term_years"] == 3


def test_choice_normalizer_keeps_sdk_units_and_term_identity():
    payload = {
        "Codes": ["SERIES"], "Indicators": ["VALUE"], "Dates": ["2026-12-04"],
        "Data": {"SERIES": [[2.25]]},
    }
    row = normalize_choice(payload, "yield_curve", {
        "symbol": "EXAMPLE.CN", "term_years": 3,
    }, {"value": "VALUE"})[0]
    assert row["symbol"] == "EXAMPLE.CN"
    assert row["value"] == 0.0225
    assert row["raw_value_percent"] == 2.25
    assert row["term_years"] == 3


def test_sec_identifier_mirror_is_verified_against_current_official_ticker():
    def handler(request):
        path = request.url.path
        if path.endswith("company_tickers_exchange.json"):
            return httpx.Response(403)
        if path.endswith("ticker_to_cik.json"):
            return httpx.Response(200, json={"EXAMPLE": "0000000123"})
        if path.endswith("ticker_to_company_name.json"):
            return httpx.Response(200, json={"EXAMPLE": "Example Corp"})
        if path.endswith("ticker_to_exchange.json"):
            return httpx.Response(200, json={"EXAMPLE": "Nasdaq"})
        if "/submissions/" in path and path.endswith("CIK0000000123.json"):
            return httpx.Response(200, json={"tickers": ["EXAMPLE"]})
        return httpx.Response(200, json={"cik": 123, "facts": {}})

    provider = create_provider("sec", {"min_interval": 0}, client=client(handler))
    result = provider.fetch("catalog")
    assert result.metadata["mapping_status"] == "archived_locator_requires_official_verification"
    assert result.rows[0]["name"] == "Example Corp"
    assert provider.fetch("financials", {"symbol": "EXAMPLE.US"}).rows == []


def test_sec_explicit_cik_still_checks_current_ticker():
    source = create_provider("sec", {"min_interval": 0}, client=client(
        lambda request: httpx.Response(200, json={"tickers": ["DIFFERENT"]})
    ))
    with pytest.raises(SourceError) as error:
        source.fetch("financials", {"symbol": "EXAMPLE.US", "cik": "123"})
    assert error.value.category == "identity"


def test_bank_gross_interest_is_not_used_as_net_revenue():
    data = {"cik": 123, "facts": {"us-gaap": {
        "InterestAndDividendIncomeOperating": {"units": {"USD": [
            {"start": "2025-01-01", "end": "2025-12-31", "val": 100,
             "filed": "2026-02-01", "form": "10-K", "accn": "a"},
        ]}},
        "RevenuesNetOfInterestExpense": {"units": {"USD": [
            {"start": "2025-01-01", "end": "2025-12-31", "val": 60,
             "filed": "2026-02-01", "form": "10-K", "accn": "a"},
        ]}},
    }}}
    row = normalize_companyfacts(data, "EXAMPLE.US")[0]
    assert row["gross_interest_income"] == 100
    assert row["revenue"] == 60


def test_sec_stale_identifier_never_queries_another_current_issuer():
    def handler(request):
        if "/submissions/" in request.url.path:
            return httpx.Response(200, json={"tickers": ["NEW"]})
        raise AssertionError("An unverified mapping must not query company facts")
    provider = create_provider("sec", {
        "min_interval": 0, "cik_map": {"OLD": "0000000123"},
    }, client=client(handler))
    with pytest.raises(SourceError) as error:
        provider.fetch("financials", {"symbol": "OLD.US"})
    assert error.value.category == "identity"


def test_source_http_error_keeps_credentials_out_of_exception_chain():
    private = "secret-do-not-log"
    def handler(request):
        raise httpx.ConnectError(f"bad URL {request.url}", request=request)
    provider = create_provider("fred", {
        "api_key": private, "retries": 0, "min_interval": 0,
    }, client=client(handler))
    with pytest.raises(SourceError) as error:
        provider.fetch("series", {"symbol": "DCOILWTICO"})
    assert private not in str(error.value)
    assert error.value.__suppress_context__ is True
    assert error.value.__cause__ is None


def test_fund_fine_classification_is_the_published_field_not_inferred_name():
    text = 'var r = [["000001","TEST","示例短债基金","","TEST"],["000002","TEST2","示例产品","债券型-混合二级","TEST2"]];'
    rows = parse_fund_classifications(text)
    assert rows[0]["category"] is None
    assert rows[1]["category"] == "债券型-混合二级"
    assert rows[1]["classification_basis"] == "published_directory_field"


def test_shenwan_daily_prices_keep_unverified_native_quantity_out_of_standard_volume():
    source = create_provider("shenwan", {"min_interval": 0}, client=client(lambda request:
        httpx.Response(200, json={"code": "200", "data": [{
            "swindexcode": "801010", "bargaindate": "2026-12-04",
            "openindex": 100, "maxindex": 110, "minindex": 99, "closeindex": 105,
            "bargainamount": 0.4, "bargainsum": 2.5,
        }]})
    ))
    row = source.fetch("daily", {
        "symbol": "801010.SI", "start_date": "2026-01-01", "end_date": "2026-12-04",
    }).rows[0]
    assert row["close"] == 105
    assert row["volume"] is None
    assert row["source_volume"] == 0.4
    assert row["price_basis"] == "price_index"


def test_yahoo_first_trade_metadata_is_reported_as_vendor_identity():
    source = create_provider("yahoo", {"min_interval": 0}, client=client(lambda request:
        httpx.Response(200, json={"chart": {"result": [{
            "meta": {"symbol": "TEST", "firstTradeDate": 1764892800, "exchangeTimezoneName": "America/New_York"},
            "timestamp": [1764892800],
            "indicators": {"quote": [{"open": [1], "high": [1], "low": [1], "close": [1], "volume": [10]}]},
        }]}})
    ))
    result = source.fetch("daily", {"symbol": "TEST.US", "start_date": "2025-12-01", "end_date": "2025-12-05"})
    metadata = result.metadata["symbol_metadata"]["TEST.US"]
    assert metadata["first_trade_date"] == "2025-12-04"
    assert "not independently verified IPO" in metadata["first_trade_date_semantics"]
    assert result.rows[0]["price_basis"] == "split_adjusted"
    assert result.rows[0]["raw_quote_ohlc"]["close"] == 1


def test_fund_source_future_found_date_is_preserved_but_never_marked_effective():
    row = normalize_fund({
        "ts_code": "000001.OF", "found_date": "20270101", "status": "L",
    }, as_of="2026-12-06")
    assert row["inception_date"] == "2027-01-01"
    assert row["temporal_status"] == "future_inception_unverified"
    assert row["source_reported_status"] == "L"
