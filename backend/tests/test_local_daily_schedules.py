import json
import sqlite3
from datetime import date

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.engine_job_records import recovery_router
from app.config import settings
from app.custom.assistant.engine_research import get_engine_research
from app.custom.assistant.tools import ToolContext
from app.data_providers.adjustment import AdjustmentWindow
from app.services import heavy_job_limiter
from app.services.engine_jobs.local_snapshot_manager import LocalDailySnapshotManager
from app.services.engine_jobs.storage import JobStore
from app.services.kline_sync import _merge_adj_factor_store
from app.tickflow.repository import DataStore, KlineRepository


@pytest.fixture
def local_workbench(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(heavy_job_limiter, "_memory_admission_ok", lambda: True)
    data = DataStore(tmp_path)
    repo = KlineRepository(data)
    jobs = JobStore(tmp_path)
    app = FastAPI()
    app.state.engine_job_archive = jobs
    app.state.local_daily_snapshot_manager = LocalDailySnapshotManager(jobs, repo, autostart=False)
    app.include_router(recovery_router())
    try:
        with TestClient(app) as client:
            yield app, client, jobs, repo
    finally:
        app.state.local_daily_snapshot_manager.shutdown()
        data.close()


def publish(repo, *days, price=10.0):
    repo.append_daily(pl.DataFrame({
        "symbol": ["600000.SH"] * len(days),
        "date": list(days),
        **{column: [price] * len(days) for column in ("open", "high", "low", "close")},
        "volume": [1000.0] * len(days),
        "amount": [500000.0] * len(days),
    }))


def factors(repo, end=date(2025, 7, 3)):
    root = repo.store.data_dir / "adj_factor"
    events = pl.DataFrame({
        "symbol": ["600000.SH"], "trade_date": [date(2025, 6, 30)], "ex_factor": [2.0],
    })
    start = date(2025, 6, 28)
    universe = frozenset({"600000.SH"})
    _merge_adj_factor_store(
        root / "all.parquet", events, provider="fixture",
        window=AdjustmentWindow(start, end, end, universe, universe),
    )


def start(client, key="近期日K"):
    base = "/api/engine-jobs/schedules"
    added = client.post(base + "/local-daily", json={
        "schedule_key": key, "symbols": ["600000.SH"], "window_days": 3,
    })
    assert added.status_code == 200, added.text
    schedule = added.json()
    assert not schedule["enabled"]
    uri = base + "/" + schedule["schedule_id"]
    active = client.post(uri + "/enabled", json={"enabled": True})
    assert active.status_code == 200 and active.json()["enabled"]
    return uri


def test_free_host_local_schedule_waits_then_captures_and_catches_up(local_workbench):
    app, api, jobs, repo = local_workbench
    manager = app.state.local_daily_snapshot_manager
    first, second, third = (date(2025, 7, day) for day in (1, 2, 3))
    publish(repo, first)
    uri = start(api)
    # Today and an incomplete local raw/factor pair each leave the queue empty.
    assert not manager.run_scheduled(today=first)
    assert not manager.run_scheduled(today=second)
    assert not jobs.list()
    pending = api.get(uri + "/deliveries").json()["items"]
    assert pending[0]["status"] == "pending" and pending[0]["trading_date"] == "2025-07-01"
    assert api.get(uri).json()["last_error"]["code"] == "WAITING_LOCAL_ARCHIVE"
    factors(repo)
    assert manager.run_scheduled(today=second)
    assert manager.run_once()
    deliveries = api.get(uri + "/deliveries").json()["items"]
    job_id = deliveries[0]["job_id"]
    snapshot = api.get(f"/api/engine-jobs/{job_id}/snapshots/prices").json()
    assert snapshot["backtest"]["end"] == "2025-07-01"
    context = ToolContext.build(
        engine_job_store=jobs, local_daily_snapshot_manager=manager,
        engine_research={"view": "schedules", "schedule_id": uri.split("/")[-1]},
    )
    assistant = get_engine_research({}, context)
    assert assistant["schedule"]["last_cutoff"] == "2025-07-01"
    assert assistant["schedule"]["execution_available"] is True
    assert assistant["deliveries"][0]["job_id"] == job_id
    assert not manager.run_scheduled(today=second)

    assert api.post(uri + "/enabled", json={"enabled": False}).status_code == 200
    publish(repo, second, third)
    assert not manager.run_scheduled(today=date(2025, 7, 4))
    assert api.post(uri + "/enabled", json={"enabled": True}).status_code == 200
    assert manager.run_scheduled(today=date(2025, 7, 4))
    assert manager.run_once()
    assert manager.run_scheduled(today=date(2025, 7, 4))
    assert manager.run_once()
    assert not manager.run_scheduled(today=date(2025, 7, 4))
    assert [item["trading_date"] for item in api.get(uri + "/deliveries").json()["items"]] == [
        "2025-07-03", "2025-07-02", "2025-07-01",
    ]
    assert len(jobs.list(local_daily=True)) == 3


def test_local_schedule_waits_for_verified_factors_across_restart(local_workbench):
    app, api, jobs, repo = local_workbench
    manager = app.state.local_daily_snapshot_manager
    end, today = date(2025, 7, 1), date(2025, 7, 2)
    publish(repo, end)
    factors(repo, end=date(2025, 6, 30))
    uri = start(api)

    assert not manager.run_scheduled(today=today)
    waiting = api.get(uri + "/deliveries").json()["items"][0]
    assert waiting["status"] == "pending"
    assert waiting["error"]["code"] == "WAITING_FACTOR_COVERAGE"
    assert api.get(uri).json()["last_cutoff"] is None
    assert jobs.list() == []

    assert manager.shutdown()
    manager = LocalDailySnapshotManager(jobs, repo, autostart=False)
    app.state.local_daily_snapshot_manager = manager
    assert not manager.run_scheduled(today=today)
    assert api.get(uri + "/deliveries").json()["items"] == [waiting]

    factors(repo, end=end)
    assert manager.run_scheduled(today=today)
    assert manager.run_once()
    delivery = api.get(uri + "/deliveries").json()["items"][0]
    assert delivery["delivery_id"] == waiting["delivery_id"]
    assert delivery["status"] == "submitted" and delivery["error"] is None
    snapshot = api.get(f"/api/engine-jobs/{delivery['job_id']}/snapshots/prices").json()
    assert snapshot["backtest"]["end"] == "2025-07-01"
    assert not manager.run_scheduled(today=today)
    assert len(jobs.list()) == 1


def test_local_schedule_recovers_the_job_when_delivery_commit_was_interrupted(local_workbench, monkeypatch):
    app, api, jobs, repo = local_workbench
    manager = app.state.local_daily_snapshot_manager
    publish(repo, date(2025, 7, 1))
    factors(repo)
    uri = start(api)

    def interrupted(*_args, **_kwargs):
        raise OSError("write interrupted after enqueue")

    monkeypatch.setattr(manager.schedules, "submitted", interrupted)
    with pytest.raises(OSError, match="write interrupted"):
        manager.run_scheduled(today=date(2025, 7, 2))
    existing = jobs.list()[0]["job_id"]
    assert manager.shutdown()
    manager = LocalDailySnapshotManager(jobs, repo, autostart=False)
    app.state.local_daily_snapshot_manager = manager
    assert manager.run_scheduled(today=date(2025, 7, 2))
    assert api.get(uri + "/deliveries").json()["items"][0]["job_id"] == existing
    assert len(jobs.list()) == 1


def test_local_schedule_replaces_stale_input_without_skipping_the_trading_day(local_workbench):
    app, api, jobs, repo = local_workbench
    manager = app.state.local_daily_snapshot_manager
    first, second, today = (date(2025, 7, day) for day in (1, 2, 3))
    publish(repo, first)
    factors(repo)
    uri = start(api)
    assert manager.run_scheduled(today=second)
    previous = api.get(uri + "/deliveries").json()["items"][0]
    publish(repo, first, second, price=11.0)
    assert not manager.run_scheduled(today=today)
    assert manager.run_once()
    prior_job = jobs.get(previous["job_id"])
    assert prior_job["status"] == "failed"
    assert prior_job["nodes"]["prices.snapshot"]["attempts"][-1]["error"]["code"] == "DATA_CONFLICT"

    assert manager.run_scheduled(today=today)
    retried = api.get(uri + "/deliveries").json()["items"][0]
    assert retried["delivery_id"] == previous["delivery_id"]
    assert retried["job_id"] != previous["job_id"]
    assert retried["previous_job_ids"] == [previous["job_id"]]
    assert manager.run_once()
    assert jobs.get(retried["job_id"])["status"] == "succeeded"
    assert manager.run_scheduled(today=today)
    following = api.get(uri + "/deliveries").json()["items"][0]
    assert following["trading_date"] == second.isoformat()


def test_host_listing_preserves_archived_engine_schedule_without_making_it_runnable(local_workbench):
    _, api, jobs, _ = local_workbench
    legacy_id = "a" * 64
    schedule = {
        "schedule_id": legacy_id, "enabled": True, "created_at": "2025-07-01T10:00:00+00:00",
        "request": {"schedule_key": "旧间隔任务", "trigger": {"kind": "interval", "interval_seconds": 900}},
    }
    with sqlite3.connect(jobs.path("schedules.sqlite3")) as db:
        db.execute("CREATE TABLE schedules (id TEXT PRIMARY KEY, state TEXT NOT NULL)")
        db.execute("INSERT INTO schedules VALUES (?,?)", (legacy_id, json.dumps(schedule)))
    uri = start(api)
    response = api.get("/api/engine-jobs/schedules")
    assert response.status_code == 200
    assert response.json()["local_daily_available"]
    available = {item["schedule_id"]: item for item in response.json()["items"]}
    assert available[legacy_id]["execution_available"] is False
    assert available[uri.split("/")[-1]]["kind"] == "local_daily"
    assert api.post(f"/api/engine-jobs/schedules/{legacy_id}/enabled", json={"enabled": True}).status_code == 503
