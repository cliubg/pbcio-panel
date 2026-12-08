import time
from datetime import date
from types import SimpleNamespace

import polars as pl
import pytest

from app.custom.pbcio import EXTENSION_ID, setup
from app.custom.pbcio.service import ResearchService
from app.custom.pbcio.standard_tables import ResearchRelationCollector
from app.custom.pbcio.store import ResearchStore
from app.extensions import BACKEND_EXTENSION_API_VERSION, BackendExtensionRegistrar
from app.extensions.registry import BackendExtensionRegistry
from app.services.ext_data import ExtConfig, ExtConfigStore, ExtField, PullConfig
from app.services.ext_pull import fetch_and_ingest


@pytest.mark.asyncio
async def test_curve_shadow_through_native_collector_keeps_terms_and_snapshot(tmp_path):
    day = date(2026, 1, 12)
    store = ResearchStore(tmp_path)
    data = [{'symbol': 'CGB.CN', 'date': day.isoformat(), 'term_years': term,
             'unit': 'ratio', 'currency': 'CNY', 'value': rate, 'curve_provider': 'Example'}
            for term, rate in ((1, .021), (10, .023))]
    store.publish('yield_curve', 'example', data)
    collector = ResearchRelationCollector('yield_curve')
    registry = BackendExtensionRegistry()
    registrar = BackendExtensionRegistrar(EXTENSION_ID, api_version=BACKEND_EXTENSION_API_VERSION)
    setup(registrar)
    registry.register(registrar)
    registry.freeze()
    state = SimpleNamespace(extension_registry=registry, repo=None)
    config = ExtConfig('curve_shadow', '曲线影子表', 'timeseries',
                       fields=[ExtField.from_dict(field) for field in collector.default_fields],
                       pull=PullConfig(url='', collector='pbcio.standard.yield_curve',
                                       collector_params={'source': 'example', 'symbol': 'CGB.CN'}))
    with pytest.raises(ValueError, match='专用关系表'):
        await fetch_and_ingest(config, tmp_path, target_date=day, app_state=state)
    config.primary_key = collector.required_primary_key
    ExtConfigStore(tmp_path).create(config)
    stored_config = ExtConfigStore(tmp_path).get(config.id)
    path = tmp_path / 'ext_data' / config.id / 'timeseries' / f'date={day}' / 'part.parquet'
    result = await fetch_and_ingest(stored_config, tmp_path, target_date=day, app_state=state)
    assert result.status == 'success'
    saved = pl.read_parquet(path).sort('term_years')
    assert saved['term_years'].to_list() == [1.0, 10.0]
    assert saved['value'].to_list() == [.021, .023]
    assert saved['unit'].to_list() == ['ratio', 'ratio']
    assert saved['archive_generation'].to_list() == [1, 1]
    assert saved['archive_row_hash'].n_unique() == 2
    missing = await fetch_and_ingest(stored_config, tmp_path, target_date=date(2026, 1, 13), app_state=state)
    assert missing.status == 'skipped'
    assert saved.equals(pl.read_parquet(path).sort('term_years'))


def test_fund_catalog_reads_manager_terms_from_native_table_and_uses_archive_on_revision(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    symbol = 'FUND.OF'
    service.store.publish('fund_profiles', 'example', [{'symbol': symbol, 'name': '合成基金'}])
    service.store.publish('fund_managers', 'example', [
        {'symbol': symbol, 'record_id': 'first', 'date': '2021-01-01', 'name': '共管甲', 'begin_date': '2021-01-01'},
        {'symbol': symbol, 'record_id': 'second', 'ann_date': '2022-01-01', 'manager_name': '共管乙', 'begin_date': '2022-01-01'},
        {'symbol': symbol, 'record_id': 'ended', 'date': '2022-01-02', 'name': '已离任', 'end_date': '2023-01-01'},
        {'symbol': symbol, 'record_id': 'future', 'date': '2023-01-01', 'name': '未来任职', 'begin_date': '2099-01-01'},
        {'symbol': symbol, 'record_id': 'future_notice', 'ann_date': '2099-01-01', 'name': '未来披露'},
    ])
    raw = service.catalog(asset_type='fund')['items']
    assert raw[0]['manager'] == '共管乙、共管甲'

    table = tmp_path / 'ext_data' / 'pbcio_standard_fund_managers'
    table.mkdir(parents=True)  # First startup was interrupted while reserving the directory.
    assert service.jobs.start()
    try:
        deadline = time.monotonic() + 2
        while not (table / 'archive.json').is_file() and time.monotonic() < deadline:
            time.sleep(.01)
        assert (table / 'archive.json').is_file(), '研究任务启动后应自动校验并发布经理任期标准表'
    finally:
        service.jobs.close()
    cfg = ExtConfigStore(tmp_path).get(table.name)
    assert cfg is not None and cfg.primary_key == ('symbol', 'source', 'record_id')
    assert pl.read_parquet(table / 'part.parquet').height == 5

    fresh = ResearchService(tmp_path)
    read_archive = fresh.store.rows

    def read_without_manager_payload(dataset, **kwargs):
        assert dataset != 'fund_managers', '通过对账的经理任期表应直接服务目录查询'
        return read_archive(dataset, **kwargs)

    with monkeypatch.context() as guard:
        guard.setattr(fresh.store, 'rows', read_without_manager_payload)
        assert fresh.catalog(asset_type='fund')['items'] == raw

    partition = table / 'part.parquet'
    valid_bytes = partition.read_bytes()
    partition.write_bytes(b'truncated test partition')
    assert ResearchService(tmp_path).catalog(asset_type='fund')['items'] == raw
    partition.write_bytes(valid_bytes)

    service.store.publish('fund_managers', 'example', [
        {'symbol': symbol, 'record_id': 'replacement', 'date': '2024-01-01', 'name': '接任经理', 'begin_date': '2024-01-01'},
    ], {'snapshot_scope': {'symbol': symbol}})
    assert fresh.catalog(asset_type='fund')['items'][0]['manager'] == '接任经理'


def test_credit_spread_prefers_the_verified_typed_history_and_preserves_archive_revisions(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    common = {'date': '2026-01-12', 'term_years': 3, 'unit': 'ratio', 'currency': 'CNY',
              'curve_provider': 'Example Compiler', 'yield_type': 'ytm'}
    gov = {**common, 'symbol': 'GOV.CN', 'record_id': 'gov-3y', 'value': .018}
    credit = {**common, 'symbol': 'AAA.CN', 'record_id': 'aaa-3y', 'value': .022}
    service.store.publish('yield_curve', 'example', [gov, credit])
    before = service.spread('AAA.CN', 'GOV.CN', 3, '', '')
    assert before['rows'][0]['value'] == 40.0

    table = tmp_path / 'ext_data' / 'pbcio_standard_yield_curve'
    assert service.jobs.start()
    try:
        deadline = time.monotonic() + 2
        while not (table / 'archive.json').is_file() and time.monotonic() < deadline:
            time.sleep(.01)
        assert (table / 'archive.json').is_file(), '已发布的曲线应写入并校验原生标准表'
    finally:
        service.jobs.close()
    cfg = ExtConfigStore(tmp_path).get(table.name)
    assert cfg is not None and cfg.primary_key == ('symbol', 'source', 'term_years', 'date')

    fresh = ResearchService(tmp_path)
    read_archive = fresh.store.rows

    def only_catalog_reads(dataset, **kwargs):
        assert dataset != 'yield_curve', '信用利差应使用已检验的原生标准表'
        return read_archive(dataset, **kwargs)

    with monkeypatch.context() as guard:
        guard.setattr(fresh.store, 'rows', only_catalog_reads)
        assert fresh.spread('AAA.CN', 'GOV.CN', 3, '', '') == before

    file = table / 'part.parquet'
    payload = file.read_bytes()
    file.write_bytes(b'incomplete test copy')
    legacy_reads = []

    def track_fallback(dataset, **kwargs):
        if dataset == 'yield_curve':
            legacy_reads.append(kwargs['symbol'])
        return read_archive(dataset, **kwargs)

    with monkeypatch.context() as guard:
        guard.setattr(fresh.store, 'rows', track_fallback)
        assert fresh.spread('AAA.CN', 'GOV.CN', 3, '', '') == before
    assert legacy_reads == ['AAA.CN', 'GOV.CN']
    file.write_bytes(payload)
    service.store.publish('yield_curve', 'example', [{**credit, 'value': .025}])
    result = fresh.spread('AAA.CN', 'GOV.CN', 3, '', '')
    assert result['generation'] == 2 and result['rows'][0]['value'] == 70.0


def test_fund_holdings_summarizes_the_verified_relation_and_keeps_published_details(tmp_path, monkeypatch):
    from app.custom.pbcio import service as module

    workbench = ResearchService(tmp_path)
    day = '2026-03-31'
    workbench.store.publish('fund_holdings', 'eastmoney', [
        {'symbol': 'FUND.OF', 'date': day, 'period_end': day, 'record_id': code, 'holding_code': code,
         'weight_nav_ratio': nav, 'weight_stock_assets_ratio': stock, 'holdings_scope': 'top_10',
         'original_disclosure_field': code + '-reported'}
        for code, nav, stock in [('001', .06, .08), ('002', .04, .06)]
    ])
    before = workbench.observations('fund_holdings', 'FUND.OF', filters={'period_end': day})
    assert before['summary']['by_period'][day]['nav_weight_sum'] == .1
    assert before['summary']['by_period'][day]['stock_assets_weight_sum'] == .14

    table = tmp_path / 'ext_data' / 'pbcio_standard_fund_holdings'
    assert workbench.jobs.start()
    try:
        deadline = time.monotonic() + 2
        while not (table / 'archive.json').is_file() and time.monotonic() < deadline:
            time.sleep(.01)
        assert (table / 'archive.json').is_file(), '基金持仓应自动核对并发布到原生标准表'
    finally:
        workbench.jobs.close()
    summary = module.holdings_summary
    verified_reads = []

    def observed_summary(rows):
        verified_reads.append(len([row for row in rows if row.get('archive_row_hash')]))
        return summary(rows)

    monkeypatch.setattr(module, 'holdings_summary', observed_summary)
    after = ResearchService(tmp_path).observations('fund_holdings', 'FUND.OF', filters={'period_end': day})
    assert before == after and verified_reads == [2]
    assert [row['original_disclosure_field'] for row in after['rows']] == ['001-reported', '002-reported']
