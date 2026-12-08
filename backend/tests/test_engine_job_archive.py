import hashlib
import json
import subprocess
import sys
from pathlib import Path

from test_engine_job_store import plan
from tivelo_contracts.artifacts import ArchiveContents, ArchiveFile, ResultArchive
from tivelo_contracts.base import canonical_bytes

from app.services.engine_jobs.models import ArtifactReference, ResearchReport
from app.services.engine_jobs.storage import JobStore


def test_job_records_survive_restart_without_engine_packages(tmp_path):
    store = JobStore(tmp_path)
    original = plan(key="archived-run")
    pinned = plan(key="pinned-run").model_copy(update={"plan_version": "1.5"})
    for data in (original, pinned):
        store.create(data)
        with store.connection() as connection:
            row = connection.execute("SELECT plan FROM job_catalog WHERE id=?", (data.plan_id,)).fetchone()
        assert row[0] == canonical_bytes(data)
    attempt = store.begin(original.plan_id, "one.validate")
    store.finish(original.plan_id, "one.validate", attempt["token"], "interrupted", error={"code": "WORKER_INTERRUPTED"})

    completed = plan(key="published-report")
    store.create(completed)
    output = store.path("results/output")
    output.mkdir(parents=True)
    files = []
    for name in sorted(("run-lock.json", "summary.json", "metrics.json", "orders.parquet", "equity.parquet",
                        "ledger.parquet", "diagnostic-events.parquet")):
        data = ("fixture-" + name).encode()
        (output / name).write_bytes(data)
        files.append(ArchiveFile(path=name, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                                 row_count=1 if name.endswith(".parquet") else None))
    manifest = ResultArchive.create(ArchiveContents(lock_id="b" * 64, files=tuple(files)))
    (output / "manifest.json").write_bytes(canonical_bytes(manifest))
    execution = ArtifactReference(kind="result", identity=manifest.archive_id, path="results/output")
    progress = [
        ("one.validate", ArtifactReference(kind="validation", identity="f" * 64, path="records/receipt.json")),
        ("one.execute", execution),
    ]
    for stage, artifact in progress:
        attempt = store.begin(completed.plan_id, stage)
        store.finish(completed.plan_id, stage, attempt["token"], "succeeded", artifact=artifact.model_dump())
    attempt = store.begin(completed.plan_id, "one.report")
    archived_report = ResearchReport(
        plan_id=completed.plan_id, node_id="one.report", execution=execution,
        summary={"title": "示例归档", "metrics": {"filled_orders": 2}},
    )
    report_path = store.attempt_directory(completed.plan_id, "one.report", attempt["number"]) / "report.json"
    report_path.parent.mkdir(parents=True)
    payload = canonical_bytes(archived_report)
    report_path.write_bytes(payload)
    report_artifact = ArtifactReference(
        kind="report", identity=hashlib.sha256(payload).hexdigest(), path=report_path.relative_to(store.root).as_posix(),
    )
    store.finish(completed.plan_id, "one.report", attempt["token"], "succeeded", artifact=report_artifact.model_dump())
    with store.transaction(completed.plan_id) as state:
        state["status"] = "succeeded"

    script = """
import importlib.abc
import json
import sys
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

class BlockEngines(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, *args):
        if fullname.startswith('tivelo_'):
            raise ImportError(f'Prohibited engine import: {fullname}')

sys.meta_path.insert(0, BlockEngines())
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.services.engine_jobs.storage import JobStore
from app.api.engine_job_records import router

directory, expected = sys.argv[1], json.loads(sys.argv[2])
store = JobStore(directory)
app = FastAPI()
app.include_router(router)
client = TestClient(app)
assert client.get('/api/engine-jobs').status_code == 503
app.state.engine_job_manager = SimpleNamespace(store=store)
old, pinned, completed = expected
listing = client.get('/api/engine-jobs')
assert listing.status_code == 200
assert {job['job_id'] for job in listing.json()['items']} == {old['id'], pinned['id'], completed['id']}
assert [job['job_id'] for job in store.list(active=True)] == [pinned['id']]
assert client.get('/api/engine-jobs/unknown').status_code == 404
for job in expected:
    result = client.get(f"/api/engine-jobs/{job['id']}/plan")
    assert result.status_code == 200 and result.json() == job['plan']
status = client.get(f"/api/engine-jobs/{old['id']}").json()
assert status['status'] == 'interrupted'
assert status['nodes']['one.validate']['attempts'][0]['error']['code'] == 'WORKER_INTERRUPTED'
assert store.cancel(pinned['id'])['status'] == 'cancelled'
with store.connection() as connection:
    connection.execute('UPDATE pinned_jobs SET plan=? WHERE id=?', (b'{}', pinned['id']))
corrupt = client.get(f"/api/engine-jobs/{pinned['id']}/plan")
assert corrupt.status_code == 409 and corrupt.json()['detail']['code'] == 'ARTIFACT_CORRUPT'
report_url = f"/api/engine-jobs/{completed['id']}/reports/one"
found_report = client.get(report_url)
assert found_report.status_code == 200 and found_report.json() == completed['report']
result_url = f"/api/engine-jobs/{completed['id']}/results/one.zip"
download = client.get(result_url)
assert download.status_code == 200, download.text
assert download.headers['cache-control'] == 'private, no-store'
assert int(download.headers['content-length']) == len(download.content)
with ZipFile(BytesIO(download.content)) as bundle:
    assert json.loads(bundle.read('report.json')) == completed['report']
    manifest = json.loads(bundle.read('output/manifest.json'))
    assert manifest['archive_id'] == completed['report']['execution']['identity']
    assert bundle.read('output/orders.parquet') == b'fixture-orders.parquet'
store.path('results/output/orders.parquet').write_bytes(b'fixture-orders.parqueu')
damaged_download = client.get(result_url)
assert damaged_download.status_code == 409 and damaged_download.json()['detail']['code'] == 'ARTIFACT_CORRUPT'
assert client.get(report_url).json() == completed['report']
assert client.get(f"/api/engine-jobs/{old['id']}/reports/one").status_code == 409
report_path = store.path(completed['report_path'])
original_report = report_path.read_text()
report_path.write_text(original_report.replace('示例归档', '核对用改动'))
corrupt_report = client.get(report_url)
assert corrupt_report.status_code == 409 and corrupt_report.json()['detail']['code'] == 'ARTIFACT_CORRUPT'
assert not any(name.startswith('tivelo_') for name in sys.modules)
"""
    expected = [{"id": data.plan_id, "plan": data.model_dump(mode="json")} for data in (original, pinned, completed)]
    expected[-1].update(report=archived_report.model_dump(mode="json"), report_path=report_artifact.path)
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path), json.dumps(expected)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
