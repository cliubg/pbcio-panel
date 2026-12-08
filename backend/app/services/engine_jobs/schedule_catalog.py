"""One research schedule catalog for native plans and existing engine records."""

import json
import sqlite3
from contextlib import closing

from .local_daily_schedules import LocalDailySchedules
from .storage import JobError


class ScheduleCatalog:
    def __init__(self, jobs, local_manager=None, engine_manager=None):
        self.jobs = jobs
        self.local = LocalDailySchedules(jobs)
        self.local_manager = local_manager
        self.engine_manager = engine_manager
        self.legacy = None
        self.archive_error = None
        if engine_manager is not None:
            try:
                self.legacy = engine_manager.schedule_store()
            except JobError as exc:
                if exc.code != "UNAVAILABLE":
                    raise

    def _archived(self, *, identity=None, deliveries=False, limit=50):
        file = self.jobs.path("schedules.sqlite3")
        if not file.is_file():
            return []
        try:
            with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
                if db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
                    raise JobError("UNAVAILABLE", "旧计划索引版本高于当前程序")
                tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
                if deliveries:
                    if "deliveries" not in tables:
                        return []
                    rows = db.execute(
                        "SELECT state FROM deliveries WHERE schedule_id=? "
                        "ORDER BY json_extract(state,'$.due_at') DESC,id LIMIT ?",
                        (identity, limit),
                    ).fetchall()
                else:
                    table = next((name for name in ("all_schedules", "schedule_catalog", "schedules") if name in tables), None)
                    if table is None:
                        return []
                    if identity is not None:
                        rows = db.execute(f"SELECT state FROM {table} WHERE id=?", (identity,)).fetchall()
                    else:
                        rows = db.execute(
                            f"SELECT state FROM {table} ORDER BY json_extract(state,'$.created_at') DESC,id LIMIT ?",
                            (limit,),
                        ).fetchall()
            result = [json.loads(row[0]) for row in rows]
            return result if deliveries else [{**item, "execution_available": False} for item in result]
        except (sqlite3.Error, ValueError, TypeError) as exc:
            raise JobError("ARTIFACT_CORRUPT", "旧研究计划归档暂不可读") from exc

    def _native_view(self, state):
        return {**state, "execution_available": self.local_manager is not None}

    def list(self, *, limit=50):
        native = [self._native_view(item) for item in self.local.list(limit=limit)]
        try:
            legacy = self.legacy.list(limit=limit) if self.legacy is not None else self._archived(limit=limit)
        except JobError as exc:
            if self.local_manager is None:
                raise
            self.archive_error = {"code": exc.code, "message": str(exc)}
            legacy = []
        return sorted(
            native + legacy, key=lambda row: (row.get("created_at", ""), row["schedule_id"]), reverse=True,
        )[:limit]

    def get(self, identity):
        state = self.local.find(identity)
        if state is not None:
            return self._native_view(state)
        if self.legacy is not None:
            return self.legacy.get(identity)
        rows = self._archived(identity=identity)
        if rows:
            return rows[0]
        raise JobError("NOT_FOUND", "研究触发计划不存在")

    def deliveries(self, identity, *, limit=50):
        if self.local.find(identity) is not None:
            return self.local.deliveries(identity, limit=limit)
        if self.legacy is not None:
            return self.legacy.deliveries(identity, limit=limit)
        self.get(identity)
        return self._archived(identity=identity, deliveries=True, limit=limit)

    def set_enabled(self, identity, enabled):
        if self.local.find(identity) is not None:
            if self.local_manager is None:
                raise JobError("UNAVAILABLE", "本地日线快照服务暂不可用")
            return self._native_view(self.local_manager.set_schedule_enabled(identity, enabled))
        if self.legacy is not None:
            return self.engine_manager.set_schedule_enabled(identity, enabled)
        self.get(identity)
        raise JobError("UNAVAILABLE", "旧引擎计划当前仅可查看归档")
