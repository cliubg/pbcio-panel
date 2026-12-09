from types import SimpleNamespace

import pytest

from app.custom.pbcio import assistant_tools
from app.custom.pbcio.service import ResearchService


def test_assistant_source_status_exposes_readiness_without_credential_fields(tmp_path, monkeypatch):
    from app.data_providers import custom

    monkeypatch.setattr(custom, 'list_plugins', lambda: [{
        'name': 'tdxquant', 'display_name': '通达信', 'origin': 'builtin', 'datasets': ['depth5'],
        'available': True, 'can_test': True, 'api_key_masked': 'local-fixture-key',
        'status': 'possible native file details',
    }])
    service = ResearchService(tmp_path)
    monkeypatch.setattr(assistant_tools, '_service', lambda _ctx: service)
    status = assistant_tools.research_status({}, None)
    assert status['native_sources'] == [{
        'name': 'tdxquant', 'display_name': '通达信', 'datasets': ['depth5'],
        'available': True, 'can_test': True,
    }]


def test_futures_basis_requires_its_reference_index_and_publishes_the_matching_input(tmp_path):
    service = ResearchService(tmp_path)
    contract = 'IF2512.CFX'
    first, second, expiry = '2025-12-01', '2025-12-02', '2025-12-19'
    service.store.publish('futures_contracts', 'derivatives', [
        {'symbol': contract, 'list_date': '2025-09-22', 'last_trade_date': expiry},
    ])
    service.store.publish('futures_contracts', 'other_vendor', [
        {'symbol': contract, 'list_date': '2025-09-22', 'last_trade_date': expiry, 'native_symbol': 'IF2512.CFE'},
    ])
    service.store.publish('futures_daily', 'derivatives', [
        {'symbol': contract, 'date': first, 'close': 3980, 'settle': 3992},
        {'symbol': contract, 'date': second, 'close': 0, 'settle': 3989},
    ])
    service.store.publish('daily', 'indices', [
        {'symbol': '000300.SH', 'date': first, 'close': 4000, 'price_basis': 'price_index'},
        {'symbol': '000300.SH', 'date': second, 'close': 4010, 'price_basis': 'price_index'},
        {'symbol': '000905.SH', 'date': first, 'close': 5900, 'price_basis': 'price_index'},
    ])
    with pytest.raises(ValueError, match=r'IF.*000300\.SH'):
        service.basis(contract, '000905.SH', expiry, first, first)
    result = service.basis(contract, '000300.SH', expiry, first, second)
    assert result['generation'] == service.store.manifest()['generation']
    assert len(result['rows']) == 1
    row = result['rows'][0]
    assert (row['date'], row['basis'], row['basis_ratio'], row['remaining_days']) == (first, -20.0, -.005, 18)
    assert (row['spot_source'], row['future_source'], row['settlement']) == ('indices', 'derivatives', 3992)

    matrix = service.futures_matrix('IF', first)
    assert len(matrix['rows']) == 1
    assert matrix['generation'] == result['generation'] and matrix['rows'][0]['basis'] == -20.0
    assert matrix['rows'][0]['spot_date'] == first
    unavailable = service.futures_matrix('IF', second)['rows'][0]
    assert unavailable['settlement'] == 3989 and 'basis' not in unavailable


def test_futures_basis_holds_calculation_until_the_actual_contract_has_an_official_expiry(tmp_path):
    service = ResearchService(tmp_path)
    day = '2025-12-01'
    service.store.publish('futures_daily', 'sample', [{'symbol': 'IH2512.CFX', 'date': day, 'close': 2590}])
    service.store.publish('daily', 'sample', [{'symbol': '000016.SH', 'date': day, 'close': 2600}])
    result = service.basis('IH2512.CFX', '000016.SH', '2025-12-19', day, day)
    assert result['rows'] == [] and '合约' in result['reason']


def test_conflicting_contract_dates_do_not_allow_basis_publication(tmp_path):
    service = ResearchService(tmp_path)
    symbol, day = 'IM2512.CFX', '2025-12-01'
    for source, expiry in (('first', '2025-12-19'), ('second', '2025-12-18')):
        service.store.publish('futures_contracts', source, [
            {'symbol': symbol, 'date': '2025-04-21', 'list_date': '2025-04-21', 'last_trade_date': expiry},
        ])
    service.store.publish('futures_daily', 'first', [{'symbol': symbol, 'date': day, 'close': 7550}])
    service.store.publish('daily', 'first', [{'symbol': '000852.SH', 'date': day, 'close': 7600, 'price_basis': 'price_index'}])
    result = service.basis(symbol, '000852.SH', '2025-12-19', day, day)
    assert not result['rows'] and '冲突' in result['reason']
    row, = service.futures_matrix('IM', day)['rows']
    assert row['symbol'] == symbol and 'basis' not in row and '冲突' in row['status']


def test_catalog_reuses_native_frames_and_rebuilds_after_published_or_native_changes(tmp_path, monkeypatch):
    import polars as pl

    frames = [pl.DataFrame([{'symbol': 'NATIVE.SH', 'name': 'Native old'}])]
    empty = pl.DataFrame()
    repo = SimpleNamespace(get_instruments=lambda: frames[0], get_index_instruments=lambda: empty, get_etf_instruments=lambda: empty)
    service = ResearchService(tmp_path, repo)
    original = pl.DataFrame.to_dicts
    conversions = []

    def convert(frame):
        if frame is frames[0]:
            conversions.append(1)
        return original(frame)

    monkeypatch.setattr(pl.DataFrame, 'to_dicts', convert)
    first = service.catalog(q='NATIVE.SH', asset_type='stock')['items'][0]
    first['name'] = 'Consumer mutation'
    assert service.catalog(q='NATIVE.SH', asset_type='stock')['items'][0]['name'] == 'Native old'
    assert len(conversions) == 1
    frames[0] = frames[0].with_columns(pl.lit('Native new').alias('name'))
    assert service.catalog(q='NATIVE.SH', asset_type='stock')['items'][0]['name'] == 'Native new'
    service.store.publish('catalog', 'sample', [{'symbol': 'PUBLISHED.US', 'name': 'New member', 'market': 'US', 'asset_type': 'stock'}])
    assert service.catalog(q='PUBLISHED.US')['items'][0]['name'] == 'New member'


def test_catalog_filters_keep_facets_identity_priority_and_future_fund_exclusion(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish('catalog', 'sample', [
        {'symbol': 'INDEX.SH', 'name': 'Native index', 'market': 'CN', 'asset_type': 'index', 'category': '行业指数'},
        {'symbol': 'ONE.US', 'native_symbol': 'ONE', 'name': 'Issuer', 'market': 'US', 'asset_type': 'stock', 'exchange': 'NYSE', 'type': 'common'},
        {'symbol': 'FIRST.OF', 'name': 'ONE referenced fund', 'market': 'CN', 'asset_type': 'fund', 'date': '2020-01-01', 'category': 'QDII-股票', 'fund_type': '股票型', 'invest_type': '被动指数型'},
        {'symbol': 'FUTURE.OF', 'name': 'Future', 'market': 'CN', 'asset_type': 'fund', 'date': '2099-01-01', 'invest_type': '增强指数型'},
    ])
    assert service.catalog(q='one', limit=1)['items'][0]['symbol'] == 'ONE.US'
    funds = service.catalog(asset_type='fund', investment='QDII', invest_type='被动指数型')
    assert [row['symbol'] for row in funds['items']] == ['FIRST.OF']
    assert funds['investment_types'] == ['被动指数型']
    assert '股票型' in funds['categories']
    assert service.catalog(asset_type='stock', market='US')['exchanges'] == ['NYSE']
    assert not service.catalog(investment='unsupported')['items']


def test_catalog_finds_native_codes_and_prioritizes_exact_identity(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("catalog", "sample", [
        {"symbol": "ALPHA.US", "native_symbol": "BRK/B", "name": "样本发行人", "market": "US", "asset_type": "stock"},
        {"symbol": "AAA.US", "native_symbol": "AAA", "name": "提到 BRK/B 的其他公司", "market": "US", "asset_type": "stock"},
        {"symbol": "BRK/B.EXTRA.US", "name": "另一条匹配", "market": "US", "asset_type": "stock"},
    ])
    assert service.catalog(q="brk/b", asset_type="stock", limit=1)["items"][0]["symbol"] == "ALPHA.US"


def test_fund_classification_join_keeps_management_and_current_manager(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("fund_profiles", "tushare", [
        {"symbol": "000001.OF", "name": "样本", "management": "真实管理人", "fund_type": "债券型", "invest_type": "成长型", "date": "2020-01-01", "asset_type": "fund"},
        {"symbol": "999999.OF", "name": "尚未成立", "date": "2099-01-01"},
    ])
    service.store.publish("fund_classifications", "eastmoney", [{"symbol": "000001.OF", "category": "债券型-中短债"}])
    service.store.publish("fund_managers", "tushare", [
        {"symbol": "000001.OF", "date": "2020-01-01", "name": "共管甲", "begin_date": "2020-01-01"},
        {"symbol": "000001.OF", "date": "2021-01-01", "name": "共管乙", "begin_date": "2021-01-01"},
        {"symbol": "000001.OF", "date": "2022-01-01", "name": "已离任", "begin_date": "2022-01-01", "end_date": "2023-01-01"},
        {"symbol": "000001.OF", "date": "2025-01-01", "name": "未来任职", "begin_date": "2099-01-01"},
    ])
    result = service.catalog(asset_type="fund", category="债券型-中短债", q="真实管理人")
    assert result["total"] == 1
    row = result["items"][0]
    assert row["management"] == "真实管理人"
    assert row["manager"] == "共管甲、共管乙"
    assert service.catalog(asset_type="fund")["total"] == 1
    assert "成长型" not in service.catalog(asset_type="fund")["categories"]
    assert service.catalog(asset_type="fund", category="成长型")["total"] == 0
    assert row["classification_status"] == "detailed_published"


def test_fund_investment_type_is_a_separate_exact_source_filter(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.store.publish("fund_profiles", "tushare", [
        {"symbol": "001001.OF", "name": "样本甲", "market": "CN", "asset_type": "fund", "date": "2020-01-01", "fund_type": "股票型", "invest_type": "增强指数型"},
        {"symbol": "001002.OF", "name": "名称含指数增强但源报被动", "market": "CN", "asset_type": "fund", "date": "2020-01-01", "fund_type": "股票型", "invest_type": "被动指数型"},
        {"symbol": "001003.OF", "name": "样本丙", "market": "CN", "asset_type": "fund", "date": "2020-01-01", "fund_type": "股票型", "invest_type": "增强型"},
    ])
    result = service.catalog(asset_type="fund", market="CN", category="股票型", invest_type="增强指数型")
    assert [row["symbol"] for row in result["items"]] == ["001001.OF"]
    assert set(result["investment_types"]) == {"增强指数型", "被动指数型", "增强型"}
    assert "增强指数型" not in result["categories"]
    assert result["items"][0]["invest_type_provenance"] == {"source": "tushare", "dataset": "fund_profiles", "field": "invest_type"}
    monkeypatch.setattr(assistant_tools, "_service", lambda ctx: service)
    answer = assistant_tools.research_catalog({"asset_type": "fund", "market": "CN", "category": "股票型", "invest_type": "增强指数型"}, None)
    assert [row["symbol"] for row in answer["items"]] == ["001001.OF"]


def test_explicit_fund_operations_survive_generic_profiles_without_crossing_registration_codes(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("catalog", "tickflow_free", [{"symbol": "510300.SH", "name": "样本ETF", "asset_type": "fund", "operation_type": "ETF", "operation_type_basis": "published ETF directory"}])
    service.store.publish("catalog", "sina", [{"symbol": "161725.SZ", "name": "样本LOF", "asset_type": "fund", "operation_type": "LOF"}])
    service.store.publish("fund_profiles", "tushare", [
        {"symbol": "510300.SH", "name": "场内档案", "date": "2020-01-01", "fund_type": "股票型", "operation_type": "股票型", "operation_type_basis": "legacy asset class field"},
        {"symbol": "510300.OF", "name": "同码另一档案", "date": "2020-01-01", "fund_type": "股票型", "operation_type": "股票型", "operation_type_basis": "legacy asset class field"},
        {"symbol": "161725.SZ", "name": "LOF档案", "date": "2020-01-01", "fund_type": "股票型", "operation_type": "股票型"},
    ])
    assert [row["symbol"] for row in service.catalog(asset_type="fund", operation="ETF")["items"]] == ["510300.SH"]
    assert [row["symbol"] for row in service.catalog(asset_type="fund", operation="LOF")["items"]] == ["161725.SZ"]
    records = {row["symbol"]: row for row in service.catalog(asset_type="fund")["items"]}
    assert records["510300.OF"].get("operation_type") is None
    assert records["510300.SH"]["operation_type_provenance"]["source"] == "tickflow_free"
    assert records["510300.SH"]["operation_type_basis"] == "published ETF directory"
    assert records["510300.OF"].get("operation_type_basis") is None
    assert service.store.rows("fund_profiles", symbol="510300.SH")[0]["operation_type"] == "股票型"


def test_reit_issuer_property_does_not_replace_common_share_form(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("catalog", "nasdaq", [
        {"symbol": "ONE.US", "name": "普通股样本", "market": "US", "asset_type": "stock", "type": "common"},
        {"symbol": "TWO.US", "name": "另一普通股", "market": "US", "asset_type": "stock", "type": "common"},
    ])
    service.store.publish("company_profiles", "sec", [{"symbol": "ONE.US", "sic": "6798", "industry": "Real Estate Investment Trusts", "tickers": ["ONE"], "observed_at": "2026-12-04T12:00:00+00:00"}])
    reits = service.catalog(market="US", asset_type="stock", security_type="reit")
    assert [row["symbol"] for row in reits["items"]] == ["ONE.US"]
    assert reits["items"][0]["type"] == "common"
    assert reits["items"][0]["issuer_type"] == "reit"
    assert reits["items"][0]["issuer_type_provenance"]["source"] == "sec"
    assert service.catalog(market="US", asset_type="stock", security_type="common")["total"] == 2
    assert reits["issuer_classification"]["total"] == 2
    assert reits["issuer_classification"]["classification_available"] == 1
    service.store.publish("company_profiles", "sec", [{"symbol": "TWO.US", "industry": "Real Estate Investment Trusts", "tickers": ["DIFFERENT"]}])
    assert service.catalog(market="US", asset_type="stock", security_type="reit")["total"] == 1


def test_sec_collection_reuses_only_requested_archived_locators_without_saving_them_as_configuration(tmp_path, monkeypatch):
    from app.data_providers.pbcio.base import FetchResult

    service = ResearchService(tmp_path)
    service.store.publish("issuer_reference", "sec", [{"symbol": "ONE.US", "native_symbol": "ONE", "cik": "1"}, {"symbol": "UNRELATED.US", "native_symbol": "UNRELATED", "cik": "2"}])
    service.configure_source("sec", {"user_agent": "test"}, True)
    captured = {}

    def create(_source, config):
        captured.update(config)
        return SimpleNamespace(fetch=lambda *_args: FetchResult([{"symbol": "ONE.US", "tickers": ["ONE"], "cik": "0000000001"}], "sec"))

    monkeypatch.setattr("app.data_providers.pbcio.create_provider", create)
    service.collect({"source": "sec", "dataset": "company_profiles", "params": {"symbols": ["ONE.US", "MISSING.US"]}})
    assert captured["cik_hints"] == {"ONE": "1"}
    assert "cik_hints" not in service.config()["sources"]["sec"]["config"]


def test_sec_batch_publishes_each_issuer_with_its_own_coverage_and_keeps_failed_history(tmp_path, monkeypatch):
    import httpx

    from app.data_providers.pbcio.sec import SecProvider

    service = ResearchService(tmp_path)
    issuers = {1: ('ONE', '2025-12-31'), 2: ('TWO', '2025-09-30'), 3: ('EMPTY', '2025-12-31')}
    service.store.publish('issuer_reference', 'sec', [
        {'symbol': ticker + '.US', 'native_symbol': ticker, 'cik': str(cik)}
        for cik, (ticker, _) in issuers.items()
    ])
    service.store.publish('financials', 'sec', [{
        'symbol': 'EMPTY.US', 'record_id': 'previous', 'date': '2024-12-31', 'period_end': '2024-12-31',
        'table': 'balance_sheet', 'field': 'assets', 'value': 10, 'currency': 'USD',
    }], {'structured_through': '2024-12-31'})
    service.configure_source('sec', {'user_agent': 'synthetic test'}, True)

    def handler(request):
        cik = int(request.url.path.split('CIK')[-1].split('.')[0])
        ticker, period = issuers[cik]
        if request.url.path.startswith('/submissions/'):
            return httpx.Response(200, json={'cik': cik, 'tickers': [ticker], 'filings': {'recent': {
                'form': ['10-K'], 'reportDate': [period], 'filingDate': ['2026-02-01'],
                'accessionNumber': [f'{cik:010d}-26-000001'],
            }}})
        tags = {'Assets': {'units': {'USD': [{
            'end': period, 'filed': '2026-02-01', 'form': '10-K', 'val': cik * 100, 'accn': f'{cik:010d}-26-000001',
        }]}}} if cik != 3 else {}
        return httpx.Response(200, json={'cik': cik, 'facts': {'us-gaap': tags}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr('app.data_providers.pbcio.create_provider',
                        lambda _name, config: SecProvider({**config, 'min_interval': 0}, client=client))
    job = service.submit('sec', 'financials', {'symbols': ['ONE.US', 'TWO.US', 'EMPTY.US']})['job']
    result = service.jobs.run_one(job['id'])
    assert result['status'] == 'partial'
    assert result['result']['rows_received'] == 2
    assert result['result']['metadata']['failed_symbols'] == [{'symbol': 'EMPTY.US', 'category': 'empty'}]
    for symbol, cik, period in [('ONE.US', 1, '2025-12-31'), ('TWO.US', 2, '2025-09-30')]:
        observations = service.observations('financials', symbol, source='sec')
        assert [row['total_assets'] for row in observations['rows']] == [cik * 100]
        assert observations['metadata']['cik'] == f'{cik:010d}'
        assert observations['metadata']['financial_gap']['period_end'] == period
    old = service.observations('financials', 'EMPTY.US', source='sec')
    assert old['metadata']['structured_through'] == '2024-12-31'
    assert [row['record_id'] for row in old['rows']] == ['previous']


def test_sec_rolling_update_uses_filing_dates_and_reuses_the_archive_without_new_filings(tmp_path, monkeypatch):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    import httpx

    from app.data_providers.pbcio.sec import SecProvider

    today = datetime.now(ZoneInfo('America/New_York')).date()
    recent = (today - timedelta(days=1)).isoformat()
    old = (today - timedelta(days=30)).isoformat()
    period = (today - timedelta(days=100)).isoformat()
    symbols = {1: 'NEW', 2: 'OLD'}
    requested_companyfacts = []
    service = ResearchService(tmp_path)
    service.store.publish('issuer_reference', 'sec', [
        {'symbol': name + '.US', 'native_symbol': name, 'cik': str(cik)} for cik, name in symbols.items()
    ])
    service.store.publish('financials', 'sec', [{
        'symbol': 'OLD.US', 'record_id': 'already-published', 'date': period, 'period_end': period,
        'table': 'balance_sheet', 'total_assets': 50, 'currency': 'USD',
    }])
    service.configure_source('sec', {'user_agent': 'synthetic test'}, True)

    def handler(request):
        cik = int(request.url.path.split('CIK')[-1].split('.')[0])
        accession = f'{cik:010d}-26-000001'
        filing = recent if cik == 1 else old
        if request.url.path.startswith('/submissions/'):
            return httpx.Response(200, json={'cik': cik, 'tickers': [symbols[cik]], 'filings': {'recent': {
                'form': ['10-Q'], 'filingDate': [filing], 'reportDate': [period], 'accessionNumber': [accession],
            }}})
        requested_companyfacts.append(cik)
        return httpx.Response(200, json={'cik': cik, 'facts': {'us-gaap': {
            'Assets': {'units': {'USD': [{'end': period, 'filed': filing, 'form': '10-Q', 'val': 100, 'accn': accession}]}},
        }}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr('app.data_providers.pbcio.create_provider',
                        lambda _name, config: SecProvider({**config, 'min_interval': 0}, client=client))
    job = service.submit('sec', 'financials', {'rolling_days': 7, 'symbols': ['NEW.US', 'OLD.US']})['job']
    result = service.jobs.run_one(job['id'])
    assert result['status'] == 'succeeded' and result['result']['rows_received'] == 1
    assert result['result']['metadata']['unchanged_symbols'] == ['OLD.US']
    assert requested_companyfacts == [1]
    rows = service.observations('financials', 'NEW.US', source='sec')['rows']
    assert rows[0]['period_end'] == period and rows[0]['filing_date'] == recent
    generation = service.store.manifest()['generation']
    no_new = service.submit('sec', 'financials', {'rolling_days': 7, 'symbol': 'OLD.US'})['job']
    done = service.jobs.run_one(no_new['id'])
    assert done['status'] == 'skipped' and service.store.manifest()['generation'] == generation
    assert requested_companyfacts == [1]
    previous = service.observations('financials', 'OLD.US', source='sec')['rows']
    assert [row['record_id'] for row in previous] == ['already-published']


def test_limited_directory_probe_preserves_other_members_of_the_same_scope(tmp_path, monkeypatch):
    from app.data_providers.pbcio.base import FetchResult

    service = ResearchService(tmp_path)
    scope = {"market": "SSE", "asset_type": "index"}
    service.store.publish("catalog", "tushare", [{"symbol": "ONE.SH", "asset_type": "index"}, {"symbol": "TWO.SH", "asset_type": "index"}], {"scope": scope})
    service.configure_source("tushare", {}, True)
    monkeypatch.setattr("app.data_providers.pbcio.create_provider", lambda *a, **kw: SimpleNamespace(fetch=lambda *a, **kw: FetchResult([{"symbol": "ONE.SH", "asset_type": "index"}], "tushare")))
    service.collect({"source": "tushare", "dataset": "catalog", "params": {**scope, "symbol": "ONE.SH", "limit": 1}})
    assert {row["symbol"] for row in service.store.rows("catalog", source="tushare")} == {"ONE.SH", "TWO.SH"}


@pytest.mark.parametrize(("category", "status"), [("permission", "failed"), ("network", "queued")])
def test_empty_failed_batch_is_not_a_no_publication_day(tmp_path, monkeypatch, category, status):
    from app.data_providers.pbcio.base import FetchResult

    service = ResearchService(tmp_path)
    service.store.publish("daily", "tushare", [{"symbol": "ONE.SH", "date": "2026-12-03", "close": 10}])
    service.configure_source("tushare", {}, True)
    failures = [{"symbol": "ONE.SH", "category": category}, {"symbol": "TWO.SH", "category": category}]
    monkeypatch.setattr("app.data_providers.pbcio.create_provider", lambda *a, **kw: SimpleNamespace(fetch=lambda *a, **kw: FetchResult([], "tushare", {"partial": True, "failed_symbols": failures})))
    job = service.submit("tushare", "daily", {"symbols": ["ONE.SH", "TWO.SH"], "date": "2026-12-04"})["job"]
    result = service.jobs.run_one(job["id"])
    assert result["status"] == status
    assert result["error_category"] == category
    assert result["result"]["metadata"]["failed_symbols"] == failures
    assert service.store.manifest()["generation"] == 1
    assert service.store.rows("daily", symbol="ONE.SH")[0]["close"] == 10


def test_future_announcements_are_archived_but_not_shown_as_current(tmp_path):
    service = ResearchService(tmp_path)
    rows = [
        {"symbol": "000001.OF", "date": "2025-01-01", "ann_date": "20250102", "unit_nav": 1},
        {"symbol": "000001.OF", "date": "2025-01-02", "announcement_date": "2099-01-01", "unit_nav": 2},
    ]
    service.store.publish("fund_nav", "tushare", rows)
    assert len(service.store.rows("fund_nav")) == 2
    assert [row["unit_nav"] for row in service.observations("fund_nav", "000001.OF")["rows"]] == [1]


def test_source_selection_does_not_stitch_incompatible_price_bases(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("daily", "yahoo", [{"symbol": "AAPL.US", "date": "2026-01-01", "close": 10, "price_basis": "split_adjusted"}])
    service.store.publish("daily", "tickflow_free", [{"symbol": "AAPL.US", "date": "2026-01-02", "close": 11, "price_basis": "raw"}])
    ambiguous = service.observations("daily", "AAPL.US")
    assert ambiguous["rows"] == []
    assert set(ambiguous["available_sources"]) == {"yahoo", "tickflow_free"}
    service.configure_source("yahoo", {}, True)
    service.set_routes({"daily:AAPL.US": "yahoo"})
    selected = service.observations("daily", "AAPL.US")
    assert len(selected["rows"]) == 1
    assert selected["rows"][0]["price_basis"] == "split_adjusted"


def test_close_only_index_has_no_fabricated_candles_or_technical_levels(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("daily", "hsi", [{"symbol": "HSI.HK", "date": "2026-01-01", "close": 100, "open": None}])
    assert service.technical("HSI.HK", "", "")["levels"] == {}
    assert "收盘序列" in service.technical("HSI.HK", "", "")["summary"]


@pytest.mark.parametrize("quantity", [None, "absent", 0])
def test_price_technical_levels_remain_available_without_standard_volume(tmp_path, quantity):
    from datetime import date, timedelta

    service = ResearchService(tmp_path)
    rows = []
    for index in range(60):
        close = 10 + index / 10
        row = {"symbol": "EXAMPLE.US", "date": str(date(2026, 1, 1) + timedelta(days=index)),
               "open": close, "high": close + 0.2, "low": close - 0.2, "close": close,
               "price_basis": "raw", "amount": None}
        if quantity != "absent":
            row["volume"] = quantity
        rows.append(row)
    service.store.publish("daily", "tickflow_free", rows)

    result = service.technical("EXAMPLE.US", "", "")

    assert len(result["dates"]) == 60
    assert result["dates"][-1] == "2026-03-01"
    assert result["levels"]["sr"] == []
    assert any(level["value"] == 15.9 for level in result["levels"]["pivot"])
    assert result["series"]["boll"]["mid"][-1] == 14.95
    assert all(row.get("volume") is None or row["volume"] == 0
               for row in service.observations("daily", "EXAMPLE.US")["rows"])


def test_financial_filters_and_ai_share_exact_report_currency(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.store.publish("financials", "sec", [
        {"symbol": "TSM.US", "date": "2025-12-31", "period_end": "2025-12-31", "table": "income", "currency": "TWD", "accession": "one", "revenue": 100, "net_profit": 25},
        {"symbol": "TSM.US", "date": "2025-12-31", "period_end": "2025-12-31", "table": "income", "currency": "USD", "accession": "two", "revenue": 3, "net_profit": 1},
    ])
    monkeypatch.setattr(assistant_tools, "_service", lambda _ctx: service)
    data = assistant_tools.research_data({"dataset": "financials", "symbol": "TSM.US", "period_end": "2025-12-31", "currency": "TWD", "table": "income", "accession": "one"}, SimpleNamespace())
    assert len(data["rows"]) == 1
    assert data["rows"][0]["revenue"] == 100
    expected = service.financial_metrics("TSM.US", "2025-12-31", "TWD", "one")
    actual = assistant_tools.research_analysis({"kind": "financial_metrics", "symbol": "TSM.US", "period_end": "2025-12-31", "currency": "TWD", "accession": "one"}, SimpleNamespace())
    assert actual == expected
    assert actual["rows"][0]["value"] == 25


def test_credit_spread_requires_common_compiler_and_dates(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("yield_curve", "chinabond", [{"symbol": "CGB.CN", "date": "2026-01-01", "term_years": 3, "value": 0.01, "unit": "ratio"}])
    service.store.publish("yield_curve", "chinamoney", [{"symbol": "AAA.CN", "date": "2026-01-01", "term_years": 3, "value": 0.02, "unit": "ratio"}])
    assert service.spread("AAA.CN", "CGB.CN", 3, "", "")["rows"] == []
    assert service.observations("yield_curve", "CGB.CN", filters={"term_years": 3})["rows"][0]["value"] == 0.01


def test_credit_spread_rejects_incompatible_or_ambiguous_curve_values_from_the_same_feed(tmp_path):
    service = ResearchService(tmp_path)
    standard = {'currency': 'CNY', 'curve_provider': 'Example Compiler', 'yield_type': 'ytm', 'unit': 'ratio'}
    dates = [f'2026-01-0{day}' for day in range(1, 7)]
    differences = [{}, {'curve_provider': 'Other Compiler'}, {'currency': 'USD'}, {'yield_type': 'spot'}, {'unit': 'percent'}, {}]
    reference = [{**standard, 'symbol': 'GOV.CN', 'date': day, 'term_years': 3, 'value': .015}
                 for day in dates]
    reference[4]['unit'] = 'percent'
    reference.append({**standard, 'symbol': 'GOV.CN', 'date': dates[0], 'term_years': 10, 'value': .018})
    credit = [{**standard, **delta, 'symbol': 'CREDIT.CN', 'date': day, 'term_years': 3, 'value': .02}
              for day, delta in zip(dates, differences, strict=True)]
    credit.append({**credit[-1], 'value': .021, 'record_id': 'conflicting_same_observation'})
    service.store.publish('yield_curve', 'example', reference + credit)
    spread = service.spread('CREDIT.CN', 'GOV.CN', 3, '', '')
    assert [(row['date'], row['value']) for row in spread['rows']] == [('2026-01-01', 50.0)]
    assert spread['rows'][0]['curve_provider'] == 'Example Compiler'
    assert spread['rows'][0]['currency'] == 'CNY'
    assert spread['generation'] == 1
    assert service.spread('CREDIT.CN', 'GOV.CN', 3, '', '', 10)['rows'] == []
    term_spread = service.spread('GOV.CN', 'GOV.CN', 10, '', '', 3)
    assert [(row['date'], row['value']) for row in term_spread['rows']] == [('2026-01-01', 30.0)]


def test_fund_performance_uses_adjusted_nav_and_common_dates_not_accumulated_nav(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("fund_nav", "tushare", [
        {"symbol": "000001.OF", "date": "2026-01-01", "unit_nav": 1, "adj_nav": 2, "accum_nav": 10},
        {"symbol": "000001.OF", "date": "2026-01-02", "unit_nav": 0.8, "adj_nav": 2.2, "accum_nav": 100},
        {"symbol": "000001.OF", "date": "2026-01-03", "unit_nav": 0.9, "adj_nav": None, "accum_nav": 101},
    ])
    service.store.publish("daily", "sample", [{"symbol": "INDEX", "date": f"2026-01-0{day}", "close": 100 + day} for day in (1, 2, 3)])
    result = service.fund_performance("000001.OF", "INDEX", "2026-01-01", "2026-01-03")
    assert result["fund_change_ratio"] == 0.1
    assert result["missing_adjusted_nav"] == 1
    assert result["count"] == 2
    assert result["series"][0]["points"][-1]["value"] == 110.00000000000001


def test_bad_adjusted_nav_halts_return_comparison_without_hiding_original_nav(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("fund_nav", "tushare", [
        {"symbol": "161725.SZ", "date": "2026-06-01", "unit_nav": 1, "adj_nav": 4},
        {"symbol": "161725.SZ", "date": "2026-06-02", "unit_nav": 0.985, "adj_nav": 1.04},
    ])
    result = service.fund_performance("161725.SZ", "INDEX", "", "")
    assert result["series"] == []
    assert result["quality_issues"][0]["date"] == "2026-06-02"
    assert len(service.observations("fund_nav", "161725.SZ")["rows"]) == 2


def test_fund_incremental_dispatch_is_bounded_to_business_dates_and_deduplicated(tmp_path):
    service = ResearchService(tmp_path)
    service.configure_source("tushare", {}, True)
    request = {"source": "tushare", "dataset": "fund_nav", "params": {"latest_business_days": 3, "market": "O"}}
    assert service.collect(request)["queued_jobs"] >= 7
    service.collect(request)
    jobs = service.jobs.list()
    assert len(jobs) >= 7
    from datetime import date

    assert all(date.fromisoformat(job["request"]["params"]["date"]).weekday() < 5 for job in jobs)


def test_ai_question_keeps_its_published_snapshot_during_a_background_update(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.store.publish("daily", "yahoo", [{"symbol": "AAPL.US", "date": "2026-01-01", "close": 100}])
    ctx = SimpleNamespace(research_snapshot=service.store.manifest())
    service.store.publish("daily", "yahoo", [{"symbol": "AAPL.US", "date": "2026-01-01", "close": 110}])
    monkeypatch.setattr(assistant_tools, "_service", lambda _ctx: service)
    result = assistant_tools.HANDLERS["research_data"]({"dataset": "daily", "symbol": "AAPL.US"}, ctx)
    assert result["rows"][0]["close"] == 100
    assert result["research_generation"] == 1
    assert service.observations("daily", "AAPL.US")["rows"][0]["close"] == 110


def test_ai_question_keeps_its_source_route_when_configuration_changes(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.store.publish("daily", "yahoo", [{"symbol": "AAPL.US", "date": "2026-01-01", "close": 100}])
    service.store.publish("daily", "sina", [{"symbol": "AAPL.US", "date": "2026-01-01", "close": 120}])
    service.set_routes({"daily:AAPL.US": "yahoo"})
    ctx = SimpleNamespace(research_snapshot={**service.store.manifest(), "_research_config": service.config()})
    service.set_routes({"daily:AAPL.US": "sina"})
    monkeypatch.setattr(assistant_tools, "_service", lambda _ctx: service)
    result = assistant_tools.HANDLERS["research_data"]({"dataset": "daily", "symbol": "AAPL.US"}, ctx)
    assert result["source"] == "yahoo"
    assert result["rows"][0]["close"] == 100
    assert service.observations("daily", "AAPL.US")["rows"][0]["close"] == 120


def test_ai_financial_data_preserves_the_published_structured_coverage_gap(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    metadata = {"structured_through": "2024-12-31", "financial_gap": {"period_end": "2025-12-31", "missing_tables": ["income"]}}
    service.store.publish("financials", "sec", [{"symbol": "TSM.US", "date": "2025-12-31", "table": "shares", "total_shares": 100}], metadata)
    monkeypatch.setattr(assistant_tools, "_service", lambda _ctx: service)
    result = assistant_tools.research_data({"dataset": "financials", "symbol": "TSM.US"}, SimpleNamespace())
    assert result["metadata"] == metadata


def test_us_stock_market_route_preserves_index_sources_and_cn_fallback(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("catalog", "nasdaq", [{"symbol": "AAPL.US", "asset_type": "stock"}])
    service.store.publish("catalog", "fred", [{"symbol": "SECTOR.US", "asset_type": "index"}])
    service.store.publish("daily", "yahoo", [{"symbol": "AAPL.US", "date": "2026-01-01", "close": 100}])
    service.store.publish("daily", "fred", [{"symbol": "SECTOR.US", "date": "2026-01-01", "close": 200}])
    service.set_routes({"daily:US": "yahoo"})
    assert service.observations("daily", "AAPL.US")["source"] == "yahoo"
    assert service.observations("daily", "SECTOR.US")["source"] == "fred"
    assert service.observations("daily", "000001.SZ")["source"] == ""


def test_cn_index_falls_back_to_tsp_repository_when_selected_research_route_has_no_entity(tmp_path):
    from datetime import date, timedelta

    import polars as pl

    empty = pl.DataFrame()
    indices = pl.DataFrame([{
        "symbol": "000001.SH",
        "name": "上证指数",
        "asset_type": "index",
        "market": "CN",
    }])
    class DailyFrame:
        def to_dicts(self):
            return [{
                "symbol": "000001.SH",
                "date": date(2026, 10, 1) + timedelta(days=index),
                "open": 3900.0 + index,
                "high": 3950.0 + index,
                "low": 3880.0 + index,
                "close": 3940.0 + index,
                "quote_ts": "2026-12-08T15:00:00+08:00" if index == 0 else 1796744447000 + index,
            } for index in range(60)]

    calls = []
    repo = SimpleNamespace(
        get_instruments=lambda: empty,
        get_index_instruments=lambda: indices,
        get_etf_instruments=lambda: empty,
        get_daily_asset=lambda kind, symbol, start, end: calls.append((kind, symbol, start, end)) or DailyFrame(),
    )
    service = ResearchService(tmp_path, repo)
    service.configure_source("tushare", {}, True)
    service.set_routes({"daily:000001.SH": "tushare"})

    result = service.observations(
        "daily", "000001.SH", start="2026-12-01", end="2026-12-08", limit=100,
    )

    assert calls and calls[0][0] == "index"
    assert result["source"] == "tsp"
    assert len(result["rows"]) == 60
    assert result["rows"][0] == {
        "symbol": "000001.SH", "date": "2026-10-01", "open": 3900.0, "high": 3950.0,
        "low": 3880.0, "close": 3940.0, "source": "tsp", "currency": "CNY",
        "market": "CN", "price_basis": "price_index",
    }
    assert "quote_ts" not in result["rows"][0]
    technical = service.technical("000001.SH", "2026-10-01", "2026-11-29")
    assert len(technical["dates"]) == 60


def test_cn_index_falls_back_to_tsp_repository_when_selected_route_has_no_rows_in_window(tmp_path):
    from datetime import date, timedelta

    import polars as pl

    empty = pl.DataFrame()
    indices = pl.DataFrame([{
        "symbol": "000010.SH",
        "name": "上证180",
        "asset_type": "index",
        "market": "CN",
    }])
    class DailyFrame:
        def to_dicts(self):
            return [{
                "symbol": "000010.SH",
                "date": date(2026, 12, 1) + timedelta(days=index),
                "open": 9000.0 + index,
                "high": 9050.0 + index,
                "low": 8950.0 + index,
                "close": 9020.0 + index,
            } for index in range(5)]

    repo = SimpleNamespace(
        get_instruments=lambda: empty,
        get_index_instruments=lambda: indices,
        get_etf_instruments=lambda: empty,
        get_daily_asset=lambda kind, symbol, start, end: DailyFrame(),
    )
    service = ResearchService(tmp_path, repo)
    service.store.publish("catalog", "tushare", [{"symbol": "000010.SH", "asset_type": "index", "market": "CN"}])
    service.store.publish("daily", "tushare", [{"symbol": "000010.SH", "date": "2025-01-02", "close": 8000.0}])
    service.configure_source("tushare", {}, True)
    service.set_routes({"daily:000010.SH": "tushare"})

    result = service.observations("daily", "000010.SH", start="2026-12-01", end="2026-12-08", limit=100)

    assert result["source"] == "tsp"
    assert len(result["rows"]) == 5
    assert result["rows"][0]["close"] == 9020.0


def test_catalog_fills_latest_cn_index_quote_from_native_repository(tmp_path):
    from datetime import date

    import polars as pl

    empty = pl.DataFrame()
    indices = pl.DataFrame([{
        "symbol": "000001.SH",
        "name": "上证指数",
        "asset_type": "index",
    }])
    latest = pl.DataFrame([{
        "symbol": "000001.SH",
        "date": date(2026, 12, 8),
        "close": 3639.59,
        "change_pct": 0.0108228553,
    }])
    repo = SimpleNamespace(
        get_instruments=lambda: empty,
        get_index_instruments=lambda: indices,
        get_etf_instruments=lambda: empty,
        get_enriched_latest_asset=lambda kind: (latest, date(2026, 12, 8)),
    )
    service = ResearchService(tmp_path, repo)

    result = service.catalog(market="CN", asset_type="index", common_only=True, limit=100)
    row = next(item for item in result["items"] if item["symbol"] == "000001.SH")

    assert row["latest_date"] == "2026-12-08"
    assert round(row["day_change_pct"], 4) == 1.0823


def test_catalog_selected_index_lookup_includes_latest_coverage_without_asset_type_filter(tmp_path):
    from datetime import date

    import polars as pl

    empty = pl.DataFrame()
    indices = pl.DataFrame([{
        "symbol": "000001.SH",
        "name": "上证指数",
        "asset_type": "index",
    }])
    latest = pl.DataFrame([{
        "symbol": "000001.SH",
        "date": date(2026, 12, 8),
        "close": 3639.59,
        "change_pct": 0.0108228553,
    }])
    repo = SimpleNamespace(
        get_instruments=lambda: empty,
        get_index_instruments=lambda: indices,
        get_etf_instruments=lambda: empty,
        get_enriched_latest_asset=lambda kind: (latest, date(2026, 12, 8)),
    )
    service = ResearchService(tmp_path, repo)

    row = service.catalog(q="000001.SH", limit=20)["items"][0]

    assert row["asset_type"] == "index"
    assert row["latest_date"] == "2026-12-08"
    assert round(row["day_change_pct"], 4) == 1.0823


def test_catalog_selected_index_uses_local_daily_fallback_when_enriched_cache_misses(tmp_path):
    from datetime import date

    import polars as pl

    empty = pl.DataFrame()
    indices = pl.DataFrame([{
        "symbol": "399299.SZ",
        "name": "深信中低",
        "asset_type": "index",
        "market": "CN",
    }])
    daily = pl.DataFrame([
        {"symbol": "399299.SZ", "date": date(2026, 12, 4), "close": 100.0, "price_basis": "price_index"},
        {"symbol": "399299.SZ", "date": date(2026, 12, 7), "close": 101.0, "price_basis": "price_index"},
    ])
    repo = SimpleNamespace(
        get_instruments=lambda: empty,
        get_index_instruments=lambda: indices,
        get_etf_instruments=lambda: empty,
        get_enriched_latest_asset=lambda kind: (empty, None),
        get_daily_asset=lambda kind, symbol, start, end: daily,
    )
    service = ResearchService(tmp_path, repo)

    row = service.catalog(q="399299.SZ", limit=20)["items"][0]

    assert row["latest_date"] == "2026-12-07"
    assert row["price_basis"] == "price_index"
    assert round(row["day_change_pct"], 6) == 1.0


def test_index_cross_section_pages_catalog_without_changing_the_research_window(tmp_path, monkeypatch):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    service = ResearchService(tmp_path)
    catalog_calls = []
    observation_calls = []

    def catalog(**kwargs):
        catalog_calls.append(kwargs)
        return {
            "total": 5,
            "items": [
                {"symbol": "A.SH", "name": "行业A", "market": "CN"},
                {"symbol": "B.SH", "name": "行业B", "market": "CN"},
            ],
        }

    def observations(dataset, symbol, **kwargs):
        observation_calls.append((dataset, symbol, kwargs))
        return {
            "rows": [
                {"date": "2026-09-10", "close": 100, "source": "tsp"},
                {"date": "2026-12-08", "close": 110 if symbol == "A.SH" else 95, "source": "tsp"},
            ],
        }

    monkeypatch.setattr(service, "catalog", catalog)
    monkeypatch.setattr(service, "observations", observations)

    result = service.index_cross_section(market="CN", category="行业", days=90, limit=2, offset=2)

    assert catalog_calls == [{
        "asset_type": "index", "market": "CN", "category": "行业", "limit": 2, "offset": 2,
    }]
    expected_start = (
        datetime.now(ZoneInfo("Asia/Shanghai")).date() - timedelta(days=90)
    ).isoformat()
    assert {call[2]["start"] for call in observation_calls} == {expected_start}
    assert result["offset"] == 2
    assert result["next_offset"] == 4
    assert result["has_more"] is True


def test_index_coverage_reports_catalog_dates_without_per_symbol_reads(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    items = {
        ("CN", "宽基"): [{"symbol": "A.SH", "name": "A指数"}, {"symbol": "B.SH", "name": "B指数"}],
        ("CN", "行业"): [],
        ("CN", "主题"): [],
        ("HK", "宽基"): [{"symbol": "HSI.HK", "name": "恒生指数"}],
        ("HK", "行业"): [],
        ("HK", "主题"): [],
        ("US", "宽基"): [{"symbol": "SPX.US", "name": "标普500"}],
        ("US", "行业"): [],
        ("US", "主题"): [],
    }
    monkeypatch.setattr(service, "catalog", lambda **kwargs: {
        "items": items[(kwargs["market"], kwargs["category"])],
        "total": len(items[(kwargs["market"], kwargs["category"])]),
    })
    monkeypatch.setattr(service, "_index_latest_map", lambda market: {
        "CN": {"A.SH": "2026-12-08"},
        "HK": {"HSI.HK": "2026-12-08"},
        "US": {"SPX.US": "2026-12-07"},
    }[market])
    monkeypatch.setattr(service, "_index_valuation_latest_map", lambda: {
        "A.SH": "2026-12-08",
        "SPX.US": "2026-09-01",
    })

    result = service.index_coverage()
    cells = {(cell["market"], cell["category"]): cell for cell in result["cells"]}

    assert cells[("CN", "宽基")] == {
        "market": "CN", "category": "宽基", "total_count": 2, "available_count": 1,
        "missing_count": 1, "coverage_pct": 50.0, "latest_date": "2026-12-08",
        "valuation_available_count": 1, "valuation_missing_count": 1,
        "valuation_coverage_pct": 50.0, "valuation_latest_date": "2026-12-08",
        "valuation_sources": [{
            "name": "csi", "display_name": "中证指数官方成分与估值",
            "enabled": False, "markets": ["CN"], "categories": ["宽基", "行业", "主题"],
        }],
    }
    assert result["totals"] == {
        "total_count": 4, "available_count": 3, "missing_count": 1, "coverage_pct": 75.0,
        "valuation_available_count": 2, "valuation_missing_count": 2, "valuation_coverage_pct": 50.0,
    }
    assert cells[("US", "宽基")]["valuation_sources"] == [{
        "name": "shiller", "display_name": "标普 500 长期估值",
        "enabled": False, "markets": ["US"], "categories": ["宽基"],
    }]
    assert cells[("US", "行业")]["valuation_sources"] == []
    assert cells[("HK", "宽基")]["valuation_sources"] == []
    assert result["as_of"] == "2026-12-08"


def test_official_halt_isolates_conflicting_vendor_quote_without_deleting_it(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("daily", "yahoo", [{"symbol": "SVA.US", "date": "2026-11-20", "close": 4}])
    service.store.publish("trading_status", "nasdaq", [{"symbol": "SVA.US", "date": "2026-12-03", "observed_at": "2026-12-03T23:00:00Z", "halted": True, "halt_start_date": "2019-02-22"}])
    result = service.observations("daily", "SVA.US")
    assert result["rows"] == []
    assert result["isolated_rows"] == 1
    assert "停牌" in result["reason"]
    assert service.store.rows("daily", symbol="SVA.US")[0]["close"] == 4
    service.store.publish("trading_status", "nasdaq", [{"symbol": "SVA.US", "date": "2026-12-04", "halted": False}])
    service.store.publish("daily", "yahoo", [{"symbol": "SVA.US", "date": "2026-12-04", "close": 5}])
    # Not being in a later halt feed does not legitimize the old bad quote.
    assert [row["close"] for row in service.observations("daily", "SVA.US")["rows"]] == [5]


def test_daily_price_reminder_persists_one_event_per_day_and_respects_price_basis(tmp_path):
    service = ResearchService(tmp_path)
    row = {"symbol": "AAPL.US", "date": "2026-01-01", "close": 100, "price_basis": "split_adjusted", "currency": "USD"}
    service.store.publish("daily", "yahoo", [row])
    service.save_reminder("AAPL.US", 105, "gte")
    assert service.evaluate_reminders({"AAPL.US"})["triggered"] == 0
    service.store.publish("daily", "yahoo", [{**row, "date": "2026-01-02", "close": 106}])
    assert service.evaluate_reminders({"AAPL.US"})["triggered"] == 1
    assert service.evaluate_reminders({"AAPL.US"})["triggered"] == 0
    assert ResearchService(tmp_path).reminders()["events"][0]["close"] == 106
    service.store.publish("daily", "yahoo", [{**row, "date": "2026-01-03", "close": 110, "price_basis": "raw"}])
    assert service.evaluate_reminders({"AAPL.US"})["triggered"] == 0


def test_one_market_schedule_dispatches_current_universe_by_whole_source_route(tmp_path):
    service = ResearchService(tmp_path)
    service.configure_source("yahoo", {}, True)
    service.configure_source("tickflow_free", {}, True)
    service.store.publish("catalog", "nasdaq", [{"symbol": "AAPL.US", "asset_type": "stock", "market": "US"}, {"symbol": "OTHER.US", "asset_type": "stock", "market": "US"}])
    service.set_routes({"daily:US": "yahoo", "daily:OTHER.US": "tickflow_free"})
    request = {"source": "yahoo", "dataset": "daily", "params": {"all_symbols": True, "follow_routes": True, "market": "US", "asset_type": "stock", "rolling_days": 7}}
    assert service.collect(request)["queued_jobs"] == 2
    service.collect(request)
    jobs = service.jobs.list()
    assert len(jobs) == 2
    assert {job["request"]["source"]: job["request"]["params"]["symbols"] for job in jobs} == {"yahoo": ["AAPL.US"], "tickflow_free": ["OTHER.US"]}


def test_halt_feed_dispatch_uses_one_official_request_instead_of_daily_price_routes(tmp_path):
    service = ResearchService(tmp_path)
    service.configure_source("nasdaq", {}, True)
    service.store.publish("catalog", "nasdaq", [{"symbol": f"TEST{index}.US", "asset_type": "stock", "market": "US"} for index in range(100)])
    service.set_routes({"daily:US": "yahoo"})
    result = service.collect({"source": "nasdaq", "dataset": "trading_status", "params": {"all_symbols": True, "follow_routes": True, "market": "US", "asset_type": "stock"}})
    assert result["queued_jobs"] == 1
    assert len(service.jobs.list()[0]["request"]["params"]["symbols"]) == 100


def test_adjustment_revision_queues_whole_window_without_stitching_a_short_slice(tmp_path):
    service = ResearchService(tmp_path)
    old = [{"symbol": "AAPL.US", "date": day, "close": value, "price_basis": "split_adjusted"} for day, value in (("2025-01-01", 100), ("2025-12-01", 120))]
    service.store.publish("daily", "yahoo", old)
    incoming = [{"symbol": "AAPL.US", "date": "2025-12-01", "close": 60, "price_basis": "split_adjusted"}, {"symbol": "AAPL.US", "date": "2025-12-02", "close": 61, "price_basis": "split_adjusted"}]
    normal, jobs = service._validate_price_revision("yahoo", {"rolling_days": 7}, incoming, 2)
    assert normal == []
    assert len(jobs) == 1
    request = service.jobs.get(jobs[0]["job_id"])["request"]
    assert request["params"]["start_date"] == "2025-01-01"
    assert request["params"]["force_full_refresh"] is True
    assert service.store.rows("daily", symbol="AAPL.US")[-1]["close"] == 120


def test_macro_comparison_keeps_negative_source_values_and_only_aligns_real_dates(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("series", "fred", [{"symbol": "OIL", "date": "2020-04-17", "value": 20}, {"symbol": "OIL", "date": "2020-04-20", "value": -10}])
    service.store.publish("series", "fred", [{"symbol": "FX", "date": "2020-04-17", "value": 7}, {"symbol": "FX", "date": "2020-04-20", "value": 7.1}])
    result = service.compare(["OIL", "FX"], "", "", "series")
    assert result["series"][0]["points"][-1]["value"] == -50


def test_filing_announcement_date_remains_a_visible_filing_date_for_old_tables(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("filings", "sec", [{"symbol": "AAPL.US", "date": "2025-11-01", "announcement_date": "2025-11-01", "form": "10-K", "source_url": "https://www.sec.gov/example.htm"}])
    assert service.observations("filings", "AAPL.US")["rows"][0]["filing_date"] == "2025-11-01"


def test_index_analysis_source_status_keeps_bond_date_when_erp_needs_valuation(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("daily", "tsp", [
        {"symbol": "000001.SH", "date": "2026-12-07", "close": 3600},
        {"symbol": "000001.SH", "date": "2026-12-08", "close": 3639},
    ])
    service.configure_source("csi", {}, True)
    service.set_routes({"index_valuation": "csi"})
    service.store.publish("yield_curve", "chinabond", [
        {"symbol": "CGB.CN", "date": "2026-12-07", "term_years": 10, "yield": 1.6},
        {"symbol": "CGB.CN", "date": "2026-12-08", "term_years": 10, "yield": 1.55},
    ])

    result = service.index_analysis("000001.SH", "CN")

    assert result["erp"]["available"] is False
    assert result["inputs"]["daily"]["available"] is True
    assert result["inputs"]["daily"]["latest_date"] == "2026-12-08"
    assert result["inputs"]["valuation"]["available"] is False
    assert result["inputs"]["valuation"]["source_registered"] is True
    assert result["inputs"]["bond"]["available"] is True
    assert result["inputs"]["bond"]["source"] == "chinabond"
    assert result["inputs"]["bond"]["latest_date"] == "2026-12-08"
