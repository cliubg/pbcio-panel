from app.custom.pbcio.service import _NATIVE_PIPELINE_DATASETS, ResearchService
from app.jobs.daily_pipeline import _pipeline_receipt


class FakeJobStore:
    def __init__(self, jobs):
        self.jobs = jobs

    def recent_snapshot(self, limit=20):
        return {"active_id": None, "jobs": self.jobs[:limit]}

    def get(self, job_id):
        return next((job for job in self.jobs if job["id"] == job_id), None)


def receipt(rows=None, latest=None):
    rows = rows or {dataset: index + 1 for index, dataset in enumerate(_NATIVE_PIPELINE_DATASETS)}
    latest = latest or {dataset: "2026-12-11" for dataset in _NATIVE_PIPELINE_DATASETS}
    return _pipeline_receipt(
        job_id="pipeline-1",
        target_date="2026-12-11",
        status="succeeded",
        operation="pipeline",
        rows=rows,
        latest_dates=latest,
        checked_at="2026-12-11T15:35:00+08:00",
    )


def test_pipeline_receipt_carries_required_dataset_fields():
    value = receipt()
    assert value["job_id"] == "pipeline-1"
    assert value["target_date"] == "2026-12-11"
    assert value["status"] == "succeeded"
    assert value["operation"] == "pipeline"
    for dataset in _NATIVE_PIPELINE_DATASETS:
        entry = value["datasets"][dataset]
        assert entry["rows_received"] >= 1
        assert entry["latest_date"] == "2026-12-11"
        assert entry["error_category"] is None


def test_sources_projects_pipeline_receipt_as_single_way_dataset_health(tmp_path, monkeypatch):
    job = {
        "id": "pipeline-1",
        "status": "succeeded",
        "started_at": "2026-12-11T15:30:00+00:00",
        "finished_at": "2026-12-11T15:35:00+00:00",
        "error": None,
        "result": {"pipeline_receipt": receipt()},
        "log": [],
    }
    monkeypatch.setattr("app.services.pipeline_jobs.job_store", FakeJobStore([job]))
    service = ResearchService(tmp_path)

    health = service.sources()["native_pipeline_health"]

    assert set(health) == set(_NATIVE_PIPELINE_DATASETS)
    for dataset, entry in health.items():
        assert entry["job_id"] == "pipeline-1"
        assert entry["status"] == "succeeded"
        assert entry["target_date"] == "2026-12-11"
        assert entry["rows_received"] == receipt()["datasets"][dataset]["rows_received"]
        assert entry["latest_date"] == "2026-12-11"
        assert entry["error_category"] is None
        assert entry["checked_at"] == "2026-12-11T15:35:00+00:00"
        assert entry["projection_source"] == "pipeline_job_receipt"
    stored = service.store.root / "source_health" / "native_pipeline.json"
    assert stored.exists()


def test_missing_success_receipt_is_projection_error_not_success(tmp_path, monkeypatch):
    job = {
        "id": "pipeline-2",
        "status": "succeeded",
        "started_at": "2026-12-11T15:30:00+00:00",
        "finished_at": "2026-12-11T15:35:00+00:00",
        "error": None,
        "result": {},
        "log": [
            {"stage": "pipeline_mode", "msg": "pipeline"},
            {"stage": "sync_daily", "msg": "done"},
        ],
    }
    monkeypatch.setattr("app.services.pipeline_jobs.job_store", FakeJobStore([job]))
    service = ResearchService(tmp_path)

    health = service.sources()["native_pipeline_health"]

    assert {entry["status"] for entry in health.values()} == {"projection_error"}
    assert {entry["error_category"] for entry in health.values()} == {"missing_pipeline_receipt"}


def test_failed_pipeline_job_keeps_original_error_for_every_dataset(tmp_path, monkeypatch):
    job = {
        "id": "pipeline-3",
        "status": "failed",
        "started_at": "2026-12-11T15:30:00+00:00",
        "finished_at": "2026-12-11T15:34:00+00:00",
        "error": "scheduled daily_pipeline failed: network timeout",
        "result": None,
        "log": [
            {"stage": "pipeline_mode", "msg": "pipeline"},
            {"stage": "sync_daily", "msg": "failed"},
        ],
    }
    monkeypatch.setattr("app.services.pipeline_jobs.job_store", FakeJobStore([job]))
    service = ResearchService(tmp_path)

    health = service.sources()["native_pipeline_health"]

    assert {entry["status"] for entry in health.values()} == {"failed"}
    assert {entry["error_category"] for entry in health.values()} == {"pipeline_failed"}
    assert all("network timeout" in entry["error"] for entry in health.values())
    assert all(entry["job_id"] == "pipeline-3" for entry in health.values())


def test_repair_job_receipt_does_not_replace_pipeline_health(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    health_path = service.store.root / "source_health" / "native_pipeline.json"
    health_path.parent.mkdir(parents=True, exist_ok=True)
    health_path.write_text('{"daily": {"status": "succeeded", "job_id": "pipeline-old"}}', encoding="utf-8")
    repair_job = {
        "id": "repair-1",
        "status": "succeeded",
        "started_at": "2026-12-11T15:30:00+00:00",
        "finished_at": "2026-12-11T15:35:00+00:00",
        "error": None,
        "result": {"pipeline_receipt": {**receipt(), "operation": "repair"}},
        "log": [{"stage": "pipeline_mode", "msg": "repair"}],
    }
    monkeypatch.setattr("app.services.pipeline_jobs.job_store", FakeJobStore([repair_job]))

    health = service.sources()["native_pipeline_health"]

    assert health == {"daily": {"status": "succeeded", "job_id": "pipeline-old"}}


def test_projection_failure_is_reported_without_breaking_sources(tmp_path, monkeypatch):
    class BrokenJobStore:
        def recent_snapshot(self, limit=20):
            raise RuntimeError("job store unavailable")

        def get(self, job_id):
            return None

    monkeypatch.setattr("app.services.pipeline_jobs.job_store", BrokenJobStore())
    service = ResearchService(tmp_path)

    result = service.sources()

    assert "_projection_error" in result["native_pipeline_health"]
    assert result["native_pipeline_health"]["_projection_error"]["status"] == "projection_error"
