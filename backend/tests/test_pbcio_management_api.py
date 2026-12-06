from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.pbcio import routes
from app.custom.pbcio.jobs import ResearchJobs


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
