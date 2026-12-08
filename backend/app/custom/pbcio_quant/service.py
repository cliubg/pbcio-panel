"""Persistent, single-writer tasks for locally configured strategy processes.

Private implementations and models are resolved only from a local configuration.
The public extension stores task receipts and calls the configured Python runner
without a shell. Every process receives an isolated output directory.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import logging
import math
import os
import re
import signal
import sqlite3
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.services.sse_sessions import SSE_COVERED_YEARS, published_sse_sessions

from .dashboard import (
    aligned_comparison,
    curve_metrics,
    model_iteration,
    nav_points,
    run_reliability,
    sampled_points,
    signal_change,
    signal_sort_value,
)

logger = logging.getLogger(__name__)
CN = ZoneInfo("Asia/Shanghai")
STRATEGIES = {
    "V3": "V3",
    "V6": "V6",
    "T5": "V3-T5",
    "DPM": "DPM",
    "STR": "STR",
    "ETF_MACD": "ETF MACD",
}
TERMINAL = frozenset({"succeeded", "failed", "cancelled"})


def daily_session(day: date) -> bool:
    if day.year in SSE_COVERED_YEARS:
        return bool(published_sse_sessions(day, day))
    return day.weekday() < 5


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def load_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def clean_result(value: Any) -> Any:
    """Reject invalid numbers before any result can become a published snapshot."""
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("策略结果含无效数值")
    if isinstance(value, dict):
        return {str(key): clean_result(item) for key, item in value.items()}
    if isinstance(value, list):
        return [clean_result(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise ValueError("策略结果不是有效的 JSON 数据")


class QuantService:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir).resolve()
        self.root = self.data_dir / "user_data" / "pbcio_quant"
        self.config_path = self.root / "strategies.json"
        self.db_path = self.root / "tasks.sqlite"
        self.root.mkdir(parents=True, exist_ok=True)
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None
        self.lease: sqlite3.Connection | None = None
        self.owner_token: str | None = None
        self._config_lock = threading.Lock()
        with self._db() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, strategy_id TEXT NOT NULL, mode TEXT NOT NULL,
                request TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
                started_at TEXT, finished_at TEXT, error TEXT, result TEXT,
                attempts INTEGER NOT NULL DEFAULT 0)"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS acknowledgements (
                id TEXT PRIMARY KEY, strategy_id TEXT NOT NULL, run_id TEXT NOT NULL,
                created_at TEXT NOT NULL, test_only INTEGER NOT NULL, request_hash TEXT NOT NULL,
                payload TEXT NOT NULL)"""
            )

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.db_path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def _configuration(self) -> dict[str, dict]:
        raw = load_json(self.config_path, {"schema_version": 1, "strategies": []})
        if raw.get("schema_version") != 1 or not isinstance(raw.get("strategies"), list):
            raise ValueError("量化运行配置版本或内容无效")
        result = {}
        for entry in raw["strategies"]:
            key = entry.get("id")
            if key not in STRATEGIES or key in result:
                raise ValueError("量化运行配置含未知或重复策略")
            result[key] = entry
        return result

    def _entry(self, strategy_id: str) -> dict:
        if strategy_id not in STRATEGIES:
            raise ValueError("未知量化策略")
        entry = self._configuration().get(strategy_id)
        if not entry:
            raise ValueError("策略尚未配置本地运行入口")
        for field in ("python", "runner"):
            path = Path(str(entry.get(field, ""))).expanduser()
            if not path.is_absolute() or not path.is_file():
                raise ValueError("本地策略运行环境不可用")
        return entry

    @staticmethod
    def _fingerprint(entry: dict, *, exclude_input: bool = False) -> str:
        identity = {
            key: value for key, value in entry.items()
            if key not in ("schedule", "training_schedule", "metadata")
        }
        for field in ("runner", "runtime_manifest", "input_manifest", "model_manifest"):
            if field == "input_manifest" and exclude_input:
                continue
            path = Path(str(entry.get(field, ""))).expanduser()
            if path.is_file():
                identity[field + "_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()

    def input_as_of(self, entry: dict) -> str | None:
        path = entry.get("input_manifest")
        if not path:
            return None
        record = load_json(Path(path).expanduser(), {})
        value = record.get("as_of")
        return date.fromisoformat(value).isoformat() if value else None

    def list_strategies(self, *, summary: bool = False) -> list[dict]:
        configured = self._configuration()
        return [self._strategy_view(strategy_id, configured.get(strategy_id, {}), summary=summary)
                for strategy_id in STRATEGIES]

    def _strategy_view(self, strategy_id: str, entry: dict, *, summary: bool = False) -> dict:
        with self._db() as db:
            inference_row = db.execute(
                "SELECT * FROM runs WHERE strategy_id=? AND mode='infer' ORDER BY created_at DESC,rowid DESC LIMIT 1",
                (strategy_id,),
            ).fetchone()
            successful = db.execute(
                "SELECT result FROM runs WHERE strategy_id=? AND status='succeeded' AND mode IN ('infer','replay') "
                "AND COALESCE(json_extract(result,'$.health'),'HEALTHY')!='HALT' "
                "ORDER BY (mode='infer') DESC,finished_at DESC,rowid DESC LIMIT 1",
                (strategy_id,),
            ).fetchone()
        result = json.loads(successful["result"]) if successful else {}
        inference = self._run_record(inference_row) if inference_row else None
        runtime_result = (inference or {}).get("result") or {}
        if inference:
            inference["result"] = {key: runtime_result.get(key) for key in (
                "health", "reason", "input_as_of", "model_version", "model_health", "data_health",
            )}
        configuration_issue = None
        try:
            input_date = self.input_as_of(entry)
            ready = bool(entry) and bool(self._entry(strategy_id))
        except (ValueError, OSError, TypeError, json.JSONDecodeError):
            input_date, ready = None, False
            configuration_issue = "本地输入或运行配置需要检查"
        if not ready:
            configuration_issue = configuration_issue or "请在本机配置已授权的私有策略运行入口"
        health = runtime_result.get("health") if ready else None
        status = (inference or {}).get("status", "ready") if ready else "unconfigured"
        view = {
            "id": strategy_id,
            "name": STRATEGIES[strategy_id],
            "status": (health or status) if status == "succeeded" else status,
            "runner_configured": ready,
            "health": health,
            "last_inference_health": runtime_result.get("health"),
            "input_as_of": result.get("input_as_of", input_date),
            "model_version": result.get("model_version"),
            "reason": configuration_issue or runtime_result.get("reason") or (inference or {}).get("error"),
        }
        if summary:
            return view

        recent = self.list_runs(strategy_id, limit=50)
        runs = recent[:30]
        training = [row for row in recent if row["mode"] == "train"]
        accounts = self.list_accounts(strategy_id)
        inherited = next((item for item in accounts["accounts"] if item.get("primary_for_strategy", True)), None)
        daily = entry.get("schedule", {"enabled": False, "hour": 18, "minute": 45})
        return {
            **view,
            "latest_run": next((run for run in runs if run["mode"] != "migration"), None),
            "latest_inference": inference,
            "latest_model_change": next((run for run in runs if run["mode"] in ("activate", "rollback")), None),
            "latest_training": training[0] if training else None,
            "model_candidates": [
                {"run_id": row["id"], **(row["result"] or {}).get("candidate", {}),
                 "validation": (row["result"] or {}).get("validation")}
                for row in training if row["status"] == "succeeded" and (row["result"] or {}).get("candidate")
            ],
            "latest_signals": result.get("signals", [])[:100],
            "paper": inherited.get("paper", {}) if inherited and accounts["formal_enabled"] else result.get("paper", {}),
            "paper_accounts": accounts["accounts"],
            "formal_accounts_enabled": accounts["formal_enabled"],
            "research_paper": result.get("paper", {}) if accounts["formal_enabled"] else None,
            "metrics": result.get("metrics", {}),
            "schedule": daily,
            "next_daily_at": self._next_daily_at(strategy_id, daily, datetime.now(CN)) if ready else None,
            "training_schedule": {"enabled": False, "day": 1, "hour": 8, "minute": 5,
                                  "rule": "first_saturday", **entry.get("training_schedule", {})},
            "metadata": entry.get("metadata", {}),
            "input_update": self._progress(entry),
        }

    @staticmethod
    def _progress(entry: dict) -> dict:
        path = entry.get("progress_manifest")
        if not path:
            return {}
        try:
            progress = load_json(Path(path).expanduser(), {})
        except (OSError, ValueError, TypeError):
            return {"stage": "unavailable"}
        return {
            key: progress[key] for key in (
                "stage", "as_of", "completed", "total", "pending_count", "updated_at"
            ) if key in progress
        }

    def list_accounts(self, strategy_id: str | None = None) -> dict:
        if strategy_id is not None and strategy_id not in STRATEGIES:
            raise ValueError("未知量化策略")
        registry = load_json(self.root / "accounts/registry.json", {"formal_enabled": False, "accounts": []})
        values = []
        for item in registry.get("accounts", []):
            if strategy_id and strategy_id not in item.get("strategies", []):
                continue
            account = self.get_account(item["id"])
            account.pop("legacy_state", None)
            values.append(account)
        return {"formal_enabled": bool(registry.get("formal_enabled")), "accounts": values}

    def get_account(self, identifier: str) -> dict:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,79}", identifier):
            raise ValueError("账户编号无效")
        registry = load_json(self.root / "accounts/registry.json", {"accounts": []})
        if identifier not in {row.get("id") for row in registry.get("accounts", [])}:
            raise ValueError("原账本记录不存在")
        path = (self.root / "accounts" / identifier / "state.json").resolve()
        if not path.is_relative_to((self.root / "accounts").resolve()) or not path.is_file():
            raise ValueError("原账本文件位置无效")
        value = load_json(path, {})
        value["formal_enabled"] = bool(registry.get("formal_enabled"))
        return value

    def get_strategy(self, strategy_id: str) -> dict:
        if strategy_id not in STRATEGIES:
            return {}
        return self._strategy_view(strategy_id, self._configuration().get(strategy_id, {}))

    def dashboard(self) -> dict:
        """Return bounded cross-strategy tracking data without merging account capital."""
        configured = self._configuration()
        summaries = self.list_strategies(summary=True)
        registry = load_json(self.root / "accounts/registry.json", {"formal_enabled": False, "accounts": []})
        accounts_by_strategy: dict[str, dict] = {}
        account_records: dict[str, dict] = {}
        for item in registry.get("accounts", []):
            identifier = str(item.get("id") or "")
            for strategy_id in item.get("strategies", []):
                if strategy_id not in accounts_by_strategy:
                    accounts_by_strategy[strategy_id] = item
        for identifier in {item.get("id") for item in accounts_by_strategy.values() if item.get("id")}:
            try:
                account_records[str(identifier)] = self.get_account(str(identifier))
            except (OSError, ValueError, TypeError):
                logger.exception("量化迁移账不可读：%s", identifier)
        now = datetime.now(CN)
        strategies, curves = [], []
        for summary in summaries:
            strategy_id = summary["id"]
            entry = configured.get(strategy_id, {})
            with self._db() as db:
                latest_row = db.execute(
                    "SELECT * FROM runs WHERE strategy_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1",
                    (strategy_id,),
                ).fetchone()
                result_row = db.execute(
                    "SELECT * FROM runs WHERE strategy_id=? AND status='succeeded' "
                    "AND mode IN ('infer','replay') "
                    "AND COALESCE(json_extract(result,'$.health'),'HEALTHY')!='HALT' "
                    "ORDER BY (mode='infer') DESC,finished_at DESC,rowid DESC LIMIT 1",
                    (strategy_id,),
                ).fetchone()
            latest = self._run_record(latest_row) if latest_row else None
            published = self._run_record(result_row) if result_row else None
            result = (published or {}).get("result") or {}
            previous_signal = None
            if published:
                current_input = result.get("input_as_of")
                with self._db() as db:
                    previous_signal_row = db.execute(
                        "SELECT * FROM runs WHERE strategy_id=? AND mode='infer' AND status='succeeded' "
                        "AND COALESCE(json_extract(result,'$.health'),'HEALTHY')!='HALT' "
                        "AND COALESCE(json_extract(result,'$.input_as_of'),'')!=COALESCE(?, '') "
                        "AND id!=? ORDER BY finished_at DESC,rowid DESC LIMIT 1",
                        (strategy_id, current_input, published["id"]),
                    ).fetchone()
                previous_signal = self._run_record(previous_signal_row) if previous_signal_row else None
            with self._db() as db:
                reliability_rows = db.execute(
                    "SELECT id,mode,status,created_at,finished_at,error,"
                    "COALESCE(json_extract(result,'$.health'),'') AS health "
                    "FROM runs WHERE strategy_id=? AND mode!='migration' "
                    "AND status IN ('succeeded','failed','cancelled') "
                    "ORDER BY COALESCE(finished_at,created_at) DESC,rowid DESC LIMIT 12",
                    (strategy_id,),
                ).fetchall()
            with self._db() as db:
                candidate_row = db.execute(
                    "SELECT * FROM runs WHERE strategy_id=? AND mode='train' AND status='succeeded' "
                    "AND json_extract(result,'$.candidate.sha256') IS NOT NULL "
                    "ORDER BY finished_at DESC,rowid DESC LIMIT 1",
                    (strategy_id,),
                ).fetchone()
            candidate = self._run_record(candidate_row) if candidate_row else None
            signals = result.get("signals", []) if isinstance(result.get("signals"), list) else []
            eligible = [row for row in signals if isinstance(row, dict)]
            eligible.sort(key=signal_sort_value, reverse=True)
            account_item = accounts_by_strategy.get(strategy_id)
            account = account_records.get(str(account_item.get("id"))) if account_item else None
            paper = account.get("paper") if account and isinstance(account.get("paper"), dict) else {}
            if not paper:
                paper = result.get("paper") if isinstance(result.get("paper"), dict) else {}
            points = nav_points(paper)
            curve_scope = "formal_account"
            if len(points) < 2 and account and isinstance(account.get("imported_paper_baseline"), dict):
                baseline = account["imported_paper_baseline"]
                baseline_points = nav_points(baseline)
                if len(baseline_points) >= 2:
                    paper = baseline
                    points = baseline_points
                    curve_scope = "migration_baseline"
            metrics = curve_metrics(points)
            daily = entry.get("schedule", {"enabled": False, "hour": 23, "minute": 5})
            training = entry.get("training_schedule", {
                "enabled": False, "rule": "first_saturday", "day": 1, "hour": 8, "minute": 5,
            })
            curve_id = str(account_item.get("id")) if account_item else f"run:{strategy_id}"
            if len(points) >= 2:
                curves.append({
                    "id": curve_id,
                    "label": str(account_item.get("name") if account_item else f"{summary['name']} 最近运行"),
                    "basis": paper.get("nav_basis"),
                    "account_id": account_item.get("id") if account_item else None,
                    "strategies": list(account_item.get("strategies", [])) if account_item else [strategy_id],
                    "points": sampled_points(points),
                })
            latest_view = None
            if latest:
                latest_view = {
                    key: latest.get(key) for key in ("id", "mode", "status", "created_at", "finished_at", "error")
                }
                latest_view["health"] = (latest.get("result") or {}).get("health")
            strategies.append({
                **summary,
                "latest_run": latest_view,
                "signal_count": len(signals),
                "signal_change": signal_change(
                    result, (previous_signal or {}).get("result"),
                ),
                "run_health": run_reliability([dict(row) for row in reliability_rows]),
                "model_iteration": model_iteration(
                    summary.get("model_version"), (candidate or {}).get("result"),
                    run_id=(candidate or {}).get("id"), trained_at=(candidate or {}).get("finished_at"),
                ),
                "top_signals": [
                    {
                        "symbol": str(row.get("symbol") or row.get("code") or row.get("ts_code") or ""),
                        "score": row.get("score"),
                        "weight": row.get("weight"),
                    }
                    for row in eligible[:5]
                ],
                "schedule": daily,
                "next_daily_at": self._next_daily_at(strategy_id, daily, now) if summary.get("runner_configured") else None,
                "training_schedule": training,
                "account": {
                    key: account_item.get(key)
                    for key in ("id", "name", "account_kind", "execution_policy")
                } if account_item else None,
                "curve": {
                    "id": curve_id,
                    **metrics,
                    "basis": paper.get("nav_basis"),
                    "scope": curve_scope,
                    "formal_accounts_enabled": bool(registry.get("formal_enabled")),
                },
            })
        dates = [row.get("input_as_of") for row in strategies if row.get("input_as_of")]
        next_runs = [row["next_daily_at"] for row in strategies if row.get("next_daily_at")]
        health_counts: dict[str, int] = {}
        for row in strategies:
            key = str(row.get("health") or row.get("status") or "unknown")
            health_counts[key] = health_counts.get(key, 0) + 1
        return {
            "schema_version": 1,
            "generated_at": utc_now(),
            "formal_enabled": bool(registry.get("formal_enabled")),
            "strategies": strategies,
            "summary": {
                "strategy_count": len(strategies),
                "configured_count": sum(bool(row.get("runner_configured")) for row in strategies),
                "scheduled_count": sum(bool((row.get("schedule") or {}).get("enabled")) for row in strategies),
                "training_scheduled_count": sum(
                    bool((row.get("training_schedule") or {}).get("enabled")) for row in strategies
                ),
                "attention_count": sum(
                    row.get("health") in {"WATCH", "HALT"} or row.get("status") in {"unconfigured", "failed"}
                    for row in strategies
                ),
                "latest_input_as_of": max(dates) if dates else None,
                "next_run_at": min(next_runs) if next_runs else None,
                "health_counts": health_counts,
            },
            "comparison": aligned_comparison(curves),
            "notes": [
                "不同来源账本独立保留，不合并资金或收益。",
                "共同起点比较图仅比较归一化后的曲线形态，不代表同一策略组合或同一净值口径。",
                "迁移历史标为源记录；新推理和正式账回执以任务记录为准。",
            ],
        }

    @staticmethod
    def _run_record(row: sqlite3.Row) -> dict:
        result = dict(row)
        result["request"] = json.loads(result["request"])
        result["result"] = json.loads(result["result"]) if result["result"] else None
        return result

    def list_runs(self, strategy_id: str | None = None, limit: int = 50) -> list[dict]:
        limit = min(200, max(1, int(limit)))
        with self._db() as db:
            if strategy_id:
                rows = db.execute(
                    "SELECT * FROM runs WHERE strategy_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                    (strategy_id, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM runs ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
                ).fetchall()
        records = [self._run_record(row) for row in rows]
        for record in records:
            result = record.get("result")
            if not result:
                continue
            result["signal_count"] = len(result.get("signals", []))
            result["signals"] = result.get("signals", [])[:100]
            paper = result.get("paper")
            if isinstance(paper, dict):
                paper["trade_count"] = len(paper.get("trades", []))
                if isinstance(paper.get("trades"), list):
                    paper["trades"] = paper["trades"][:100]
                if isinstance(paper.get("nav_history"), list):
                    paper["nav_history"] = paper["nav_history"][-500:]
        return records

    def get_run(self, run_id: str) -> dict:
        if not re.fullmatch(r"[a-f0-9]{24}", run_id):
            raise ValueError("任务编号无效")
        with self._db() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise ValueError("量化任务不存在")
        return self._run_record(row)

    def acknowledge(self, strategy_id: str, request: dict) -> dict:
        entry = self._entry(strategy_id)
        if strategy_id != "DPM" and not entry.get("metadata", {}).get("manual_confirmation_required"):
            raise ValueError("该策略未启用人工确认流程")
        run = self.get_run(str(request.get("run_id", "")))
        result = run.get("result") or {}
        if run["strategy_id"] != strategy_id or run["mode"] != "infer" or run["status"] != "succeeded" or result.get("health") == "HALT":
            raise ValueError("人工确认须关联该策略一次有效的真实推理")
        decision = request.get("decision")
        if decision not in ("confirm", "reject", "defer"):
            raise ValueError("人工确认决定无效")
        selected = request.get("selected_symbols", [])
        if not isinstance(selected, list) or any(not isinstance(value, str) for value in selected) or len(selected) > 100:
            raise ValueError("人工选择的证券列表无效")
        if len(set(selected)) != len(selected):
            raise ValueError("人工选择含重复证券")
        signals = result.get("signals", [])
        by_symbol = {str(row.get("symbol", row.get("code", row.get("ts_code", "")))): row for row in signals}
        if set(selected) - set(by_symbol):
            raise ValueError("人工选择包含该次真实信号以外的证券")
        note = request.get("note", "")
        if not isinstance(note, str) or len(note) > 4000:
            raise ValueError("人工确认备注不得超过4000字")
        if "test_only" in request and not isinstance(request["test_only"], bool):
            raise ValueError("验收演练标记必须是布尔值")
        signal_hash = hashlib.sha256(json.dumps(signals, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        content = {"strategy_id": strategy_id, "run_id": run["id"], "decision": decision,
                   "selected_symbols": sorted(selected), "note": note, "test_only": bool(request.get("test_only", False)),
                   "signal_hash": signal_hash}
        request_hash = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        key = request.get("client_request_id")
        if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,80}", key)):
            raise ValueError("人工确认请求编号无效")
        identifier = hashlib.sha256((strategy_id + ":" + key).encode()).hexdigest()[:24] if key else uuid.uuid4().hex[:24]
        payload = {
            "id": identifier, **content, "created_at": utc_now(),
            "input_as_of": result.get("input_as_of"),
            "input_version": result.get("input_version") or run["request"].get("configuration_revision"),
            "input_revision": run["request"].get("configuration_revision"),
            "input_version_basis": "runner_published" if result.get("input_version") else "run_input_configuration_digest",
            "model_version": result.get("model_version"),
            "run_result_hash": hashlib.sha256(json.dumps(result, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            "selected_signal_rows": [by_symbol[symbol] for symbol in sorted(selected)],
            "actor": "local_management_session", "effect": "record_only_no_execution",
        }
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT request_hash,payload FROM acknowledgements WHERE id=?", (identifier,)).fetchone()
            if existing:
                if existing["request_hash"] != request_hash:
                    raise ValueError("该请求编号已用于不同的人工决定")
                return json.loads(existing["payload"])
            db.execute("INSERT INTO acknowledgements VALUES(?,?,?,?,?,?,?)", (
                identifier, strategy_id, run["id"], payload["created_at"], int(payload["test_only"]),
                request_hash, json.dumps(payload, ensure_ascii=False, allow_nan=False),
            ))
        return payload

    def list_acknowledgements(self, strategy_id: str, run_id: str | None = None, limit: int = 50) -> dict:
        if strategy_id not in STRATEGIES:
            raise ValueError("未知量化策略")
        if run_id is not None:
            run = self.get_run(run_id)
            if run["strategy_id"] != strategy_id:
                raise ValueError("任务与策略不符")
        limit = min(200, max(1, int(limit)))
        with self._db() as db:
            rows = db.execute(
                "SELECT payload FROM acknowledgements WHERE strategy_id=? AND (? IS NULL OR run_id=?) ORDER BY created_at DESC,rowid DESC LIMIT ?",
                (strategy_id, run_id, run_id, limit),
            ).fetchall()
            latest = db.execute(
                "SELECT payload FROM acknowledgements WHERE strategy_id=? AND test_only=0 AND (? IS NULL OR run_id=?) ORDER BY created_at DESC,rowid DESC LIMIT 1",
                (strategy_id, run_id, run_id),
            ).fetchone()
        values = [json.loads(row["payload"]) for row in rows]
        return {"acknowledgements": values, "latest_user_decision": json.loads(latest["payload"]) if latest else None}

    def get_acknowledgement(self, identifier: str) -> dict:
        if not re.fullmatch(r"[a-f0-9]{24}", identifier):
            raise ValueError("人工确认编号无效")
        with self._db() as db:
            row = db.execute("SELECT payload FROM acknowledgements WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ValueError("人工确认记录不存在")
        return json.loads(row["payload"])

    def history(
        self, run_id: str, kind: str = "signals", start: str = "", end: str = "",
        symbol: str = "", offset: int = 0, limit: int = 100,
    ) -> dict:
        run = self.get_run(run_id)
        if kind not in ("signals", "trades", "nav"):
            raise ValueError("历史记录类型无效")
        start = date.fromisoformat(start).isoformat() if start else ""
        end = date.fromisoformat(end).isoformat() if end else ""
        if start and end and start > end:
            raise ValueError("历史查询日期范围无效")
        if len(symbol) > 32 or offset < 0:
            raise ValueError("历史记录查询参数无效")
        symbol = symbol.strip().upper()
        if re.fullmatch(r"(?:SH|SZ|BJ)\d{6}", symbol):
            symbol = symbol[2:] + "." + symbol[:2]
        limit = min(1000, max(1, int(limit)))
        offset = int(offset)
        result = run.get("result") or {}
        descriptor = result.get("history_artifacts", {}).get(kind)
        pending = run["status"] in ("queued", "running")
        if descriptor and run["status"] == "succeeded":
            relative = Path(str(descriptor.get("file", "")))
            directory = (self.root / "runs" / run_id).resolve()
            path = (directory / relative).resolve()
            if not directory.is_relative_to((self.root / "runs").resolve()) or relative.is_absolute() or ".." in relative.parts or path.suffix != ".parquet" or not path.is_relative_to(directory) or not path.is_file():
                raise ValueError("历史记录文件位置无效")
            digest = hashlib.sha256()
            with path.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != descriptor.get("sha256"):
                raise ValueError("历史记录文件校验不符")
            import polars as pl

            frame = pl.scan_parquet(path)
            names = frame.collect_schema().names()
            date_columns = [key for key in ("date", "entry_date", "signal_date", "trade_date") if key in names]
            symbol_columns = [key for key in ("symbol", "code", "ts_code", "instrument") if key in names]
            day_value = pl.coalesce([pl.col(key).cast(pl.String).str.slice(0, 10) for key in date_columns]) if date_columns else pl.lit(str(result.get("input_as_of", "")) if kind == "signals" else None, dtype=pl.String)
            symbol_value = pl.coalesce([pl.col(key).cast(pl.String) for key in symbol_columns]).str.to_uppercase() if symbol_columns else pl.lit("")
            frame = frame.with_columns(day_value.alias("_session_date"), symbol_value.alias("_symbol"))
            frame = frame.with_columns(
                pl.when(pl.col("_symbol").str.contains(r"^(?:SH|SZ|BJ)\d{6}$"))
                .then(pl.col("_symbol").str.slice(2, 6) + pl.lit(".") + pl.col("_symbol").str.slice(0, 2))
                .otherwise(pl.col("_symbol")).alias("_symbol")
            )
            if start:
                frame = frame.filter(pl.col("_session_date") >= start)
            if end:
                frame = frame.filter(pl.col("_session_date") <= end)
            if symbol:
                frame = frame.filter(pl.col("_symbol") == symbol.upper())
            total = int(frame.select(pl.len()).collect().item())
            items = frame.slice(offset, limit).collect().to_dicts()
            for item in items:
                day = item.pop("_session_date", None)
                ticker = item.pop("_symbol", None)
                item.setdefault("date", day)
                if ticker:
                    item.setdefault("symbol", ticker)
            date_field = date_columns[0] if date_columns else ("input_as_of" if kind == "signals" else "not_recorded")
        else:
            rows = result.get("records", result.get("signals", [])) if kind == "signals" else (result.get("paper") or {}).get("trades" if kind == "trades" else "nav_history", [])
            items = []
            for row in rows:
                item = dict(row)
                day = str(item.get("date") or item.get("entry_date") or item.get("signal_date") or (result.get("input_as_of", "") if kind == "signals" else ""))[:10]
                ticker = str(item.get("symbol") or item.get("code") or item.get("ts_code") or item.get("instrument") or "").upper()
                if re.fullmatch(r"(?:SH|SZ|BJ)\d{6}", ticker):
                    ticker = ticker[2:] + "." + ticker[:2]
                if (start and day < start) or (end and day > end) or (symbol and ticker != symbol.upper()):
                    continue
                item.setdefault("date", day or None)
                if ticker:
                    item.setdefault("symbol", ticker)
                items.append(item)
            total, date_field = len(items), "date_or_entry_date"
            items = items[offset:offset + limit]
        return {"run_id": run_id, "strategy_id": run["strategy_id"], "kind": kind,
                "rows": items, "total": total, "offset": offset, "limit": limit,
                "has_more": offset + len(items) < total, "date_field": date_field,
                "pending": pending, "run_status": run["status"], "health": result.get("health"),
                "error": run.get("error") or result.get("reason"),
                "context": {"account_kind": result.get("account_kind"), "assumptions": result.get("assumptions", []),
                            "historical_authenticity": result.get("historical_authenticity"), "authenticity": result.get("authenticity"),
                            "nav_basis": (result.get("paper") or {}).get("nav_basis"), "record_label": result.get("record_label"),
                            "input_as_of": result.get("input_as_of"), "input_version": result.get("input_version"),
                            "model_version": result.get("model_version"), "legacy_snapshot": run["mode"] == "migration"},
                "complete_source": bool(descriptor) or not (result.get("records_truncated", False) if kind == "signals" else (result.get("paper") or {}).get("trades_truncated" if kind == "trades" else "nav_truncated", False))}

    def submit(self, request: dict) -> dict:
        strategy_id = str(request.get("strategy_id", ""))
        entry = self._entry(strategy_id)
        mode = request.get("mode", "infer")
        if mode not in ("infer", "replay", "train", "activate", "rollback", "refresh"):
            raise ValueError("量化任务类型无效")
        if mode in ("train", "activate", "rollback") and strategy_id not in ("V3", "V6", "T5"):
            raise ValueError("该策略使用固定规则，无训练模型")
        chosen = (
            request.get("date")
            or (datetime.now(CN).date().isoformat() if mode == "refresh" else self.input_as_of(entry))
            or datetime.now(CN).date().isoformat()
        )
        run_request = {"strategy_id": strategy_id, "mode": mode, "date": date.fromisoformat(chosen).isoformat()}
        run_request["date_explicit"] = bool(request.get("date"))
        for field in ("start_date", "end_date"):
            value = request.get(field)
            if value:
                run_request[field] = date.fromisoformat(value).isoformat()
        if request.get("candidate_run_id"):
            candidate_id = request["candidate_run_id"]
            if not re.fullmatch(r"[a-f0-9]{24}", candidate_id):
                raise ValueError("候选版本编号无效")
            run_request["candidate_run_id"] = candidate_id
        if request.get("_schedule_period"):
            run_request["schedule_period"] = str(request["_schedule_period"])
        if run_request.get("start_date", chosen) > run_request.get("end_date", chosen):
            raise ValueError("回放起止日期无效")
        run_request["configuration_revision"] = self._fingerprint(entry, exclude_input=mode == "refresh")
        run_request["runtime_revision"] = self._fingerprint(entry, exclude_input=True)
        if mode in ("infer", "train") and entry.get("refresh_before_infer"):
            # Repeated clicks share an in-flight parent before creating another
            # source dependency. A completed parent can be run with fresh data.
            with self._db() as db:
                active = db.execute(
                    "SELECT * FROM runs WHERE strategy_id=? AND mode=? AND status IN ('queued','running')",
                    (strategy_id, mode),
                ).fetchall()
            for row in active:
                prior = json.loads(row["request"])
                same = all(prior.get(key) == run_request.get(key) for key in (
                    "runtime_revision", "date_explicit", "start_date", "end_date", "schedule_period",
                ))
                if same and (not run_request["date_explicit"] or prior["date"] == run_request["date"]):
                    return self._run_record(row)
            prerequisite = self.submit({
                "strategy_id": strategy_id, "mode": "refresh",
                "date": datetime.now(CN).date().isoformat(),
                **({"_schedule_period": run_request["schedule_period"]} if run_request.get("schedule_period") else {}),
            })
            run_request["refresh_run_id"] = prerequisite["id"]
        if mode == "refresh":
            # A successful check made before the close must not satisfy a later
            # user refresh or tonight's scheduled inference. Only active work is
            # shared; its persisted identity remains unchanged across recovery.
            with self._db() as db:
                db.execute("BEGIN IMMEDIATE")
                active = db.execute(
                    "SELECT * FROM runs WHERE strategy_id=? AND mode='refresh' AND status IN ('queued','running') "
                    "AND json_extract(request,'$.date')=? "
                    "AND json_extract(request,'$.configuration_revision')=? ORDER BY created_at,rowid LIMIT 1",
                    (strategy_id, run_request["date"], run_request["configuration_revision"]),
                ).fetchone()
                if active:
                    return self._run_record(active)
                run_request["refresh_attempt"] = uuid.uuid4().hex
                run_id = hashlib.sha256(json.dumps(run_request, sort_keys=True).encode()).hexdigest()[:24]
                db.execute(
                    "INSERT INTO runs(id,strategy_id,mode,request,status,created_at) VALUES(?,?,?,?,?,?)",
                    (run_id, strategy_id, mode, json.dumps(run_request), "queued", utc_now()),
                )
            return self.get_run(run_id)
        run_id = hashlib.sha256(
            json.dumps(run_request, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:24]
        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO runs(id,strategy_id,mode,request,status,created_at) VALUES(?,?,?,?,?,?)",
                (run_id, strategy_id, mode, json.dumps(run_request), "queued", utc_now()),
            )
        return self.get_run(run_id)

    def retry(self, run_id: str) -> dict:
        current = self.get_run(run_id)
        halted = current["status"] == "succeeded" and (current.get("result") or {}).get("health") == "HALT"
        if current["status"] in ("failed", "cancelled") or halted:
            result_path = self.root / "runs" / run_id / "result.json"
            if result_path.is_file():
                result_path.replace(result_path.with_name(f"result.attempt-{current['attempts']}.json"))
            with self._db() as db:
                db.execute(
                    "UPDATE runs SET status='queued',error=NULL,result=NULL,finished_at=NULL WHERE id=? AND status IN ('failed','cancelled','succeeded')",
                    (run_id,),
                )
        return self.get_run(run_id)

    def _recover_failures(self, now: datetime | None = None) -> None:
        configured = self._configuration()
        if not configured:
            return
        now = now or datetime.now(UTC)
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM runs WHERE status='failed' AND mode IN ('refresh','infer','replay','train') "
                "UNION ALL SELECT * FROM runs WHERE status='succeeded' AND json_extract(result,'$.dependency_run_id') IS NOT NULL "
                "AND json_extract(result,'$.health')='HALT'"
            ).fetchall()
        for row in rows:
            if row["strategy_id"] not in configured:
                continue
            run = self._run_record(row)
            try:
                entry = self._entry(run["strategy_id"])
                attempts = min(5, max(0, int(entry.get("max_attempts", 3))))
                if run["attempts"] >= attempts:
                    continue
                dependency_id = (run.get("result") or {}).get("dependency_run_id")
                if dependency_id:
                    dependency = self.get_run(dependency_id)
                    if dependency["status"] != "succeeded" or (dependency.get("result") or {}).get("health") == "HALT":
                        continue
                delay = min(3600, max(1, int(entry.get("retry_delay_seconds", 60)))) * max(1, run["attempts"])
                finished = datetime.fromisoformat(run["finished_at"]) if run["finished_at"] else now
                if (now - finished).total_seconds() < delay:
                    continue
                request = run["request"]
                if request.get("runtime_revision") != self._fingerprint(entry, exclude_input=True):
                    continue
                if not request.get("refresh_run_id") and request.get("configuration_revision") != self._fingerprint(
                    entry, exclude_input=run["mode"] == "refresh",
                ):
                    continue
                self.retry(run["id"])
            except (OSError, ValueError, TypeError):
                logger.exception("量化任务的恢复配置不可用：%s", run["id"])

    def activate_model(self, strategy_id: str, run_id: str) -> dict:
        training = self.get_run(run_id)
        result = training.get("result") or {}
        if (
            training["strategy_id"] != strategy_id
            or training["mode"] != "train"
            or training["status"] != "succeeded"
            or result.get("validation", {}).get("status") != "passed"
            or not result.get("candidate", {}).get("sha256")
        ):
            raise ValueError("模型候选尚未通过验证")
        return self.submit({
            "strategy_id": strategy_id, "mode": "activate", "candidate_run_id": run_id,
        })

    def set_schedule(self, strategy_id: str, enabled: bool, hour: int, minute: int) -> dict:
        self._entry(strategy_id)
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError("运行时间无效")
        with self._config_lock:
            data = load_json(self.config_path, {})
            entry = next(row for row in data["strategies"] if row["id"] == strategy_id)
            entry["schedule"] = {"enabled": bool(enabled), "hour": hour, "minute": minute}
            atomic_json(self.config_path, data)
        return self.get_strategy(strategy_id)

    def set_training_schedule(
        self, strategy_id: str, enabled: bool, day: int, hour: int, minute: int,
        rule: str | None = None,
    ) -> dict:
        self._entry(strategy_id)
        if strategy_id not in ("V3", "V6", "T5"):
            raise ValueError("该策略使用固定规则，无训练模型")
        if not 1 <= day <= 31 or not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError("训练计划时间无效")
        if rule is not None and rule not in ("first_saturday", "day_of_month"):
            raise ValueError("训练日历规则无效")
        with self._config_lock:
            data = load_json(self.config_path, {})
            entry = next(row for row in data["strategies"] if row["id"] == strategy_id)
            chosen_rule = rule or entry.get("training_schedule", {}).get("rule", "first_saturday")
            entry["training_schedule"] = {
                "enabled": bool(enabled), "day": day, "hour": hour, "minute": minute, "rule": chosen_rule,
            }
            atomic_json(self.config_path, data)
        return self.get_strategy(strategy_id)

    def start(self) -> bool:
        if self.thread and self.thread.is_alive():
            return True
        lease = sqlite3.connect(self.root / "runner.sqlite", timeout=0, check_same_thread=False)
        try:
            lease.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            lease.close()
            return False
        self.lease = lease
        self.owner_token = uuid.uuid4().hex
        atomic_json(self.root / "worker_owner.json", {
            "schema_version": 1, "pid": os.getpid(), "token": self.owner_token,
            "state": "running", "started_at": utc_now(),
        })
        self.stopping.clear()
        with self._db() as db:
            db.execute(
                "UPDATE runs SET status='queued',error='上次进程中断，等待恢复' WHERE status='running'"
            )
        self.thread = threading.Thread(target=self._loop, name="pbcio-quant", daemon=True)
        self.thread.start()
        return True

    def stop(self) -> None:
        self.stopping.set()
        if self.thread:
            self.thread.join(timeout=8)
        if self.lease and not (self.thread and self.thread.is_alive()):
            path = self.root / "worker_owner.json"
            owner = load_json(path, {})
            if owner.get("token") == self.owner_token:
                atomic_json(path, {**owner, "state": "stopped", "stopped_at": utc_now()})
            self.lease.close()
            self.lease = None

    def _has_daily_run(self, strategy_id: str, period: str) -> bool:
        with self._db() as db:
            return db.execute(
                "SELECT 1 FROM runs WHERE strategy_id=? AND mode='infer' "
                "AND json_extract(request,'$.schedule_period')=? LIMIT 1",
                (strategy_id, period),
            ).fetchone() is not None

    def _next_daily_at(self, strategy_id: str, schedule: dict, now: datetime) -> str | None:
        if not schedule.get("enabled"):
            return None
        try:
            at = now.replace(hour=int(schedule.get("hour", 18)), minute=int(schedule.get("minute", 45)),
                             second=0, microsecond=0)
        except (TypeError, ValueError):
            return None
        if self._has_daily_run(strategy_id, now.strftime("daily:%Y-%m-%d")):
            at += timedelta(days=1)
        while not daily_session(at.date()):
            at += timedelta(days=1)
        return at.isoformat()

    def _schedule(self, now: datetime | None = None) -> None:
        now = now.astimezone(CN) if now else datetime.now(CN)
        is_session = daily_session(now.date())
        for strategy_id, entry in self._configuration().items():
            training = entry.get("training_schedule", {})
            scheduled_day = min(int(training.get("day", 1)), calendar.monthrange(now.year, now.month)[1])
            training_time_ready = (now.hour, now.minute) >= (int(training.get("hour", 8)), int(training.get("minute", 5)))
            training_date_ready = (
                now.weekday() == 5 and now.day <= 7
                if training.get("rule", "first_saturday") == "first_saturday"
                else now.day >= scheduled_day
            )
            if training.get("enabled") and training_date_ready and training_time_ready:
                month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
                with self._db() as db:
                    attempted = db.execute(
                        "SELECT 1 FROM runs WHERE strategy_id=? AND mode='train' AND created_at>=? "
                        "AND json_extract(request,'$.schedule_period')=? LIMIT 1",
                        (strategy_id, month_start.isoformat(), now.strftime("monthly:%Y-%m")),
                    ).fetchone()
                if attempted is None:
                    try:
                        self.submit({"strategy_id": strategy_id, "mode": "train", "_schedule_period": now.strftime("monthly:%Y-%m")})
                    except (OSError, ValueError, TypeError):
                        logger.exception("量化训练计划的输入未就绪：%s", strategy_id)
            schedule = entry.get("schedule", {})
            if not schedule.get("enabled") or not is_session:
                continue
            if (now.hour, now.minute) < (int(schedule.get("hour", 18)), int(schedule.get("minute", 45))):
                continue
            period = now.strftime("daily:%Y-%m-%d")
            if self._has_daily_run(strategy_id, period):
                continue
            try:
                self.submit({"strategy_id": strategy_id, "mode": "infer", "_schedule_period": period})
            except (OSError, ValueError, TypeError):
                logger.exception("量化计划的输入尚未就绪：%s", strategy_id)

    def _loop(self) -> None:
        while not self.stopping.is_set():
            try:
                self._schedule()
                self._recover_failures()
                self.tick()
            except Exception:
                logger.exception("量化任务运行失败，状态保留以供重试")
            self.stopping.wait(2)

    def tick(self) -> dict | None:
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM runs WHERE status='queued' ORDER BY created_at,rowid LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            run_id = row["id"]
            db.execute(
                "UPDATE runs SET status='running',started_at=?,error=NULL,attempts=attempts+1 WHERE id=?",
                (utc_now(), run_id),
            )
        run = self.get_run(run_id)
        output = self.root / "runs" / run_id
        output.mkdir(parents=True, exist_ok=True)
        request = run["request"]
        try:
            entry = self._entry(run["strategy_id"])
            dependency_id = request.get("refresh_run_id")
            if dependency_id:
                dependency = self.get_run(dependency_id)
                health = (dependency.get("result") or {}).get("health")
                if dependency["status"] not in TERMINAL:
                    with self._db() as db:
                        db.execute("UPDATE runs SET status='queued' WHERE id=?", (run_id,))
                    return self.get_run(run_id)
                if dependency["status"] != "succeeded" or health == "HALT":
                    result = {
                        "strategy_id": run["strategy_id"], "signals": [], "health": "HALT",
                        "reason": "输入更新未通过，原模拟持仓保留",
                        "dependency_run_id": dependency_id,
                        "paper": {"keep_existing_positions": True, "trades": []},
                    }
                    with self._db() as db:
                        db.execute(
                            "UPDATE runs SET status='succeeded',result=?,finished_at=? WHERE id=?",
                            (json.dumps(result), utc_now(), run_id),
                        )
                    return self.get_run(run_id)
                if not request.get("date_explicit"):
                    request["resolved_date"] = self.input_as_of(entry) or request["date"]
                request["configuration_revision"] = self._fingerprint(entry)
                with self._db() as db:
                    db.execute("UPDATE runs SET request=? WHERE id=?", (json.dumps(request), run_id))
            revision = self._fingerprint(entry, exclude_input=run["mode"] == "refresh")
            if request.get("configuration_revision") != revision or (
                request.get("runtime_revision") != self._fingerprint(entry, exclude_input=True)
            ):
                raise RuntimeError("策略运行入口或输入版本已更新，请重新提交任务")
            command = [
                str(Path(entry["python"]).expanduser()),
                str(Path(entry["runner"]).expanduser()),
                "--strategy", run["strategy_id"],
                "--mode", run["mode"],
                "--date", request.get("resolved_date", request["date"]),
                "--output", str(output),
                "--tsp-data-dir", str(self.data_dir),
            ]
            for field in ("start_date", "end_date"):
                if request.get(field):
                    command.extend(["--" + field.replace("_", "-"), request[field]])
            if request.get("candidate_run_id"):
                command.extend(["--candidate", str(self.root / "runs" / request["candidate_run_id"])])
            # Models and source paths never leave local configuration or task logs.
            timeout_value = entry.get(
                "refresh_timeout_seconds" if run["mode"] == "refresh" else "timeout_seconds", 900
            )
            timeout = min(10800 if run["mode"] == "refresh" else 7200, max(30, int(timeout_value)))
            atomic_json(output / "owner_claim.json", {"pid": os.getpid(), "token": self.owner_token, "run_id": run_id})
            with (output / "process.log").open("ab") as log:
                process = subprocess.Popen(
                    command, cwd=output, stdout=log, stderr=log, shell=False, start_new_session=os.name != "nt"
                )
                started = time.monotonic()
                while process.poll() is None:
                    if self.stopping.wait(0.25) or time.monotonic() - started > timeout:
                        if os.name == "nt":
                            process.terminate()
                        else:
                            os.killpg(process.pid, signal.SIGTERM)
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            if os.name == "nt":
                                process.kill()
                            else:
                                os.killpg(process.pid, signal.SIGKILL)
                            process.wait()
                        raise RuntimeError("量化任务已停止或达到运行时限")
            if process.returncode:
                raise RuntimeError("私有策略运行失败，详情保存在本机任务日志")
            result_path = output / "result.json"
            if not result_path.is_file() or result_path.stat().st_size > 8 * 1024 * 1024:
                raise RuntimeError("策略没有产生可验证的结果")
            result = clean_result(load_json(result_path, {}))
            if result.get("strategy_id") != run["strategy_id"]:
                raise RuntimeError("策略结果与任务不符")
            if not isinstance(result.get("signals"), list):
                raise RuntimeError("策略信号结构无效")
            if run["mode"] == "refresh" and result.get("health") == "HALT":
                raise RuntimeError("输入更新未通过，已保持模拟持仓并等待重试")
            encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
            with self._db() as db:
                db.execute(
                    "UPDATE runs SET status='succeeded',result=?,finished_at=?,error=NULL WHERE id=?",
                    (encoded, utc_now(), run_id),
                )
        except (OSError, ValueError, TypeError, RuntimeError, KeyError, sqlite3.Error) as exc:
            # A runner's raw exception may contain local paths or credentials.
            reason = str(exc) if isinstance(exc, RuntimeError) else "本地运行配置或结果读取失败"
            interrupted = self.stopping.is_set()
            with self._db() as db:
                db.execute(
                    "UPDATE runs SET status=?,error=?,finished_at=? WHERE id=?",
                    ("queued" if interrupted else "failed",
                     "服务重启，等待从检查点恢复" if interrupted else reason,
                     None if interrupted else utc_now(), run_id),
                )
        return self.get_run(run_id)
