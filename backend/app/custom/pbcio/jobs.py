"""Persistent, single-owner research collection jobs and restart-safe schedules."""
from __future__ import annotations

import atexit
import hashlib
import json
import logging
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.services.mining_process_lock import MiningProcessLock, MiningProcessLockError

from .store import now_iso, read_json, write_json

logger = logging.getLogger(__name__)
_ACTIVE = {"queued", "running"}


@dataclass(frozen=True)
class _ReceiptView:
    signature: tuple[int, int, int]
    ordered: tuple[dict, ...]
    by_request: dict[str, list[dict]]
    queued: tuple[dict, ...]


class ResearchJobs:
    def __init__(self, root: Path, execute: Callable[[dict], dict], schedules: Callable[[], list[dict]], on_tick: Callable[[], None] | None = None):
        self.root = root / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self._execute = execute
        self._schedules = schedules
        self._on_tick = on_tick
        self._last_tick = 0.0
        self._lock = threading.RLock()
        self._owner = MiningProcessLock(root / "worker")
        self._event = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._job_view: _ReceiptView | None = None

    def get(self, job_id: str) -> dict:
        if not job_id or not all(char in "0123456789abcdef-" for char in job_id):
            raise ValueError("无效的任务 ID")
        path = self.root / f"{job_id}.json"
        if not path.exists():
            raise KeyError("任务不存在")
        job = read_json(path, {})
        children = self._children(job)
        if children:
            counts = {status: sum(child.get("status") == status for child in children) for status in {child.get("status") for child in children}}
            job["child_progress"] = {"total": len(children), "active": sum(self._active(child) for child in children), "states": counts}
            job["child_jobs"] = [{key: child.get(key) for key in ("id", "status", "error", "finished_at")} for child in children]
        return job

    def _children(self, job: dict) -> list[dict]:
        ids = (job.get("result") or {}).get("child_job_ids", [])
        return [read_json(self.root / f"{job_id}.json", {"id": job_id, "status": "missing", "error": "子任务回执缺失"}) for job_id in ids[:10000]
                if isinstance(job_id, str) and job_id and all(char in "0123456789abcdef-" for char in job_id)]

    def _active(self, job: dict, depth: int = 0) -> bool:
        return job["status"] in _ACTIVE or (depth < 4 and any(self._active(child, depth + 1) for child in self._children(job)))

    def _receipt_view(self) -> _ReceiptView:
        with self._lock:
            stat = self.root.stat()
            signature = (stat.st_dev, stat.st_ino, stat.st_mtime_ns)
            # Publication atomically replaces a JSON file. Readers share the
            # current index and copy records before returning or editing them.
            cached = self._job_view
            if cached is None or cached.signature != signature:
                records = [read_json(path, {}) for path in self.root.glob("*.json")]
                records.sort(key=lambda row: row["created_at"], reverse=True)
                by_request: dict[str, list[dict]] = {}
                for record in records:
                    by_request.setdefault(record["identity"], []).append(record)
                queued = sorted((record for record in records if record["status"] == "queued"),
                                key=lambda job: (job["priority"], job["created_at"]))
                self._job_view = cached = _ReceiptView(signature, tuple(records), by_request, tuple(queued))
            return cached

    def list(self, limit: int = 100) -> list[dict]:
        return deepcopy(list(self._receipt_view().ordered[:limit]))

    def list_summaries(self, limit: int = 100) -> list[dict]:
        output = []
        for job in self._receipt_view().ordered[:limit]:
            request = job.get("request") or {}
            params = dict(request.get("params") or {})
            symbols = params.pop("symbols", None)
            if isinstance(symbols, list):
                params["symbols_count"] = len(symbols)
            original = job.get("result") or {}
            result = {key: original[key] for key in ("rows_received", "entities", "generation", "queued_jobs", "symbols") if key in original}
            metadata = original.get("metadata") or {}
            result["metadata"] = {key: metadata[key] for key in ("partial", "skipped", "reason") if key in metadata}
            if "child_job_ids" in original:
                result["child_job_count"] = len(original["child_job_ids"])
            summary = {key: job.get(key) for key in (
                "id", "priority", "status", "created_at", "started_at", "finished_at", "attempts", "error", "error_category", "retry_at",
            )}
            summary.update(request={"source": request.get("source"), "dataset": request.get("dataset"), "params": params}, result=result if job.get("result") is not None else None)
            output.append(summary)
        return deepcopy(output)

    def latest_market_date_checks(self, source: str, dataset: str, dates: set[str]) -> dict[str, tuple[str, dict]]:
        checks: dict[str, tuple[str, dict]] = {}
        for job in self._receipt_view().ordered:
            request = job["request"]
            if request.get("source") != source or request.get("dataset") != dataset:
                continue
            params = request.get("params") or {}
            day = params.get("date")
            status = job["status"]
            if (not isinstance(day, str) or day not in dates or day in checks or params.get("symbol")
                    or params.get("symbols") or params.get("all_symbols") or params.get("only_pending_valuation_dates")):
                continue
            result = job.get("result") or {}
            metadata = result.get("metadata") or {}
            checks[day] = (status, {key: metadata.get(key) for key in (
                "observation_kind", "valuation_start", "valuation_end", "raw_record_count",
            )})
            if len(checks) == len(dates):
                break
        return checks

    def submit(self, request: dict, *, priority: int = 1) -> dict:
        return self.submit_many([request], priority=priority)[0]

    def submit_many(self, requests: list[dict], *, priority: int = 1, reuse_succeeded: bool = False) -> list[dict]:
        requests = [json.loads(json.dumps(request, allow_nan=False)) for request in requests]
        jobs: list[dict] = []
        added: dict[str, dict] = {}
        with self._lock:
            try:
                index = self._receipt_view().by_request
                for request in requests:
                    identity = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
                    reusable = added.get(identity) or next(
                        (job for job in index.get(identity, []) if self._active(job)
                         or (reuse_succeeded and job["status"] == "succeeded")), None)
                    if reusable:
                        jobs.append(deepcopy(reusable))
                        continue
                    job = {
                        "id": str(uuid.uuid4()), "identity": identity, "request": request,
                        "priority": max(0, min(priority, 10)), "status": "queued",
                        "created_at": now_iso(), "started_at": None, "finished_at": None,
                        "attempts": 0, "error": None, "result": None,
                    }
                    write_json(self.root / f"{job['id']}.json", job)
                    added[identity] = job
                    jobs.append(job)
            finally:
                if added:
                    self._event.set()
        return jobs

    def start(self) -> bool:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return True
            try:
                self._owner.acquire(role="pbcio-research")
            except (OSError, MiningProcessLockError):
                return False
            for record in self._receipt_view().ordered:
                if record["status"] == "running":
                    job = deepcopy(record)
                    job["status"] = "queued"
                    job["recovered_at"] = now_iso()
                    write_json(self.root / f"{job['id']}.json", job)
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="pbcio-research", daemon=True)
            self._thread.start()
            atexit.register(self.close)
        return True

    def close(self) -> None:
        self._stop.set()
        self._event.set()
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=5)
        # An executing provider retains ownership until its thread exits.
        if not thread or not thread.is_alive():
            self._owner.release()

    def retry(self, job_id: str) -> dict:
        job = self.get(job_id)
        if job["status"] in _ACTIVE:
            return job
        return self.submit(job["request"], priority=job["priority"])

    def _schedule_due(self) -> None:
        active_schedules = [schedule for schedule in self._schedules() if schedule.get("enabled")]
        if not active_schedules:
            return
        now = datetime.now(UTC)
        view = self._receipt_view()
        for schedule in active_schedules:
            request = dict(schedule["request"])
            identity = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
            related = view.by_request.get(identity)
            previous = related[0] if related else None
            interval = timedelta(minutes=max(5, int(schedule.get("interval_minutes", 60))))
            if previous and (self._active(previous) or now - datetime.fromisoformat(previous["created_at"]) < interval):
                continue
            self.submit(request, priority=int(schedule.get("priority", 1)))

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                try:
                    if self._on_tick and time.monotonic() - self._last_tick >= 120:
                        self._last_tick = time.monotonic()
                        self._on_tick()
                    self._schedule_due()
                    now = now_iso()
                    queued = self._receipt_view().queued
                    job_id = next((job["id"] for job in queued if not job.get("retry_at") or job["retry_at"] <= now), None)
                    if job_id is None:
                        self._event.wait(10)
                        self._event.clear()
                        continue
                    self.run_one(job_id)
                except Exception:
                    logger.exception("PBCIO 研究任务调度失败，保留已发布数据")
                    self._event.wait(10)
                    self._event.clear()
        finally:
            self._owner.release()

    def run_one(self, job_id: str) -> dict:
        """Shared by the worker and deterministic integration tests."""
        with self._lock:
            job = self.get(job_id)
            if job["status"] != "queued":
                return job
            if job.get("retry_at") and job["retry_at"] > now_iso():
                return job
            free = shutil.disk_usage(self.root).free
            minimum = (6 if job["priority"] >= 2 else 2) * 1024 ** 3
            if free < minimum:
                job.update(error="可用空间低于本任务安全余量，已保留旧数据并延后；境内优先任务采用较低门槛", error_category="capacity", retry_at=(datetime.now(UTC) + timedelta(hours=1)).isoformat())
                write_json(self.root / f"{job_id}.json", job)
                return job
            job.update(status="running", started_at=now_iso(), attempts=job["attempts"] + 1)
            write_json(self.root / f"{job_id}.json", job)
        try:
            result = self._execute({**job["request"], "priority": job["priority"], "_job_id": job_id})
            metadata = result.get("metadata", {})
            partial = bool(metadata.get("partial"))
            status = "partial" if partial else "dispatched" if result.get("queued_jobs") else "skipped" if result.get("skipped") else "succeeded"
            message = None
            if partial:
                message = (
                    "当前公开目录缺少部分年度文件，已同步可用年份。"
                    if metadata.get("unavailable_years")
                    else "部分标的取数失败，请查看失败清单"
                )
            job.update(status=status, result=result, error=message)
        except Exception as exc:  # noqa: BLE001 -- persist every job failure without logging credential-bearing URLs
            from app.data_providers.pbcio import SourceError

            logger.error("PBCIO 数据任务失败 (%s)", type(exc).__name__)
            message = str(exc)[:500] if isinstance(exc, (SourceError, ValueError)) else f"数据任务失败 ({type(exc).__name__})"
            job.update(status="failed", error=message, error_type=type(exc).__name__)
            if isinstance(exc, SourceError):
                job["error_category"] = exc.category
                if exc.details:
                    job["result"] = {"source": job["request"].get("source"), "dataset": job["request"].get("dataset"), "metadata": exc.details}
                if exc.category in {"network", "timeout", "rate_limit", "http", "upstream", "transport"} and job["attempts"] < 3:
                    delay = max(30 * 2 ** (job["attempts"] - 1), min(float(exc.retry_after or 0), 3600))
                    job.update(status="queued", retry_at=(datetime.now(UTC) + timedelta(seconds=delay)).isoformat())
        job["finished_at"] = now_iso()
        write_json(self.root / f"{job_id}.json", job)
        return job
