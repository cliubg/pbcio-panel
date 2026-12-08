from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import ext_data
from app.api.screener import _load_ext_value_maps
from app.factors.ext_factors import ext_factor_ids, ext_string_fields
from app.services.ext_data import ExtConfigStore


@pytest.fixture
def client(tmp_path, monkeypatch):
    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    app.include_router(ext_data.router)
    monkeypatch.setattr(ext_data, '_refresh_views', lambda request: None)
    with TestClient(app) as http:
        yield http, tmp_path


def _config(primary_key):
    return {
        'id': 'manager_terms', 'label': '经理任期', 'mode': 'timeseries',
        'primary_key': primary_key,
        'fields': [
            {'name': 'symbol'}, {'name': 'manager_id'}, {'name': 'begin_date'},
            {'name': 'reported_share', 'dtype': 'float'},
        ],
    }


def _row(manager_id, share):
    return {'symbol': '000001.OF', 'manager_id': manager_id, 'begin_date': '2024-01-01', 'reported_share': share}


def test_relation_keeps_managers_in_partition_and_does_not_publish_scalar_fields(client):
    http, root = client
    key = ['symbol', 'manager_id', 'begin_date']
    created = http.post('/api/ext-data', json=_config(key))
    assert created.status_code == 200
    assert created.json()['primary_key'] == key
    endpoint = '/api/ext-data/manager_terms'
    first, second = _row('010', 0.15), _row('020', 0.2)
    assert http.post(endpoint + '/ingest', json={'date': '2026-01-12', 'rows': [first, second]}).status_code == 200
    updated = _row('010', 0.25)
    assert http.post(endpoint + '/ingest', json={'date': '2026-01-12', 'rows': [updated]}).status_code == 200
    result = http.get(endpoint + '/rows', params={'date': '2026-01-12', 'sort': 'manager_id'})
    assert result.status_code == 200
    assert result.json()['rows'] == [updated, second]
    assert result.json()['primary_key'] == key
    assert ExtConfigStore(root).get('manager_terms').primary_key == tuple(key)
    assert 'ext_manager_terms_reported_share' not in ext_factor_ids(root)
    assert 'ext_manager_terms_manager_id' not in ext_string_fields(root)
    assert http.get(endpoint + '/series', params={'field': 'reported_share'}).status_code == 400
    assert 'manager_terms' not in {row['id'] for row in http.get('/api/ext-data/schema-all').json()['items']}
    repository = SimpleNamespace(store=SimpleNamespace(data_dir=root, db=None))
    assert _load_ext_value_maps(repository, 'manager_terms.reported_share') == {}


def test_invalid_key_rejected_without_changing_previous_partition(client):
    http, _ = client
    assert http.post('/api/ext-data', json=_config(['manager_id', 'begin_date'])).status_code == 422
    key = ['symbol', 'manager_id', 'begin_date']
    assert http.post('/api/ext-data', json=_config(key)).status_code == 200
    endpoint = '/api/ext-data/manager_terms'
    ok = _row('010', 0.15)
    assert http.post(endpoint + '/ingest', json={'date': '2026-01-12', 'rows': [ok]}).status_code == 200
    previous = http.get(endpoint + '/rows').json()
    error = http.post(endpoint + '/ingest', json={'date': '2026-01-12', 'rows': [_row(' ', 0.9)]})
    assert error.status_code == 400
    assert http.put(endpoint, json={'primary_key': ['symbol', 'manager_id']}).status_code == 400
    assert http.get(endpoint + '/rows').json() == previous


def test_export_and_import_preserve_relation_identity(client):
    http, _ = client
    key = ['symbol', 'manager_id', 'begin_date']
    assert http.post('/api/ext-data', json=_config(key)).status_code == 200
    exported = http.get('/api/ext-data/manager_terms/config/export')
    assert exported.status_code == 200
    shared = http.post('/api/ext-data/config/import', data={'config_id': 'manager_terms_copy'},
                       files={'file': ('config.zip', exported.content)})
    assert shared.status_code == 200
    assert shared.json()['primary_key'] == key


def test_csv_keeps_leading_zero_in_text_key(client):
    http, _ = client
    assert http.post('/api/ext-data', json=_config(['symbol', 'manager_id', 'begin_date'])).status_code == 200
    csv = 'symbol,manager_id,begin_date,reported_share\n000001.OF,0010,2024-01-01,0.15\n'
    endpoint = '/api/ext-data/manager_terms'
    response = http.post(endpoint + '/upload', data={'snapshot_date': '2026-01-12'},
                         files={'file': ('manager.csv', csv.encode())})
    assert response.status_code == 200
    assert http.get(endpoint + '/rows').json()['rows'][0]['manager_id'] == '0010'
