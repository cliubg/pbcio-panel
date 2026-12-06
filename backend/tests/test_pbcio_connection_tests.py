from types import SimpleNamespace

from app.custom.pbcio.service import ResearchService
from app.data_providers.pbcio import FetchResult, SourceError


def test_connection_test_uses_saved_credentials_and_does_not_publish_test_rows(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.configure_source('fred', {'api_key': 'synthetic-key'}, True)
    calls = []

    def create(name, config):
        calls.append(config)
        return SimpleNamespace(fetch=lambda dataset, params: FetchResult([{'symbol': 'DGS10', 'date': '2026-01-01', 'value': .04}], name))

    monkeypatch.setattr('app.data_providers.pbcio.create_provider', create)
    result = service.test_source_connection('fred')
    assert result['status'] == 'succeeded'
    assert result['published'] is False
    assert calls[0]['api_key'] == 'synthetic-key'
    assert service.store.manifest()['generation'] == 0
    assert next(row for row in service.sources()['sources'] if row['name'] == 'fred')['connection_test']['status'] == 'succeeded'


def test_connection_failure_is_reported_without_changing_last_sync_or_data(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.configure_source('fred', {}, True)
    service._source_health('fred', 'series', {'status': 'succeeded', 'rows_received': 20})

    def fetch(dataset, params):
        raise SourceError('fred', 'permission', '没有该接口的数据权限')

    monkeypatch.setattr('app.data_providers.pbcio.create_provider', lambda *_: SimpleNamespace(fetch=fetch))
    result = service.test_source_connection('fred')
    assert result['status'] == 'failed'
    assert result['error_category'] == 'permission'
    source = next(row for row in service.sources()['sources'] if row['name'] == 'fred')
    assert source['health']['series']['rows_received'] == 20
    assert service.store.manifest()['generation'] == 0


def test_partial_probe_is_not_reported_as_a_clean_success(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.configure_source('yahoo', {}, True)
    result = FetchResult([{'symbol': 'AAPL.US'}], 'yahoo', {'partial': True})
    monkeypatch.setattr('app.data_providers.pbcio.create_provider', lambda *_: SimpleNamespace(fetch=lambda *_: result))
    probe = service.test_source_connection('yahoo')
    assert probe['status'] == 'partial'
    assert '部分' in probe['message']
