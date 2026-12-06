from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.pbcio import routes
from app.custom.pbcio.jobs import ResearchJobs
from app.custom.pbcio.service import ResearchService
from app.custom.pbcio.store import write_json


def test_job_summary_is_opt_in_and_detail_keeps_the_complete_receipt(tmp_path, monkeypatch):
    worker = ResearchJobs(tmp_path, lambda _: {'rows_received': 2, 'metadata': {'vendor_receipt': 'x' * 10000}}, lambda: [])
    job = worker.submit({'source': 'sample', 'dataset': 'daily', 'params': {'symbols': ['ONE.US', 'TWO.US']}})
    worker.run_one(job['id'])
    monkeypatch.setattr(routes, '_service', lambda _: SimpleNamespace(jobs=worker))
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as client:
        original = client.get('/api/custom/pbcio/jobs').json()['jobs'][0]
        summary = client.get('/api/custom/pbcio/jobs?summary=true').json()['jobs'][0]
        detail = client.get('/api/custom/pbcio/jobs/' + job['id']).json()['job']
    assert len(original['result']['metadata']['vendor_receipt']) == 10000
    assert 'vendor_receipt' not in summary['result']['metadata']
    assert summary['request']['params']['symbols_count'] == 2
    assert detail['result'] == original['result']


def test_credential_migration_defaults_to_preview_and_requires_the_native_management_guard(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    write_json(service.config_path, {'sources': {'fred': {'enabled': True, 'config': {'api_key': 'synthetic-legacy-key'}}}}, private=True)
    original = service.config_path.read_bytes()
    monkeypatch.setattr(routes, '_service', lambda _: service)
    monkeypatch.setattr('app.services.auth.is_configured', lambda: False)
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app, base_url='http://localhost', client=('127.0.0.1', 12345)) as client:
        preview = client.post('/api/custom/pbcio/sources/credentials/migrate', json={})
        assert preview.status_code == 200
        assert preview.json()['dry_run'] is True
        assert preview.json()['migrated_fields'] == 1
        assert service.config_path.read_bytes() == original
        blocked = client.post('/api/custom/pbcio/sources/credentials/migrate', json={'dry_run': False}, headers={'Origin': 'https://untrusted.example'})
        assert blocked.status_code == 403
        assert service.config_path.read_bytes() == original
        applied = client.post('/api/custom/pbcio/sources/credentials/migrate', json={'dry_run': False})
        assert applied.status_code == 200
        assert applied.json()['backup_id']
        assert 'synthetic-legacy-key' not in applied.text
        assert 'synthetic-legacy-key' not in service.config_path.read_text()
