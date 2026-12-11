import json
from types import SimpleNamespace

import pytest

from app.custom.pbcio.service import _NATIVE_PIPELINE_DATASETS, ResearchService
from app.jobs.daily_pipeline import PipelineStageError, _pipeline_receipt


class FakeJobStore:
    def __init__(self, jobs):
        self.jobs = jobs

    def recent_snapshot(self, limit=20):
        return {"active_id": None, "jobs": self.jobs[:limit]}

    def get(self, job_id):
        return next((job for job in self.jobs if job["id"] == job_id), None)


def receipt(rows=None, latest=None, stage_state=None, status="succeeded", operation="pipeline"):
    rows = rows or {dataset: index + 1 for index, dataset in enumerate(_NATIVE_PIPELINE_DATASETS)}
    latest = latest or {dataset: "2026-12-11" for dataset in _NATIVE_PIPELINE_DATASETS}
    return _pipeline_receipt(
        job_id="pipeline-1",
        target_date="2026-12-11",
        status=status,
        operation=operation,
        rows=rows,
        latest_dates=latest,
        checked_at="2026-12-11T15:35:00+08:00",
        stage_state=stage_state,
    )


def test_pipeline_receipt_carries_required_dataset_fields():
    value = receipt()
    assert value["job_id"] == "pipeline-1"
    assert value["target_date"] == "2026-12-11"
    assert value["status"] == "succeeded"
    assert value["operation"] == "pipeline"
    for dataset in _NATIVE_PIPELINE_DATASETS:
        entry = value["datasets"][dataset]
        assert entry["status"] == "succeeded"
        assert entry["rows_received"] >= 1
        assert entry["latest_date"] == "2026-12-11"
        assert entry["error_category"] is None
        assert entry["error"] is None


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


def test_failed_pipeline_job_without_receipt_is_projection_error(tmp_path, monkeypatch):
    """已进入 run_now 但拿不到回执的失败: 不得沿用旧成功, 也不得把五个 Dataset
    一并标 failed —— 显示 projection_error 并保留原始错误。"""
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

    assert {entry["status"] for entry in health.values()} == {"projection_error"}
    assert {entry["error_category"] for entry in health.values()} == {"missing_pipeline_receipt"}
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


# ===== 1. Dataset 级独立状态 =====


def test_receipt_expresses_skipped_failed_partial_from_stage_facts():
    value = receipt(
        status="failed",
        stage_state={
            "daily": {"status": "skipped", "error_category": "stage_disabled", "error": "A股日K拉取未启用"},
            "index_daily": {"status": "failed", "error_category": "index_sync", "error": "timeout"},
            "adj_factor": {"status": "partial", "error_category": "partial_sync", "error": "2 只失败"},
        },
    )
    datasets = value["datasets"]
    assert datasets["daily"]["status"] == "skipped"
    assert datasets["daily"]["error_category"] == "stage_disabled"
    assert datasets["index_daily"]["status"] == "failed"
    assert datasets["index_daily"]["error"] == "timeout"
    assert datasets["adj_factor"]["status"] == "partial"
    # 未涉及的 Dataset 不被连坐
    assert datasets["instruments"]["status"] == "succeeded"
    assert datasets["enriched"]["status"] == "succeeded"
    # job 聚合状态仍如实反映软失败
    assert value["status"] == "failed"


def test_receipt_marks_missing_and_stale_from_data_facts(monkeypatch):
    from app.services import trading_day

    latest = {
        "daily": None,
        "index_daily": "2026-12-10",
        "instruments": "2026-12-11",
        "adj_factor": "2026-12-10",
        "enriched": "2026-12-11",
    }
    monkeypatch.setattr(trading_day, "cached_verdict", lambda now=None: True)
    datasets = receipt(latest=latest)["datasets"]
    assert datasets["daily"]["status"] == "missing"
    assert datasets["daily"]["error_category"] == "missing_latest_date"
    # 市场节奏数据集落后目标日 → 真实 stale
    assert datasets["index_daily"]["status"] == "stale"
    assert datasets["index_daily"]["error_category"] == "stale_latest_date"
    # 事件驱动的复权因子/维表不按日必达, 落后不算 stale
    assert datasets["adj_factor"]["status"] == "succeeded"
    assert datasets["instruments"]["status"] == "succeeded"

    # 确认休市: 数据本就不该推进, 不判 stale
    monkeypatch.setattr(trading_day, "cached_verdict", lambda now=None: False)
    datasets = receipt(latest={key: "2026-12-10" for key in latest})["datasets"]
    assert datasets["daily"]["status"] == "succeeded"


def test_receipt_keeps_dataset_succeeded_when_no_new_rows():
    zeros = {dataset: 0 for dataset in _NATIVE_PIPELINE_DATASETS}
    value = receipt(rows=zeros)
    for dataset in _NATIVE_PIPELINE_DATASETS:
        assert value["datasets"][dataset]["status"] == "succeeded"
        assert value["datasets"][dataset]["rows_received"] == 0


def test_soft_failed_pipeline_job_does_not_rewrite_datasets(tmp_path, monkeypatch):
    """非数据集软失败 (paper_settle 等): job 聚合 failed, 五个 Dataset 状态原样投影。"""
    soft = receipt(status="failed")
    job = {
        "id": "pipeline-soft",
        "status": "failed",
        "started_at": "2026-12-11T15:30:00+00:00",
        "finished_at": "2026-12-11T15:40:00+00:00",
        "error": "盘后管道部分阶段失败: paper_settle: boom",
        "result": {"pipeline_receipt": soft},
        "log": [{"stage": "pipeline_mode", "msg": "pipeline"}],
    }
    monkeypatch.setattr("app.services.pipeline_jobs.job_store", FakeJobStore([job]))
    service = ResearchService(tmp_path)

    health = service.sources()["native_pipeline_health"]

    assert {entry["status"] for entry in health.values()} == {"succeeded"}
    assert all(entry["job_id"] == "pipeline-soft" for entry in health.values())
    assert all(entry["error"] is None for entry in health.values())


def test_single_dataset_failure_only_marks_that_dataset(tmp_path, monkeypatch):
    failed = receipt(
        status="failed",
        stage_state={
            "index_daily": {"status": "failed", "error_category": "index_sync", "error": "index/etf sync: timeout"},
        },
    )
    job = {
        "id": "pipeline-index",
        "status": "failed",
        "started_at": "2026-12-11T15:30:00+00:00",
        "finished_at": "2026-12-11T15:40:00+00:00",
        "error": "盘后管道部分阶段失败: index/etf sync: timeout",
        "result": {"pipeline_receipt": failed},
        "log": [{"stage": "pipeline_mode", "msg": "pipeline"}],
    }
    monkeypatch.setattr("app.services.pipeline_jobs.job_store", FakeJobStore([job]))
    service = ResearchService(tmp_path)

    health = service.sources()["native_pipeline_health"]

    assert health["index_daily"]["status"] == "failed"
    assert health["index_daily"]["error_category"] == "index_sync"
    for dataset in set(_NATIVE_PIPELINE_DATASETS) - {"index_daily"}:
        assert health[dataset]["status"] == "succeeded", dataset


def test_archived_receipt_survives_failed_job_without_result(tmp_path, monkeypatch):
    """job_store.fail() 丢弃 result 时, 归档回执仍提供 Dataset 级事实。"""
    archived = receipt(
        status="failed",
        stage_state={
            "index_daily": {"status": "failed", "error_category": "index_sync", "error": "index/etf sync: timeout"},
        },
    )
    archive_dir = tmp_path / "pipeline_receipt"
    archive_dir.mkdir(parents=True)
    (archive_dir / "pipeline-arch.json").write_text(
        json.dumps(archived, ensure_ascii=False), encoding="utf-8",
    )
    job = {
        "id": "pipeline-arch",
        "status": "failed",
        "started_at": "2026-12-11T15:30:00+00:00",
        "finished_at": "2026-12-11T15:40:00+00:00",
        "error": "盘后管道部分阶段失败: index/etf sync: timeout",
        "result": None,
        "log": [{"stage": "pipeline_mode", "msg": "pipeline"}],
    }
    monkeypatch.setattr("app.services.pipeline_jobs.job_store", FakeJobStore([job]))
    service = ResearchService(tmp_path)

    health = service.sources()["native_pipeline_health"]

    assert health["index_daily"]["status"] == "failed"
    assert health["index_daily"]["error_category"] == "index_sync"
    assert health["daily"]["status"] == "succeeded"
    assert health["daily"]["error"] is None


# ===== 3. 执行前失败可识别 =====


def test_pre_run_pipeline_failure_is_not_masked_by_older_success(tmp_path, monkeypatch):
    older = {
        "id": "pipeline-old",
        "status": "succeeded",
        "started_at": "2026-12-11T15:30:00+00:00",
        "finished_at": "2026-12-11T15:35:00+00:00",
        "error": None,
        "result": {"pipeline_receipt": receipt()},
        "log": [],
    }
    pre_run_failed = {
        "id": "pipeline-prerun",
        "status": "failed",
        "started_at": None,
        "finished_at": "2026-12-11T16:00:00+00:00",
        "error": "已有数据任务在运行(或上一次任务卡死未结束),请稍后再试",
        "result": None,
        "log": [{"stage": "init", "msg": "daily_pipeline"}],
    }
    monkeypatch.setattr("app.services.pipeline_jobs.job_store", FakeJobStore([older, pre_run_failed]))
    service = ResearchService(tmp_path)

    health = service.sources()["native_pipeline_health"]

    assert {entry["status"] for entry in health.values()} == {"projection_error"}
    assert {entry["error_category"] for entry in health.values()} == {"pipeline_failed_before_run"}
    assert all(entry["job_id"] == "pipeline-prerun" for entry in health.values())


def test_unconfirmed_failed_job_surfaces_projection_error_over_old_success(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    health_path = service.store.root / "source_health" / "native_pipeline.json"
    health_path.parent.mkdir(parents=True, exist_ok=True)
    health_path.write_text(
        '{"daily": {"status": "succeeded", "job_id": "pipeline-old"}}', encoding="utf-8",
    )
    older = {
        "id": "pipeline-old",
        "status": "succeeded",
        "started_at": "2026-12-11T15:30:00+00:00",
        "finished_at": "2026-12-11T15:35:00+00:00",
        "error": None,
        "result": {"pipeline_receipt": receipt()},
        "log": [],
    }
    unknown_failed = {
        "id": "job-unknown",
        "status": "failed",
        "started_at": None,
        "finished_at": "2026-12-11T16:00:00+00:00",
        "error": "已有数据任务在运行(或上一次任务卡死未结束),请稍后再试",
        "result": None,
        "log": [],
    }
    monkeypatch.setattr("app.services.pipeline_jobs.job_store", FakeJobStore([older, unknown_failed]))

    health = service.sources()["native_pipeline_health"]

    # 无法确认失败任务类型: 保留既有事实但必须可见地提示投影失败, 不得静默展示旧成功
    assert health["daily"]["status"] == "succeeded"
    error = health["_projection_error"]
    assert error["status"] == "projection_error"
    assert error["error_category"] == "unconfirmed_failed_job"
    assert error["job_id"] == "job-unknown"
    assert error["checked_at"] == "2026-12-11T16:00:00+00:00"
    assert "无法确认是否为管道作业" in error["error"]


# ===== run_now 级: 禁用阶段与非数据集软失败 =====


def _patch_pipeline_env(tmp_path, monkeypatch):
    from app.jobs import daily_pipeline
    from app.services import data_integrity, instrument_sync, preferences

    prefs = {
        "pipeline_pull_a_share": False,
        "pipeline_pull_index": False,
        "pipeline_pull_etf": False,
        "pipeline_regime_enabled": False,
        "minute_sync_enabled": False,
        "adj_factor_provider": "tickflow",
        "daily_data_provider": "tickflow",
    }
    monkeypatch.setattr(daily_pipeline.settings, "data_dir", tmp_path)
    monkeypatch.setattr(preferences, "load", lambda: dict(prefs))
    monkeypatch.setattr(instrument_sync, "sync_instruments", lambda *_: 0)
    monkeypatch.setattr(daily_pipeline, "_resolve_universe", lambda *_: [])
    monkeypatch.setattr(daily_pipeline, "_invalidate", lambda *_: None)
    monkeypatch.setattr(daily_pipeline, "_refresh_single_view", lambda *_: None)
    monkeypatch.setattr(daily_pipeline, "_refresh_views", lambda *_: None)
    monkeypatch.setattr(data_integrity, "scan_recent_integrity", lambda *_, **__: [])
    monkeypatch.setattr(daily_pipeline, "run_pipeline", lambda **_: 0)
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        latest_daily_date=lambda: None,
    )
    capset = SimpleNamespace(has=lambda key: False)
    return daily_pipeline, repo, capset


def test_disabled_pipeline_stages_mark_only_their_datasets_skipped(tmp_path, monkeypatch):
    daily_pipeline, repo, capset = _patch_pipeline_env(tmp_path, monkeypatch)

    result = daily_pipeline.run_now(repo, capset)

    datasets = result["pipeline_receipt"]["datasets"]
    # 禁用 A 股日K / 指数同步 / 复权因子: 只标各自 Dataset 为 skipped
    assert datasets["daily"]["status"] == "skipped"
    assert datasets["daily"]["error_category"] == "stage_disabled"
    assert datasets["index_daily"]["status"] == "skipped"
    assert datasets["adj_factor"]["status"] == "skipped"
    # 空库无数据如实报 missing, 不是 failed, 也不是被禁用阶段连坐
    assert datasets["instruments"]["status"] == "missing"
    assert datasets["enriched"]["status"] == "missing"
    # 没有软失败 → job 聚合状态成功
    assert result["stage_errors"] == []
    assert result["pipeline_receipt"]["status"] == "succeeded"
    assert "sync_adj" in result["skipped_stages"]
    assert "sync_index" in result["skipped_stages"]


def test_non_dataset_soft_failure_keeps_dataset_statuses_in_archived_receipt(tmp_path, monkeypatch):
    import app.strategy.paper as paper
    from app.services import pipeline_jobs

    daily_pipeline, repo, capset = _patch_pipeline_env(tmp_path, monkeypatch)
    monkeypatch.setattr(paper, "list_account_ids", lambda *_: ["acc-1"])
    monkeypatch.setattr(
        paper, "settle_day",
        lambda *_, **__: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    monkeypatch.setattr(
        pipeline_jobs, "job_store", SimpleNamespace(active_id=lambda: "softjob1"),
    )

    with pytest.raises(PipelineStageError) as excinfo:
        daily_pipeline.run_now(repo, capset)
    assert "paper_settle" in str(excinfo.value)

    archived = json.loads(
        (tmp_path / "pipeline_receipt" / "softjob1.json").read_text(encoding="utf-8"),
    )
    assert archived["status"] == "failed"
    assert archived["operation"] == "pipeline"
    # 非数据集软失败只影响 job 聚合状态, 不改写任何 Dataset
    for dataset in _NATIVE_PIPELINE_DATASETS:
        assert archived["datasets"][dataset]["status"] != "failed", dataset
    assert archived["datasets"]["daily"]["status"] == "skipped"
    assert archived["datasets"]["adj_factor"]["status"] == "skipped"
