from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import settings as settings_api
from app.config import settings


def native_sources(monkeypatch, tmp_path):
    from app.data_providers import custom

    monkeypatch.setattr(settings, 'data_dir', tmp_path)
    monkeypatch.setattr(custom, 'list_plugins', lambda: [])
    monkeypatch.setattr(custom, 'list_sources', lambda: [])
    monkeypatch.setattr(custom, 'errors', lambda: [])
    monkeypatch.setattr(custom, 'data_sources_dir', lambda: tmp_path / 'data_sources')


def test_original_source_list_includes_registered_sources_and_redacts_credentials(tmp_path, monkeypatch):
    native_sources(monkeypatch, tmp_path)
    contexts = []

    class Catalog:
        def list_sources(self, context):
            contexts.append(context)
            return ({'name': 'funds', 'display_name': '基金数据', 'datasets': ['fund_nav'],
                     'usage_note': '查看已签订的数据协议。', 'terms_url': 'https://example.test/usage',
                     'config_fields': [{'name': 'token', 'secret': True, 'default': 'synthetic-default-secret'}],
                     'config': {'token': 'synthetic-secret'}, 'credential_refs': {'token': 'private-reference'}},
                    {'name': 'alternate', 'display_name': '其他来源', 'terms_url': 'https://user:private-link@example.test'})

    app = FastAPI()
    app.state.extension_registry = SimpleNamespace(data_source_catalogs=lambda: (
        SimpleNamespace(extension_id='sample.extension', implementation_id='sample.catalog', implementation=Catalog()),
    ))
    app.include_router(settings_api.router)
    with TestClient(app) as client:
        response = client.get('/api/settings/data-sources')
    assert response.status_code == 200
    body = response.json()
    assert body['builtin'][0]['name'] == 'tickflow'
    source = body['managed'][0]
    assert source['name'] == 'sample.catalog:funds'
    assert source['source_name'] == 'funds'
    assert source['extension_id'] == 'sample.extension'
    assert source['config']['token'] == '********'
    assert source['usage_note'] == '查看已签订的数据协议。'
    assert source['terms_url'] == 'https://example.test/usage'
    assert 'terms_url' not in body['managed'][1]
    assert 'private-link' not in response.text
    assert 'credential_refs' not in source
    assert 'synthetic-secret' not in response.text
    assert 'synthetic-default-secret' not in response.text
    assert contexts[0].data_dir == tmp_path


def test_source_catalog_failure_keeps_original_source_settings_available(tmp_path, monkeypatch):
    native_sources(monkeypatch, tmp_path)

    class Broken:
        def list_sources(self, context):
            raise RuntimeError('synthetic-private-error')

    app = FastAPI()
    app.state.extension_registry = SimpleNamespace(data_source_catalogs=lambda: (
        SimpleNamespace(extension_id='sample.extension', implementation_id='sample.broken', implementation=Broken()),
    ))
    app.include_router(settings_api.router)
    with TestClient(app) as client:
        response = client.get('/api/settings/data-sources')
    assert response.status_code == 200
    assert response.json()['builtin'][0]['name'] == 'tickflow'
    assert response.json()['managed'] == []
    assert response.json()['errors']
    assert 'synthetic-private-error' not in response.text


def test_catalog_registration_is_atomic_ordered_and_copy_isolated():
    import pytest

    from app.extensions import (
        BACKEND_EXTENSION_API_VERSION,
        BackendExtensionRegistrar,
        BackendExtensionRegistry,
        DataSourceCatalog,
    )

    class Catalog(DataSourceCatalog):
        def list_sources(self, context):
            return ()

    registry = BackendExtensionRegistry()
    first = BackendExtensionRegistrar('first.extension', api_version=BACKEND_EXTENSION_API_VERSION)
    first.register_data_source_catalog('catalog.first', Catalog(), order=20)
    registry.register(first)
    bad = BackendExtensionRegistrar('bad.extension', api_version=BACKEND_EXTENSION_API_VERSION)
    bad.register_data_source_catalog('catalog.new', Catalog())
    bad.register_data_source_catalog('catalog.first', Catalog())
    with pytest.raises(ValueError, match='duplicate'):
        registry.register(bad)
    assert registry.extension_ids() == {'first.extension'}
    registry.freeze()
    staged = registry.mutable_copy()
    second = BackendExtensionRegistrar('second.extension', api_version=BACKEND_EXTENSION_API_VERSION)
    second.register_data_source_catalog('catalog.second', Catalog(), order=10)
    staged.register(second)
    staged.freeze()
    assert [item.implementation_id for item in registry.data_source_catalogs()] == ['catalog.first']
    assert [item.implementation_id for item in staged.data_source_catalogs()] == ['catalog.second', 'catalog.first']


def test_pbcio_sources_are_registered_in_the_host_catalog(tmp_path):
    from app.custom.pbcio import setup
    from app.extensions import (
        BACKEND_EXTENSION_API_VERSION,
        BackendExtensionRegistrar,
        BackendExtensionRegistry,
    )
    from app.services.data_source_catalogs import list_managed_sources, source_catalog_context

    registrar = BackendExtensionRegistrar('pbcio.research', api_version=BACKEND_EXTENSION_API_VERSION)
    setup(registrar)
    registry = BackendExtensionRegistry()
    registry.register(registrar)
    registry.freeze()
    sources, errors = list_managed_sources(registry, source_catalog_context(tmp_path))
    assert not errors
    cards = {row['source_name']: row for row in sources}
    assert set(cards) == {
        'nasdaq', 'sec', 'tushare', 'alpaca', 'yahoo', 'fred', 'treasury', 'chinabond',
        'chinamoney', 'choice', 'eastmoney', 'shenwan', 'hsi', 'tickflow_free', 'ifind',
        'csi', 'shiller', 'sina', 'fed_h10', 'eia', 'wind', 'fuyao', 'cffex', 'csrc_eid',
    }
    assert 'series' in cards['fed_h10']['datasets'] and cards['fed_h10']['terms_url'].startswith('https://www.federalreserve.gov/')
    assert 'series' in cards['eia']['datasets'] and cards['eia']['terms_url'].startswith('https://www.eia.gov/')
    assert set(cards['wind']['datasets']) == {'daily', 'fund_profiles', 'fund_managers', 'fund_nav'}
    assert cards['cffex']['datasets'] == ['futures_daily']
    assert cards['cffex']['enabled'] is False
    disclosure = cards['csrc_eid']
    assert set(disclosure['datasets']) == {'fund_nav', 'fund_money_yield', 'fund_filings', 'fund_profiles', 'fund_managers'}
    assert disclosure['dataset_labels']['fund_filings'] == '基金公告'
    assert disclosure['dataset_labels']['fund_managers'] == '基金经理'
    assert cards['csrc_eid']['enabled'] is False
    assert cards['csrc_eid']['terms_url'].startswith('https://www.csrc.gov.cn/')
    assert cards['fuyao']['native_plugin'] == 'fuyao'
    assert set(cards['fuyao']['datasets']) == {
        'daily', 'futures_contracts', 'futures_daily', 'catalog', 'fund_profiles', 'fund_managers', 'fund_nav',
    }
    tushare = cards['tushare']
    assert tushare['name'] == 'pbcio.research:tushare'
    assert tushare['dataset_labels']['fund_nav'] == '基金净值'
    assert tushare['dataset_labels']['fund_assets'] == '基金份额'
