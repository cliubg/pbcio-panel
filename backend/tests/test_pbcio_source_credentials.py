import json
from types import SimpleNamespace

import pytest

from app import secrets_store
from app.custom.pbcio.service import ResearchService
from app.custom.pbcio.store import write_json
from app.data_providers.pbcio import FetchResult, SourceError


def capture_provider(monkeypatch, captured, on_fetch=None):
    def create(name, config):
        captured.append(config)

        def fetch(dataset, params):
            if on_fetch:
                on_fetch()
            return FetchResult([{'symbol': 'DGS2', 'date': '2026-01-02', 'value': .03, 'unit': 'ratio'}], name)

        return SimpleNamespace(fetch=fetch)

    monkeypatch.setattr('app.data_providers.pbcio.create_provider', create)


def test_saving_research_credentials_uses_the_native_store_and_preserves_masked_edits(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.configure_source('fred', {'api_key': 'synthetic-first-key', 'api_key_env': 'TEST_FRED_FALLBACK', 'timeout': 7}, True)
    saved = service.config()['sources']['fred']
    assert 'synthetic-first-key' not in service.config_path.read_text()
    key = saved['credential_refs']['api_key']
    assert secrets_store.load(data_dir=tmp_path)[key] == 'synthetic-first-key'
    assert secrets_store.file_path(data_dir=tmp_path).stat().st_mode & 0o777 == 0o600
    service.configure_source('fred', {'api_key': '********', 'timeout': 9}, True)
    assert service.config()['sources']['fred']['credential_refs']['api_key'] == key
    source = next(row for row in service.sources()['sources'] if row['name'] == 'fred')
    assert source['config']['api_key'] == '********'
    assert source['credential_storage']['api_key'] == 'tsp'
    assert 'synthetic-first-key' not in json.dumps(source)
    captured = []
    capture_provider(monkeypatch, captured)
    service.collect({'source': 'fred', 'dataset': 'series', 'params': {'symbol': 'DGS2'}})
    assert captured[0]['api_key'] == 'synthetic-first-key'
    assert captured[0]['timeout'] == 9


def test_migration_previews_then_preserves_old_config_for_recovery_without_changing_routes(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    old = {'sources': {
        'fred': {'enabled': True, 'config': {'api_key': 'synthetic-old-key', 'api_key_env': 'TEST_FRED_KEY'}},
        'tushare': {'enabled': True, 'config': {'token': 'synthetic-old-token', 'token_keychain_service': 'test-service', 'token_keychain_account': 'test-account'}},
    }, 'routes': {'series': 'fred'}, 'schedules': [{'id': 'preserved', 'enabled': True}]}
    write_json(service.config_path, old, private=True)
    before = service.config_path.read_bytes()
    preview = service.migrate_source_credentials(dry_run=True)
    assert preview['migrated_fields'] == 2
    assert service.config_path.read_bytes() == before
    assert not secrets_store.file_path(data_dir=tmp_path).exists()
    applied = service.migrate_source_credentials(dry_run=False)
    backup = service.config_path.parent / 'credential_migrations' / (applied['backup_id'] + '.json')
    assert backup.read_bytes() == before
    assert backup.stat().st_mode & 0o777 == 0o600
    assert 'synthetic-old-key' not in service.config_path.read_text()
    assert 'synthetic-old-token' not in service.config_path.read_text()
    assert service.config()['routes']['series'] == 'fred'
    assert service.config()['schedules'] == old['schedules']
    assert service.config()['sources']['tushare']['config']['token_keychain_account'] == 'test-account'
    migrated = service.config_path.read_bytes()
    assert service.migrate_source_credentials(dry_run=False)['migrated_fields'] == 0
    assert service.config_path.read_bytes() == migrated
    service.config_path.write_bytes(backup.read_bytes())
    captured = []
    capture_provider(monkeypatch, captured)
    ResearchService(tmp_path).collect({'source': 'fred', 'dataset': 'series', 'params': {'symbol': 'DGS2'}})
    assert captured[0]['api_key'] == 'synthetic-old-key'


def test_failed_config_save_keeps_the_previous_active_credential(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.configure_source('fred', {'api_key': 'synthetic-stable-key'}, True)
    previous = service.config_path.read_bytes()

    def fail(path, *args, **kwargs):
        raise OSError('simulated config write failure')

    with monkeypatch.context() as patch:
        patch.setattr('app.custom.pbcio.service.write_json', fail)
        with pytest.raises(OSError):
            service.configure_source('fred', {'api_key': 'synthetic-rejected-key'}, True)
    assert service.config_path.read_bytes() == previous
    captured = []
    capture_provider(monkeypatch, captured)
    service.collect({'source': 'fred', 'dataset': 'series', 'params': {'symbol': 'DGS2'}})
    assert captured[0]['api_key'] == 'synthetic-stable-key'


def test_rotation_during_a_fetch_cannot_publish_using_the_previous_credential(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.configure_source('fred', {'api_key': 'synthetic-first-key'}, True)
    captured = []
    capture_provider(monkeypatch, captured, lambda: service.configure_source('fred', {'api_key': 'synthetic-second-key'}, True))
    with pytest.raises(SourceError) as error:
        service.collect({'source': 'fred', 'dataset': 'series', 'params': {'symbol': 'DGS2'}})
    assert error.value.category == 'configuration_changed'
    assert service.store.manifest()['generation'] == 0


def test_external_native_key_edit_during_fetch_cannot_publish_the_previous_connection(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.configure_source('fred', {'api_key': 'synthetic-first-key'}, True)
    ref = service.config()['sources']['fred']['credential_refs']['api_key']
    captured = []
    capture_provider(monkeypatch, captured, lambda: secrets_store.save({ref: 'synthetic-edited-key'}, data_dir=tmp_path))
    with pytest.raises(SourceError) as error:
        service.collect({'source': 'fred', 'dataset': 'series', 'params': {'symbol': 'DGS2'}})
    assert error.value.category == 'configuration_changed'
    assert service.store.manifest()['generation'] == 0


def test_research_instances_resolve_only_their_own_native_credential_store(tmp_path, monkeypatch):
    one, two = ResearchService(tmp_path / 'one'), ResearchService(tmp_path / 'two')
    one.configure_source('fred', {'api_key': 'synthetic-root-one'}, True)
    two.configure_source('fred', {'api_key': 'synthetic-root-two'}, True)
    captured = []
    capture_provider(monkeypatch, captured)
    for service in (one, two):
        service.collect({'source': 'fred', 'dataset': 'series', 'params': {'symbol': 'DGS2'}})
    assert [item['api_key'] for item in captured] == ['synthetic-root-one', 'synthetic-root-two']


def test_missing_reference_is_visible_and_does_not_silently_fetch_without_its_key(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.configure_source('fred', {'api_key': 'synthetic-required-key'}, True)
    ref = service.config()['sources']['fred']['credential_refs']['api_key']
    secrets_store.clear(ref, data_dir=tmp_path)
    source = next(row for row in service.sources()['sources'] if row['name'] == 'fred')
    assert source['credential_storage']['api_key'] == 'missing'
    captured = []
    capture_provider(monkeypatch, captured)
    with pytest.raises(SourceError) as error:
        service.collect({'source': 'fred', 'dataset': 'series', 'params': {'symbol': 'DGS2'}})
    assert error.value.category == 'configuration'
    assert captured == []


def test_clearing_a_saved_key_preserves_explicit_environment_and_keychain_fallbacks(tmp_path):
    service = ResearchService(tmp_path)
    service.configure_source('tushare', {'token': 'synthetic-key', 'token_env': 'TEST_TOKEN', 'token_keychain_service': 'test-service', 'token_keychain_account': 'test-account'}, True)
    service.configure_source('tushare', {'token': ''}, True)
    source = next(row for row in service.sources()['sources'] if row['name'] == 'tushare')
    assert 'token' not in service.config()['sources']['tushare']['credential_refs']
    assert source['credential_storage']['token'] == 'environment'
    assert source['config']['token_keychain_account'] == 'test-account'
