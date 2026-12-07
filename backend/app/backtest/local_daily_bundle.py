"""Write a workbench-owned daily snapshot using the existing replay fact units."""

import json
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, localcontext
from hashlib import file_digest
from pathlib import Path

import polars as pl

from app.services.engine_jobs.artifact_records import read_document
from app.services.engine_jobs.local_snapshot_models import LocalDailyPlan
from app.services.engine_jobs.storage import JobError
from app.services.fs_utils import atomic_write_text
from app.tickflow.local_daily import LocalDailySnapshotInputs

from .native_daily_snapshot import (
    _CUMULATIVE_FACT,
    _DECIMAL_BOUND,
    _PRICES,
    _REPOSITORY_DAY,
    DailySnapshotScope,
    _aware,
    _identity,
    _midnight,
    _verified_member,
)

_FORMAT = "pbcio-local-daily-snapshot"
_SOURCE = "local_archive"
_SCALE = Decimal("0.000000000001")
_FIXED = pl.Decimal(38, 12)
_STAMP = pl.Datetime("us", "UTC")
_BAR_FIELDS = {
    "schema_version": pl.String, "instrument_id": pl.String, "trading_date": pl.Date,
    "timeframe": pl.String, "price_basis": pl.String, "quote_currency": pl.String, "quantity_unit": pl.String,
    "session_id": pl.String, "source_id": pl.String, "bar_start": _STAMP, "bar_end": _STAMP,
    "available_at": _STAMP, "ingested_at": _STAMP, "is_final": pl.Boolean,
    **dict.fromkeys((*_PRICES, "volume", "turnover"), _FIXED),
}
_FACTOR_FIELDS = {
    "instrument_id": pl.String, "factor_id": pl.String, "definition_id": pl.String, "baseline_id": pl.String,
    "factor_kind": pl.String, "source_id": pl.String, "effective_at": _STAMP, "available_at": _STAMP,
    "cancelled": pl.Boolean, "value": _FIXED,
}


@dataclass(frozen=True)
class LocalDailyBundle:
    snapshot_id: str
    cutoff: datetime
    scope: DailySnapshotScope | None
    datasets: tuple[dict, ...]


def _fixed(value: float, *, scale: int = 1, round_value: bool = False) -> Decimal:
    with localcontext() as context:
        context.prec = 96
        number = Decimal(str(value)) * scale
        if not number.is_finite() or abs(number) >= _DECIMAL_BOUND:
            raise ValueError("日 K 或除权因子超出快照的数值范围")
        result = number.quantize(_SCALE)
        if (not round_value and result != number) or (number and not result) or abs(result) >= _DECIMAL_BOUND:
            raise ValueError("日 K 或除权因子超出快照的数值精度")
        return result


def _bar_facts(inputs, instruments):
    for row in inputs.bars.iter_rows(named=True):
        day = row["date"]
        yield {
            "schema_version": "2.0", "instrument_id": instruments[row["symbol"]], "trading_date": day,
            "timeframe": "1d", "price_basis": "raw", "quote_currency": "CNY", "quantity_unit": "share",
            "session_id": _REPOSITORY_DAY, "source_id": _SOURCE,
            "bar_start": _midnight(day), "bar_end": _midnight(day + timedelta(days=1)),
            "available_at": inputs.observed_at, "ingested_at": inputs.observed_at, "is_final": True,
            **{name: _fixed(row[name]) for name in _PRICES},
            "volume": _fixed(row["volume"], scale=100),
            "turnover": None if row["amount"] is None else _fixed(row["amount"]),
        }


def _factor_facts(inputs, instruments, start):
    baseline = f"v1:{_SOURCE}:{start}"
    levels = {}
    for symbol in sorted(inputs.factor_covered_symbols):
        levels[symbol] = 1.0
        yield _factor(instruments[symbol], start, baseline, inputs.observed_at, 1.0)
    for symbol, day, event in inputs.factor_events.iter_rows():
        # The cumulative series is normalised after any event on the baseline day.
        if symbol in levels and day > start:
            levels[symbol] *= event
            yield _factor(instruments[symbol], day, baseline, inputs.observed_at, levels[symbol])


def _factor(instrument, day, baseline, observed_at, level):
    return {
        "instrument_id": instrument, "factor_id": f"{instrument}:{day}", "definition_id": _CUMULATIVE_FACT,
        "baseline_id": baseline, "factor_kind": "cumulative_forward", "source_id": _SOURCE,
        "effective_at": _midnight(day), "available_at": observed_at, "cancelled": False,
        "value": _fixed(level, round_value=True),
    }


def _dataset(directory: Path, dataset_id, rows, scope, coverage, *, price_basis):
    temporary = directory / (dataset_id + ".parquet.pending")
    with temporary.open("xb") as stream:
        rows.write_parquet(stream)
        stream.flush()
        os.fsync(stream.fileno())
    with temporary.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
        size = os.fstat(stream.fileno()).st_size
    relative = f"datasets/{digest[:2]}/{digest}.parquet"
    target = directory / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.resolve() != target:
        raise ValueError("快照数据路径不能包含符号链接")
    os.replace(temporary, target)
    if os.name != "nt":
        for parent in (target.parent, target.parent.parent, directory):
            descriptor = os.open(parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
    data = {
        "dataset_id": dataset_id, "record_type": "bar" if price_basis else "adjustment_factor",
        "knowledge_basis": "latest_reconstruction", "source_ids": [_SOURCE], "price_basis": price_basis,
        "scope": scope, "coverage": {**coverage, "row_count": rows.height},
        "artifacts": [{"path": relative, "sha256": digest, "size_bytes": size, "row_count": rows.height}],
    }
    return {"version_id": _identity(data), "contents": data}


def _coverage(expected, actual, issues):
    status = "complete" if expected == actual else "partial" if actual else "empty"
    return {"requested_units": expected, "completed_units": actual, "status": status, "issues": issues}


def write_local_daily_bundle(directory: Path, plan: LocalDailyPlan, inputs: LocalDailySnapshotInputs) -> None:
    """Commit the manifest only after both immutable fact tables are durable."""
    directory.mkdir(parents=True, exist_ok=True)
    directory = directory.resolve()
    manifest = directory / "bundle.json"
    if manifest.exists():
        raise JobError("DATA_CONFLICT", "此快照尝试已经发布")
    request = plan.request
    if inputs.revision != plan.source_revision:
        raise JobError("DATA_CONFLICT", "原始日 K 或除权因子与已检查的版本不一致")
    if inputs.observed_at < _midnight(request.end + timedelta(days=1)):
        raise ValueError("快照结束日期必须为已经结束的北京时间日期")
    instruments = {symbol: f"cn-stock-{symbol.lower()}" for symbol in request.symbols}
    interval = {
        "market_id": "cn.equity", "asset_class": "equity", "instrument_ids": sorted(instruments.values()),
        "start": _midnight(request.start).isoformat(),
        "end": _midnight(request.end + timedelta(days=1)).isoformat(),
    }
    bars = pl.DataFrame(_bar_facts(inputs, instruments), schema=_BAR_FIELDS)
    factors = pl.DataFrame(_factor_facts(inputs, instruments, request.start), schema=_FACTOR_FIELDS)
    observed_count = inputs.bars.group_by("symbol").len()
    counts = dict(observed_count.iter_rows())
    partial = [
        {"instrument_id": instrument, "detail": f"本地日期分区中存在缺失的日 K（{counts.get(symbol, 0)}/{len(inputs.observed_day_partitions)}）"}
        for symbol, instrument in instruments.items()
        if counts.get(symbol, 0) < len(inputs.observed_day_partitions)
    ]
    unknown_factors = [
        {"instrument_id": instrument, "detail": "所选日期的除权数据覆盖未核实，请同步复权因子后重新生成快照"}
        for symbol, instrument in instruments.items() if symbol not in inputs.factor_covered_symbols
    ]
    datasets = [
        _dataset(
            directory, "daily-raw", bars,
            {**interval, "bar_convention_id": _REPOSITORY_DAY, "coverage_basis": "local_session_partitions"},
            _coverage(len(instruments) * len(inputs.observed_day_partitions), bars.height, partial), price_basis="raw",
        ),
        _dataset(
            directory, "factors", factors,
            {**interval, "coverage_basis": "confirmed_event_windows", "providers": list(inputs.factor_providers)},
            _coverage(len(instruments), len(inputs.factor_covered_symbols), unknown_factors), price_basis=None,
        ),
    ]
    contents = {
        "format": _FORMAT, "format_version": "1.0", "job_id": plan.plan_id,
        "symbols": instruments, "start": request.start.isoformat(), "end": request.end.isoformat(),
        "observed_at": inputs.observed_at.isoformat(), "source_revision": inputs.revision,
        "datasets": datasets,
    }
    document = {**contents, "snapshot_id": _identity(contents)}
    atomic_write_text(manifest, json.dumps(document, ensure_ascii=False, separators=(",", ":"), sort_keys=True), durable=True)


def read_local_daily_bundle(
    directory: Path, plan: LocalDailyPlan, *, verify_files=False, manifest: bytes | None = None,
) -> LocalDailyBundle:
    try:
        contents = json.loads(manifest if manifest is not None else read_document(directory / "bundle.json"))
        snapshot_id = contents.pop("snapshot_id")
        if (
            (contents["format"], contents["format_version"]) != (_FORMAT, "1.0")
            or _identity(contents) != snapshot_id
            or contents["job_id"] != plan.plan_id
            or contents["source_revision"] != plan.source_revision
            or (contents["start"], contents["end"]) != (plan.request.start.isoformat(), plan.request.end.isoformat())
            or contents["symbols"] != {symbol: f"cn-stock-{symbol.lower()}" for symbol in plan.request.symbols}
        ):
            raise ValueError("清单和已确认的快照计划不一致")
        datasets = tuple(contents["datasets"])
        bars, factors = (dataset["contents"] for dataset in datasets)
        if [bars["dataset_id"], factors["dataset_id"]] != ["daily-raw", "factors"]:
            raise ValueError("快照数据集不完整")
        for dataset in datasets:
            if _identity(dataset["contents"]) != dataset["version_id"]:
                raise ValueError("快照数据集版本不正确")
            if verify_files:
                for part in dataset["contents"]["artifacts"]:
                    with _verified_member(directory, part):
                        pass
        start, end = date.fromisoformat(contents["start"]), date.fromisoformat(contents["end"])
        scope = None
        verified_window = factors["scope"].get("coverage_basis") == "confirmed_event_windows"
        if (
            verified_window and factors["coverage"]["status"] == "complete"
            and bars["coverage"]["status"] in {"complete", "partial"}
        ):
            scope = DailySnapshotScope(
                start, end, {identifier: symbol for symbol, identifier in contents["symbols"].items()},
                _SOURCE, f"v1:{_SOURCE}:{start}", tuple(bars["artifacts"]), tuple(factors["artifacts"]),
            )
        cutoff = _aware(contents["observed_at"])
        if cutoff < _midnight(end + timedelta(days=1)):
            raise ValueError("快照观察时间早于区间定版")
        if not verified_window:
            # Present current verification status without changing the archived manifest or its identity.
            factors["coverage"] = {
                **factors["coverage"], "status": "empty", "completed_units": 0,
                "issues": [{"detail": "旧快照缺少区间核验。同步复权因子后可重新生成。"}],
            }
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        raise JobError("ARTIFACT_CORRUPT", "本地日线快照清单或数据校验失败") from exc
    return LocalDailyBundle(snapshot_id, cutoff, scope, datasets)
