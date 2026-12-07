"""Durable publication-triggered plans for the host's local daily archive."""

import hashlib
import json
from datetime import date

from .local_snapshot_models import LocalDailyScheduleRequest
from .record_format import record_bytes, record_fingerprint
from .storage import JobError, now


class LocalDailySchedules:
    def __init__(self, jobs):
        self.jobs = jobs

    @staticmethod
    def install(connection):
        connection.execute(
            "CREATE TABLE IF NOT EXISTS local_daily_schedules ("
            "id TEXT PRIMARY KEY, request_key TEXT UNIQUE NOT NULL, request BLOB NOT NULL, state TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS local_daily_deliveries ("
            "id TEXT PRIMARY KEY, schedule_id TEXT NOT NULL, trading_date TEXT NOT NULL, "
            "state TEXT NOT NULL, UNIQUE(schedule_id,trading_date))"
        )

    def create(self, request: LocalDailyScheduleRequest):
        identity = record_fingerprint(request)
        encoded = record_bytes(request)
        at = now()
        state = {
            "kind": "local_daily",
            "schedule_id": identity,
            "request": request.model_dump(mode="json"),
            "enabled": False,
            "created_at": at,
            "updated_at": at,
            "next_due_at": None,
            "last_delivery_id": None,
            "last_error": None,
            "last_cutoff": None,
        }
        with self.jobs.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                "SELECT request,state FROM local_daily_schedules WHERE request_key=?",
                (request.schedule_key,),
            ).fetchone()
            if previous is not None:
                if previous[0] != encoded:
                    raise JobError("DATA_CONFLICT", "计划名称已绑定其他标的或窗口，请使用其他名称")
                return json.loads(previous[1])
            if db.execute("SELECT count(*) FROM local_daily_schedules").fetchone()[0] >= 256:
                raise JobError("RESOURCE_LIMIT", "本地快照计划已达到数量限制")
            db.execute(
                "INSERT INTO local_daily_schedules VALUES (?,?,?,?)",
                (identity, request.schedule_key, encoded, json.dumps(state)),
            )
            db.commit()
        return state

    @staticmethod
    def _get(db, identity):
        row = db.execute("SELECT state FROM local_daily_schedules WHERE id=?", (identity,)).fetchone()
        return json.loads(row[0]) if row is not None else None

    def find(self, identity):
        with self.jobs.connection() as db:
            return self._get(db, identity)

    def list(self, *, limit=50, enabled_only=False):
        condition = "WHERE json_extract(state,'$.enabled')=1" if enabled_only else ""
        order = "updated_at" if enabled_only else "created_at"
        direction = "ASC" if enabled_only else "DESC"
        with self.jobs.connection() as db:
            rows = db.execute(
                f"SELECT state FROM local_daily_schedules {condition} "
                f"ORDER BY json_extract(state,'$.{order}') {direction},id LIMIT ?", (limit,),
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    @staticmethod
    def _save(db, state):
        state["updated_at"] = now()
        db.execute(
            "UPDATE local_daily_schedules SET state=? WHERE id=?",
            (json.dumps(state), state["schedule_id"]),
        )

    def set_enabled(self, identity, enabled):
        with self.jobs.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            state = self._get(db, identity)
            if state is None:
                raise JobError("NOT_FOUND", "研究触发计划不存在")
            if enabled and not state["enabled"] and db.execute(
                "SELECT count(*) FROM local_daily_schedules WHERE json_extract(state,'$.enabled')=1"
            ).fetchone()[0] >= 64:
                raise JobError("RESOURCE_LIMIT", "启用的本地快照计划已达到数量限制")
            state["enabled"] = enabled
            self._save(db, state)
            db.commit()
        return state

    def deliveries(self, identity, *, limit=50):
        with self.jobs.connection() as db:
            rows = db.execute(
                "SELECT state FROM local_daily_deliveries WHERE schedule_id=? ORDER BY trading_date DESC LIMIT ?",
                (identity, limit),
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def latest_delivery(self, state):
        identity = state["last_delivery_id"]
        if identity is None:
            return None
        with self.jobs.connection() as db:
            row = db.execute("SELECT state FROM local_daily_deliveries WHERE id=?", (identity,)).fetchone()
        return json.loads(row[0]) if row is not None else None

    def reserve(self, state, trading_date: date):
        schedule_id = state["schedule_id"]
        day = trading_date.isoformat()
        identity = hashlib.sha256(f"local-daily:{schedule_id}:{day}".encode()).hexdigest()
        at = now()
        delivery = {
            "delivery_id": identity,
            "schedule_id": schedule_id,
            "due_at": at,
            "trading_date": day,
            "missed_count": 0,
            "status": "pending",
            "plan_id": None,
            "job_id": None,
            "error": None,
            "request_key": "local-schedule." + identity,
            "created_at": at,
            "updated_at": at,
        }
        with self.jobs.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO local_daily_deliveries VALUES (?,?,?,?)",
                (identity, schedule_id, day, json.dumps(delivery)),
            )
            state["last_delivery_id"] = identity
            self._save(db, state)
            db.commit()
        return delivery

    def _update_delivery(self, state, delivery):
        delivery["updated_at"] = now()
        with self.jobs.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "UPDATE local_daily_deliveries SET state=? WHERE id=?",
                (json.dumps(delivery), delivery["delivery_id"]),
            )
            self._save(db, state)
            db.commit()

    def waiting(self, state, delivery, code="WAITING_LOCAL_ARCHIVE", message="等待本地日K或复权因子完成归档"):
        error = {"code": code, "message": message}
        if delivery["error"] != error:
            delivery["error"] = state["last_error"] = error
            self._update_delivery(state, delivery)

    def failed(self, state, delivery, error: JobError):
        delivery.update(status="failed", error={"code": error.code, "message": str(error)})
        state.update(enabled=False, last_error=delivery["error"])
        self._update_delivery(state, delivery)

    def requeue(self, state, delivery):
        previous = [*delivery.get("previous_job_ids", ()), delivery["job_id"]]
        delivery.update(
            status="pending", job_id=None, plan_id=None, previous_job_ids=previous,
            request_key=f"local-schedule.{delivery['delivery_id']}.{len(previous)}",
        )
        self.waiting(state, delivery, "DATA_CONFLICT", "归档版本已更新，正在重新核验同一交易日")

    def submitted(self, state, delivery, job):
        delivery.update(status="submitted", job_id=job["job_id"], plan_id=job["plan_id"], error=None)
        state.update(last_cutoff=delivery["trading_date"], last_error=None)
        self._update_delivery(state, delivery)
