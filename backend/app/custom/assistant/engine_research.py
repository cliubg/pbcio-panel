"""Read the selected research artifact from the workbench's own job index."""

from datetime import date
from typing import Literal

from pydantic import BaseModel

from app.services.engine_jobs.artifact_records import read_published_report
from app.services.engine_jobs.local_snapshot_models import LOCAL_DAILY_NODE
from app.services.engine_jobs.schedule_catalog import ScheduleCatalog
from app.services.engine_jobs.snapshot_query import read_snapshot_daily_bars, read_snapshot_summary
from app.snapshot_refs import (
    SNAPSHOT_PRICE_BASES,
    DailySnapshotRef,
    DataDigest,
    NodeId,
    PinnedBacktestInput,
    SnapshotPriceBasis,
)

GET_ENGINE_RESEARCH = "get_engine_research"


class EngineResearchSelection(BaseModel):
    view: Literal["jobs", "job", "snapshot", "schedules"]
    job_id: DataDigest | None = None
    node_id: NodeId | None = None
    snapshot_id: DataDigest | None = None
    schedule_id: DataDigest | None = None
    price_basis: SnapshotPriceBasis | None = None


def selected_research(ctx) -> EngineResearchSelection:
    return EngineResearchSelection.model_validate(ctx.engine_research or {"view": "jobs"})


def _require_store(ctx):
    if ctx.engine_job_store is None:
        raise ValueError("当前工作台的研究任务索引不可用")
    return ctx.engine_job_store


def selected_snapshot(ctx, selection):
    if not selection.job_id or not selection.node_id:
        raise ValueError("请先打开一份已发布的日线快照")
    summary = read_snapshot_summary(
        _require_store(ctx), selection.job_id, selection.node_id,
        engine_available=ctx.engine_job_manager is not None,
    )
    if selection.snapshot_id and selection.snapshot_id != summary["snapshot_id"]:
        raise ValueError("页面的快照版本已变化，请重新打开该快照后再提问")
    return summary


def prepare_snapshot_backtest(args, ctx) -> PinnedBacktestInput:
    if not isinstance(args.get("strategy_id"), str) or not args["strategy_id"].strip():
        raise ValueError("请先选择要回测的策略")
    selection = selected_research(ctx)
    snapshot = selected_snapshot(ctx, selection)
    scope = snapshot["backtest"]
    if not scope:
        raise ValueError("当前快照的原始日 K 与复权因子覆盖不足，暂不能运行日线回测")
    price_basis = args.get("price_basis")
    if price_basis is None:
        price_basis = selection.price_basis or "qfq"
    if args.get("asset_type") not in (None, "stock") or price_basis not in SNAPSHOT_PRICE_BASES:
        raise ValueError("此快照支持 A 股日线前复权和后复权回测")
    start = date.fromisoformat(str(args["start"])) if args.get("start") else scope["start"]
    end = date.fromisoformat(str(args["end"])) if args.get("end") else scope["end"]
    if not scope["start"] <= start <= end <= scope["end"]:
        raise ValueError("回测起止日期必须在已发布快照的日期范围内")
    symbols = args.get("symbols", scope["symbols"])
    available = set(scope["symbols"])
    if not isinstance(symbols, (list, tuple)) or not symbols or any(
        not isinstance(symbol, str) or symbol not in available for symbol in symbols
    ):
        raise ValueError("回测标的必须来自已发布快照")
    return PinnedBacktestInput(
        snapshot=DailySnapshotRef(job_id=selection.job_id, node_id=selection.node_id, snapshot_id=snapshot["snapshot_id"]),
        symbols=tuple(sorted(set(symbols))), start=start, end=end, price_basis=price_basis,
    )


def _fields(data, fields):
    return {key: data[key] for key in fields if key in data}


def _job_summary(job):
    return _fields(job, ("job_id", "kind", "status", "created_at", "updated_at"))


def _snapshot_values(snapshot, selection, published_at):
    scope = snapshot["backtest"]
    reference = {"kind": "engine_job", "job_id": selection.job_id, "node_id": selection.node_id}
    if scope:
        reference.update(kind="snapshot_backtest", snapshot_id=snapshot["snapshot_id"])
        if selection.price_basis == "hfq":
            reference["price_basis"] = selection.price_basis
        scope = {
            **scope, "symbols": scope["symbols"][:20], "symbol_count": len(scope["symbols"]),
            "price_basis": selection.price_basis or "qfq",
            "available_price_bases": SNAPSHOT_PRICE_BASES,
        }
    datasets = []
    for dataset in snapshot["datasets"][:16]:
        coverage = dataset["coverage"]
        datasets.append({
            **_fields(dataset, ("dataset_id", "record_type", "version_id", "knowledge_basis", "price_basis")),
            "source_ids": dataset["source_ids"][:8],
            "scope": _fields(
                dataset["scope"], ("start", "end", "market_id", "asset_class", "coverage_basis", "bar_convention_id", "providers"),
            ),
            "coverage": {
                **_fields(coverage, ("status", "requested_units", "completed_units", "row_count")),
                "issues": [
                    {**_fields(issue, ("instrument_id", "trading_date", "code")), "detail": str(issue.get("detail", ""))[:160]}
                    for issue in coverage.get("issues", [])[:6]
                ],
            },
        })
    return {
        "snapshot_id": snapshot["snapshot_id"], "published_at": published_at,
        "backtest": scope, "datasets": datasets, "dataset_count": len(snapshot["datasets"]),
        "reference": reference,
    }


def _schedule_values(ctx, selection):
    if ctx.engine_job_store is None:
        return {"view": "schedules", "status": "unavailable", "message": "触发计划服务暂不可用"}
    schedules = ScheduleCatalog(ctx.engine_job_store, ctx.local_daily_snapshot_manager, ctx.engine_job_manager)
    fields = (
        "schedule_id", "kind", "status", "enabled", "next_due_at", "updated_at",
        "last_error", "last_cutoff", "execution_available",
    )

    def summary(item):
        value = _fields(item, fields)
        request = item.get("request") or {}
        value["schedule_key"] = request.get("schedule_key")
        if item.get("kind") == "local_daily":
            symbols = request["symbols"]
            value.update(trigger="本地已结束交易日的日线归档和复权区间核验", window_days=request["window_days"],
                         symbol_count=len(symbols), symbols=symbols[:20])
        return value

    if not selection.schedule_id:
        items = schedules.list(limit=10)
        return {"view": "schedules", "items": [summary(item) for item in items],
                "archive_error": schedules.archive_error}
    schedule = schedules.get(selection.schedule_id)
    deliveries = schedules.deliveries(selection.schedule_id, limit=5)
    return {
        "view": "schedules", "schedule": summary(schedule),
        "deliveries": [
            _fields(item, ("delivery_id", "due_at", "status", "trading_date", "job_id", "previous_job_ids", "error"))
            for item in deliveries
        ],
    }


def get_engine_research(args, ctx):
    selection = selected_research(ctx)
    if selection.view == "schedules":
        return _schedule_values(ctx, selection)
    store = _require_store(ctx)
    if selection.view == "snapshot" and (not selection.job_id or not selection.node_id):
        raise ValueError("请先打开一份已发布的日线快照")
    if not selection.job_id:
        return {"view": "jobs", "items": [_job_summary(job) for job in store.list(limit=10)]}

    job = store.get(selection.job_id)
    node_id = selection.node_id
    if not node_id:
        plan = store.plan_document(selection.job_id)
        node_id = LOCAL_DAILY_NODE if plan["plan_version"] == "1.6" else plan["request"]["nodes"][0]["node_id"]
        selection = selection.model_copy(update={"node_id": node_id})
    stages = {key: stage for key, stage in job["nodes"].items() if key.startswith(node_id + ".")}
    if not stages:
        raise ValueError("该任务中没有当前选择的研究步骤，请重新选择")
    scope = {
        "view": selection.view, "job": _job_summary(job), "node_id": node_id,
        "stages": [
            {"stage": name, "status": state["status"],
             **_fields(state["attempts"][-1], ("finished_at", "progress"))}
            if state["attempts"] else {"stage": name, "status": state["status"]}
            for name, state in list(stages.items())[:40]
        ],
        "stage_count": len(stages),
        "reference": {"kind": "engine_job", "job_id": selection.job_id, "node_id": node_id},
    }
    snapshot_stage = stages.get(node_id + ".snapshot", {})
    if snapshot_stage.get("status") == "succeeded" and (selection.view == "snapshot" or node_id + ".report" not in stages):
        snapshot = selected_snapshot(ctx, selection)
        values = {**scope, **_snapshot_values(
            snapshot, selection, snapshot_stage["attempts"][-1]["finished_at"],
        )}
        if args.get("symbol"):
            replay = snapshot["backtest"]
            if not replay:
                raise ValueError("此快照缺少原始日K或完整复权因子")
            ref = DailySnapshotRef(job_id=selection.job_id, node_id=node_id, snapshot_id=snapshot["snapshot_id"])
            start = date.fromisoformat(str(args["start"])) if args.get("start") else replay["start"]
            end = date.fromisoformat(str(args["end"])) if args.get("end") else replay["end"]
            values["daily_bars"] = read_snapshot_daily_bars(
                store, ref, args["symbol"], start, end, selection.price_basis or "qfq", limit=20,
            )
        return values
    if selection.view == "snapshot":
        return {**scope, "backtest": None, "message": "该研究步骤的快照尚未发布"}
    if stages.get(node_id + ".report", {}).get("status") == "succeeded":
        report = read_published_report(store, selection.job_id, node_id)
        scope["report"] = _fields(report.summary, ("price_basis", "start", "end", "kind"))
        metrics = report.summary.get("metrics")
        if isinstance(metrics, dict):
            scope["report"]["metrics"] = {
                field: value for field, value in list(metrics.items())[:24]
                if isinstance(value, (int, float)) or (isinstance(value, str) and len(value) <= 80)
            }
        scope["report_artifact_id"] = report.execution.identity
    return scope
