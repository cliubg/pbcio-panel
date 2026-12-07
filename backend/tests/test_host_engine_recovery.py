import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_engine_job_store import plan

from app.services.engine_jobs.storage import JobStore


@pytest.mark.parametrize("failure", ["missing-package", "manager-startup"])
def test_cold_host_opens_old_research_jobs_when_engine_is_unavailable(tmp_path, failure):
    archived = plan(key="previous-workbench-run")
    store = JobStore(tmp_path)
    store.create(archived)
    script = """
import importlib.abc
import sys

failure, job_id = sys.argv[1:]
if failure == 'missing-package':
    class OfflineEngine(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, *args):
            if fullname.startswith('tivelo_'):
                raise ModuleNotFoundError('Engine not installed', name=fullname)
    sys.meta_path.insert(0, OfflineEngine())
else:
    from app.services.engine_jobs import manager
    def failed_start(_):
        raise OSError('Engine failed during startup')
    manager.EngineJobManager = failed_start

from fastapi.testclient import TestClient
from app.main import app

with TestClient(app, base_url='http://localhost', client=('127.0.0.1', 12345)) as client:
    runtime = client.get('/api/custom/pbcio/runtime')
    assert runtime.status_code == 200, runtime.text
    status = client.get('/api/engine-jobs').json()
    assert status['execution_available'] is False
    assert len(status['items']) == 1 and status['items'][0]['job_id'] == job_id
    assert status['items'][0]['status'] == 'queued'
    assert client.get(f'/api/engine-jobs/{job_id}/plan').json()['request']['idempotency_key'] == 'previous-workbench-run'
    assert client.get('/api/engine-jobs/schema').status_code == (503 if failure == 'missing-package' else 200)
    result = client.post('/api/engine-jobs/preview', json={'idempotency_key':'test-preview', 'nodes': [{'node_id':'one','run':'run','snapshot':'snapshot'}]})
    assert result.status_code == 503 and result.json()['detail']['code'] == 'UNAVAILABLE'
    assert app.state.engine_job_manager is None
    if failure == 'missing-package':
        assert not any(name.startswith('tivelo_') for name in sys.modules)
"""
    env = {
        key: value for key, value in os.environ.items()
        if not key.endswith(("_TOKEN", "_API_KEY", "_PASSWORD", "_SECRET"))
    }
    env["DATA_DIR"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, "-c", script, failure, archived.plan_id],
        cwd=Path(__file__).resolve().parents[1], env=env,
        capture_output=True, text=True, timeout=35, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert JobStore(tmp_path).get(archived.plan_id)["status"] == "queued"
