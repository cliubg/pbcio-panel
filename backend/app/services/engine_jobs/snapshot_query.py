"""Published snapshot summaries and daily prices shared by the workbench and its assistant."""

import polars as pl

from app.backtest.native_daily_snapshot import (
    daily_snapshot_summary,
    open_daily_snapshot,
    read_daily_panel,
)

from .local_snapshot_models import LOCAL_DAILY_JOB
from .storage import JobError


def read_snapshot_daily_bars(store, ref, symbol, start, end, price_basis, *, limit=None):
    try:
        published = open_daily_snapshot(store, ref.job_id, ref.node_id, ref.snapshot_id)
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        raise JobError("ARTIFACT_CORRUPT", "无法读取指定版本的日线快照") from exc
    scope = published.scope
    if scope is None:
        raise JobError("STATE_CONFLICT", "此快照缺少原始日K或完整复权因子")
    bindings = {instrument: code for instrument, code in scope.symbols.items() if code == symbol}
    if not bindings:
        raise JobError("NOT_FOUND", "该标的不在当前快照内")
    start, end = max(start, scope.start), min(end, scope.end)
    if start > end:
        raise ValueError("所选日期与快照范围没有交集")
    try:
        panel = read_daily_panel(
            scope, published.directory, bindings, start, end, published.cutoff, price_basis=price_basis,
        )
        columns = ("date", "open", "high", "low", "close", "volume", "raw_close", "raw_low")
        rows = panel.select(columns).with_columns(pl.col("date").cast(pl.String))
    except (AttributeError, OSError, ArithmeticError, KeyError, TypeError, ValueError, pl.exceptions.PolarsError) as exc:
        raise JobError("ARTIFACT_CORRUPT", "固定日K或复权因子校验失败") from exc
    return {
        "snapshot_id": published.snapshot_id, "symbol": symbol, "asset_type": "stock",
        "source": scope.source_id, "start": start.isoformat(), "end": end.isoformat(),
        "price_basis": price_basis, "anchor_date": scope.price_anchor_date(price_basis).isoformat(),
        "row_count": rows.height,
        "rows": (rows if limit is None else rows.tail(limit)).to_dicts(),
    }


def read_snapshot_summary(store, job_id, node_id, *, engine_available=False):
    if not engine_available or store.get(job_id).get("kind") == LOCAL_DAILY_JOB:
        return daily_snapshot_summary(store, job_id, node_id)

    from .daily_snapshot import daily_snapshot_scope, read_published_snapshot

    artifact, bundle, locked = read_published_snapshot(store, job_id, node_id)
    scope = daily_snapshot_scope(locked, bundle)
    return {
        "snapshot_id": bundle.snapshot.snapshot_id,
        "bundle_id": artifact.identity,
        "path": artifact.path,
        "backtest": {"symbols": sorted(scope.symbols.values()), "start": scope.start, "end": scope.end} if scope else None,
        "datasets": [
            {
                "version_id": version.version_id,
                **version.contents.model_dump(
                    mode="json",
                    include={"dataset_id", "record_type", "knowledge_basis", "source_ids", "price_basis", "scope", "coverage"},
                ),
            }
            for version in bundle.datasets
        ],
    }
