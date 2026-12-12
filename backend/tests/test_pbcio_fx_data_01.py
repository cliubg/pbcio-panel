"""FX-DATA-01：4 条外汇序列目录、频率/方向/单位/来源/最新观察日与 source-health 回执。"""
from __future__ import annotations

import json

from app.custom.pbcio.service import get_service
from app.custom.pbcio.source_catalog import FX_SERIES_CATALOG, ResearchSourceCatalog
from app.data_providers.pbcio import create_provider
from app.data_providers.pbcio.chinamoney import FX_SERIES
from app.data_providers.pbcio.macro import FRED_SERIES
from app.data_providers.pbcio.market import yahoo_symbol
from app.extensions import BACKEND_EXTENSION_API_VERSION, DataSourceCatalogContext

FX_SYMBOLS = ('DEXCHUS', 'CFETS_USDCNY.CN', 'CFETS_RMB.CN', 'DXY')


def _catalog(tmp_path):
    return ResearchSourceCatalog().list_sources(
        DataSourceCatalogContext(BACKEND_EXTENSION_API_VERSION, tmp_path),
    )


def _fx_entries(sources):
    return {
        entry['symbol']: entry
        for source in sources
        for entry in (source.get('dataset_choices') or {}).get('series', [])
        if entry['symbol'] in FX_SYMBOLS
    }


def _managed_sources(tmp_path):
    """走宿主字段白名单，确认目录字段不会在 API 层被丢掉。"""
    from app.custom.pbcio import setup
    from app.extensions import BackendExtensionRegistrar, BackendExtensionRegistry
    from app.services.data_source_catalogs import list_managed_sources, source_catalog_context

    registrar = BackendExtensionRegistrar('pbcio.research', api_version=BACKEND_EXTENSION_API_VERSION)
    setup(registrar)
    registry = BackendExtensionRegistry()
    registry.register(registrar)
    registry.freeze()
    sources, errors = list_managed_sources(registry, source_catalog_context(tmp_path))
    assert not errors
    return sources


def _receipt(service, source):
    path = service.store.root / 'source_health' / f'{source}.json'
    return json.loads(path.read_text()) if path.exists() else {}


def test_fx_catalog_returns_four_series_with_required_fields(tmp_path):
    sources = _managed_sources(tmp_path)
    entries = _fx_entries(sources)
    assert set(entries) == set(FX_SYMBOLS)
    for symbol, entry in entries.items():
        assert entry['frequency'] in {'daily', 'weekly'}, symbol
        assert entry['quote_direction'], symbol
        assert entry['unit'], symbol
        assert entry['quote_identity'], symbol
        assert entry['source'] in {'fed_h10', 'chinamoney', 'yahoo'}, symbol
        assert entry['source_display_name'], symbol
        assert 'latest_observation_date' in entry, symbol
        assert 'coverage' in entry, symbol
        assert entry['source_health']['state'] in {'ok', 'partial', 'fail'}, symbol
    assert {symbol: entries[symbol]['frequency'] for symbol in FX_SYMBOLS} == {
        'DEXCHUS': 'daily', 'CFETS_USDCNY.CN': 'daily',
        'CFETS_RMB.CN': 'weekly', 'DXY': 'daily',
    }
    # 来源显示名按真实 provider 回执，不写队列卡里的 FRED/ICE 泛称
    assert entries['DEXCHUS']['source'] == 'fed_h10'
    assert entries['DEXCHUS']['source_display_name'] == '美联储 H.10'
    assert entries['CFETS_USDCNY.CN']['source_display_name'] == '中国货币网'
    assert entries['DXY']['source'] == 'yahoo'
    assert entries['DXY']['source_display_name'] == 'Yahoo'
    # 既有非外汇目录登记不受影响
    eia = next(source for source in sources if source['source_name'] == 'eia')
    assert [row['symbol'] for row in eia['dataset_choices']['series']] == [
        'DCOILWTICO', 'DCOILBRENTEU',
    ]


def test_fx_catalog_reads_latest_observation_from_published_rows(tmp_path):
    service = get_service(tmp_path)
    service.store.publish('series', 'fed_h10', [
        {'symbol': 'DEXCHUS', 'date': '2026-12-08', 'value': 7.09, 'unit': 'CNY/USD'},
        {'symbol': 'DEXCHUS', 'date': '2026-12-09', 'value': 7.08, 'unit': 'CNY/USD'},
        {'symbol': 'DEXCHUS', 'date': '2027-01-05', 'value': 7.00, 'unit': 'CNY/USD'},
    ])
    entries = _fx_entries(_catalog(tmp_path))
    dexchus = entries['DEXCHUS']
    assert dexchus['latest_observation_date'] == '2026-12-09'
    assert dexchus['coverage']['rows'] == 3
    assert dexchus['coverage']['first_date'] == '2026-12-08'
    assert dexchus['coverage']['last_date'] == '2026-12-09'
    # 未发布的序列保持空态，不补造观察日或覆盖
    assert entries['CFETS_RMB.CN']['latest_observation_date'] is None
    assert entries['CFETS_RMB.CN']['coverage'] is None
    assert entries['DXY']['latest_observation_date'] is None


def test_fx_catalog_source_health_matches_real_receipts(tmp_path):
    service = get_service(tmp_path)
    service._source_health('fed_h10', 'series', {'status': 'succeeded', 'rows_received': 12})
    service._source_health('chinamoney', 'series', {
        'status': 'partial', 'rows_received': 3, 'error': '人民币指数只返回周频记录',
    })
    entries = _fx_entries(_catalog(tmp_path))
    assert _receipt(service, 'fed_h10')['series']['status'] == 'succeeded'
    assert _receipt(service, 'chinamoney')['series']['status'] == 'partial'
    assert entries['DEXCHUS']['source_health']['status'] == 'succeeded'
    assert entries['DEXCHUS']['source_health']['state'] == 'ok'
    assert entries['DEXCHUS']['source_health']['checked_at']
    for symbol in ('CFETS_USDCNY.CN', 'CFETS_RMB.CN'):
        assert entries[symbol]['source_health']['status'] == 'partial'
        assert entries[symbol]['source_health']['state'] == 'partial'
        assert entries[symbol]['source_health']['error'] == '人民币指数只返回周频记录'
    # 无回执即明确 fail，不得显示为可用
    assert entries['DXY']['source_health']['status'] is None
    assert entries['DXY']['source_health']['state'] == 'fail'


def test_fx_catalog_missing_entitlement_is_explicit_fail(tmp_path):
    service = get_service(tmp_path)
    service._source_health('chinamoney', 'series', {
        'status': 'failed', 'error_category': 'permission',
        'error': 'CFETS 历史接口拒绝访问，需核对书面许可',
    })
    service._source_health('yahoo', 'series', {
        'status': 'failed', 'error_category': 'quota', 'error': '行情配额用尽',
    })
    entries = _fx_entries(_catalog(tmp_path))
    for symbol in ('CFETS_USDCNY.CN', 'CFETS_RMB.CN'):
        entry = entries[symbol]
        assert entry['source_health']['status'] == 'failed'
        assert entry['source_health']['display_status'] == 'permission_failed'
        assert entry['source_health']['state'] == 'fail'
        assert '书面许可' in entry['source_health']['error']
    assert entries['DXY']['source_health']['display_status'] == 'permission_failed'
    assert entries['DXY']['source_health']['state'] == 'fail'
    assert entries['DXY']['source_health']['error'] == '行情配额用尽'


def test_fx_catalog_empty_root_reports_empty_state_without_fabricated_rows(tmp_path):
    entries = _fx_entries(_catalog(tmp_path))
    assert set(entries) == set(FX_SYMBOLS)
    for entry in entries.values():
        assert entry['latest_observation_date'] is None
        assert entry['coverage'] is None
        assert entry['source_health']['state'] == 'fail'
        assert entry['source_health']['display_status'] in {
            'not_enabled', 'not_configured', 'not_tested', 'not_synced',
        }
    # 目录不越出本卡 4 条范围
    assert 'CFETS_BIS_RMB.CN' not in entries
    assert 'CFETS_SDR_RMB.CN' not in entries
    assert len(FX_SERIES_CATALOG) == 4


def test_fx_catalog_keeps_new_york_time_basis_and_weekly_frequency(tmp_path):
    entries = _fx_entries(_catalog(tmp_path))
    dexchus = entries['DEXCHUS']
    assert '纽约' in dexchus['quote_identity']
    assert '不是在岸即期' in dexchus['quote_identity']
    assert '在岸' in entries['CFETS_USDCNY.CN']['quote_identity']
    rmb = entries['CFETS_RMB.CN']
    assert rmb['frequency'] == 'weekly'
    assert '不补日频' in rmb['quote_identity']
    assert 'ICE' in entries['DXY']['label']
    assert '不是 USD/CNY' in entries['DXY']['quote_identity']


def test_fx_catalog_metadata_matches_provider_declarations(tmp_path):
    entries = _fx_entries(_catalog(tmp_path))
    _name, unit, frequency, _currency = FRED_SERIES['DEXCHUS']
    assert entries['DEXCHUS']['unit'] == unit
    assert entries['DEXCHUS']['frequency'] == frequency
    for symbol in ('CFETS_USDCNY.CN', 'CFETS_RMB.CN'):
        details = FX_SERIES[symbol]
        assert entries[symbol]['frequency'] == details[2]
        assert entries[symbol]['unit'] == details[3]
    rows = create_provider('yahoo', {'min_interval': 0}).fetch('catalog').rows
    dxy = next(row for row in rows if row['symbol'] == 'DXY')
    assert entries['DXY']['unit'] == dxy['unit']
    assert entries['DXY']['frequency'] == dxy['frequency']
    assert yahoo_symbol('DXY') == 'DX-Y.NYB'
