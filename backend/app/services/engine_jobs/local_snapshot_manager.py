"""Run local daily captures in the existing bounded worker and research catalog."""

import logging
import sqlite3
import threading
from hashlib import sha256
from pathlib import Path

from app.backtest.local_daily_bundle import read_local_daily_bundle, write_local_daily_bundle
from app.backtest.worker import BacktestWorkerError, run_worker_task
from app.market_time import cn_today
from app.services.heavy_job_limiter import (
    HeavyJobCancelledError,
    HeavyJobLimitTimeoutError,
    shared_heavy_job_limiter,
)
from app.services.mining_process_lock import MiningProcessLock, MiningProcessLockError
from app.tickflow.local_daily import LocalDailyRevisionError
from app.tickflow.repository import DataStore, KlineRepository

from .artifact_records import ArtifactReference, read_document
from .local_snapshot_models import (
    LOCAL_DAILY_JOB,
    LOCAL_DAILY_STAGE,
    LocalDailyPlan,
    LocalDailyRequest,
)
from .storage import JobError, JobStore

logger = logging.getLogger(__name__)


class _CaptureCancellation:
    def __init__(self, manager, job_id):
        self.manager, self.job_id = manager, job_id

    def is_set(self):
        return self.manager.stopping.is_set() or self.manager.store.get(self.job_id)["cancel_requested"]


class LocalDailySnapshotManager:
    def __init__(self, store: JobStore, repo: KlineRepository, *, autostart=True):
        self.store, self.repo = store, repo
        self.owner = MiningProcessLock(store.path("local-daily-owner"))
        self.owner.acquire(role=LOCAL_DAILY_JOB)
        self.stopping = threading.Event()
        self.wake = threading.Event()
        self._dispatch = threading.Lock()
        self.thread = None
        if autostart:
            self.thread = threading.Thread(target=self._loop, name="pbcio-local-daily", daemon=True)
            self.thread.start()

    def submit(self, request: LocalDailyRequest):
        if self.stopping.is_set():
            raise JobError("UNAVAILABLE", "本地日线快照服务正在退出")
        existing = self.store.find_request(request.idempotency_key, local_daily=True)
        if existing is not None:
            if existing.request != request:
                raise JobError("DATA_CONFLICT", "相同请求已绑定其他证券或日期")
            return self.store.get(existing.plan_id)
        if request.end >= cn_today():
            raise ValueError("只可生成已经结束的交易日快照")
        revision = self.repo.local_daily_snapshot_revision(request.start, request.end)
        state = self.store.create(LocalDailyPlan(request=request, source_revision=revision))
        self.wake.set()
        return state

    def cancel(self, job_id):
        return self.store.cancel(job_id)

    def retry(self, job_id):
        state = self.store.retry(job_id)
        self.wake.set()
        return state

    def _loop(self):
        while not self.stopping.is_set():
            self.wake.clear()
            try:
                if self.run_once():
                    continue
            except (JobError, OSError, ValueError, sqlite3.Error):
                logger.warning("本地日线快照任务索引暂不可用，稍后重试")
            self.wake.wait(1)

    def shutdown(self, timeout=8):
        self.stopping.set()
        self.wake.set()
        if self.thread is not None:
            self.thread.join(timeout)
            if self.thread.is_alive():
                return False
        self.owner.release()
        return True

    def run_once(self):
        with self._dispatch:
            if self.stopping.is_set():
                return False
            jobs = self.store.list(active=True, local_daily=True, limit=128)
            if not jobs:
                return False
            state = jobs[-1]
            plan = self.store.plan(state["job_id"])
            stage = state["nodes"][LOCAL_DAILY_STAGE]
            if stage["status"] != "queued":
                return self._settle(plan, stage["attempts"][-1], interrupted=True)
            cancel = _CaptureCancellation(self, plan.plan_id)
            attempt = None
            try:
                with shared_heavy_job_limiter.slot("normal", cancel_event=cancel):
                    attempt = self.store.begin(plan.plan_id, LOCAL_DAILY_STAGE)
                    token = attempt["token"]
                    task = {"kind": LOCAL_DAILY_JOB, "data_dir": str(self.store.data_dir),
                            "job_id": plan.plan_id, "token": token}

                    def progress(payload):
                        self.store.progress(plan.plan_id, LOCAL_DAILY_STAGE, token, payload)

                    result = run_worker_task(task, progress, cancel, timeout_seconds=120)
                    return self._settle(plan, attempt, metrics=result.get("worker"))
            except (HeavyJobCancelledError, HeavyJobLimitTimeoutError):
                return False
            except BacktestWorkerError as exc:
                if attempt is None:
                    raise
                return self._settle(plan, attempt, error={"code": exc.code, "message": str(exc)})
            except JobError as exc:
                if attempt is None and exc.code == "STATE_CONFLICT":
                    return False
                raise

    def _settle(self, plan, attempt, *, error=None, interrupted=False, metrics=None):
        job_id, token, number = plan.plan_id, attempt["token"], attempt["number"]
        attempt_dir = self.store.attempt_directory(job_id, LOCAL_DAILY_STAGE, number)
        lock = MiningProcessLock(attempt_dir)
        try:
            lock.acquire(role="local-daily-recovery")
        except MiningProcessLockError:
            return False
        try:
            state, _ = self.store.current(job_id, LOCAL_DAILY_STAGE, token)
            relative = f"jobs/{job_id}/{LOCAL_DAILY_STAGE}/{number}/output"
            directory = self.store.path(relative)
            manifest = self.store.path(relative, "bundle.json")
            if manifest.is_file():
                try:
                    read_local_daily_bundle(directory, plan, verify_files=True)
                    artifact = ArtifactReference(
                        kind="snapshot", identity=sha256(read_document(manifest)).hexdigest(), path=relative,
                    )
                except JobError as exc:
                    error = {"code": exc.code, "message": str(exc)}
                else:
                    self.store.finish(job_id, LOCAL_DAILY_STAGE, token, "succeeded",
                                      artifact=artifact.model_dump(mode="json"), metrics=metrics)
                    return True
            status = "interrupted" if interrupted or self.stopping.is_set() else "failed"
            if state["cancel_requested"]:
                status = "cancelled"
            if error is None and status != "cancelled":
                error = {"code": "WORKER_INTERRUPTED" if status == "interrupted" else "ARTIFACT_CORRUPT"}
            self.store.finish(job_id, LOCAL_DAILY_STAGE, token, status, error=error, metrics=metrics)
            return True
        finally:
            lock.release()


def capture_worker_entry(task, event_queue, cancellation):
    """Only the common worker supervisor may invoke this persisted attempt."""
    store = JobStore(Path(task["data_dir"]))
    job_id, token = task["job_id"], task["token"]
    lock = None
    data = None
    try:
        plan = store.plan(job_id)
        state, attempt = store.current(job_id, LOCAL_DAILY_STAGE, token)
        attempt_dir = store.attempt_directory(job_id, LOCAL_DAILY_STAGE, attempt["number"])
        lock = MiningProcessLock(attempt_dir)
        lock.acquire(role=LOCAL_DAILY_JOB)
        if cancellation.is_set() or state["cancel_requested"]:
            raise JobError("CANCELLED", "本地日线快照已取消")
        data = DataStore(store.data_dir, defer_database=True)
        repository = KlineRepository(data)
        request = plan.request
        event_queue.put({"type": "progress", "payload": {"done": 0, "total": 2, "phase": "reading"}})
        inputs = repository.read_local_daily_snapshot(
            list(request.symbols), request.start, request.end, expected_revision=plan.source_revision,
        )
        current, _ = store.current(job_id, LOCAL_DAILY_STAGE, token)
        if cancellation.is_set() or current["cancel_requested"]:
            raise JobError("CANCELLED", "本地日线快照已取消")
        event_queue.put({"type": "progress", "payload": {"done": 1, "total": 2, "phase": "publishing"}})
        output = store.path(f"jobs/{job_id}/{LOCAL_DAILY_STAGE}/{attempt['number']}/output")
        write_local_daily_bundle(output, plan, inputs)
        event_queue.put({"type": "result", "payload": {}})
    except JobError as exc:
        event_queue.put({"type": "error", "code": exc.code, "message": str(exc)})
    except LocalDailyRevisionError as exc:
        event_queue.put({"type": "error", "code": "DATA_CONFLICT", "message": str(exc)})
    except ValueError as exc:
        event_queue.put({"type": "error", "code": "INVALID_INPUT", "message": str(exc)})
    except (OSError, MiningProcessLockError, sqlite3.Error):
        event_queue.put({"type": "error", "code": "UNAVAILABLE", "message": "快照工作区暂不可用"})
    finally:
        if data is not None:
            data.close()
        if lock is not None:
            lock.release()
