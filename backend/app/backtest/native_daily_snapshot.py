"""Replay the host's published raw A-share daily and cumulative factor snapshots."""

import json
import os
from bisect import bisect_right
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from hashlib import file_digest, sha256
from pathlib import Path

import polars as pl
from pbcio_host_core.market_matrix import LEGACY_PRICE_SCALE

from app.market_time import CN_TZ
from app.services.engine_jobs.artifact_records import ArtifactReference, read_document
from app.services.engine_jobs.storage import JobError
from app.snapshot_refs import SNAPSHOT_PRICE_BASES

_REPOSITORY_DAY = "cn.equity.v1.repository.beijing-date"
_CUMULATIVE_FACT = "tivelo.cn.v1.ex-factor.cum-f64-dec12"
_DECIMAL_BOUND = Decimal("1e26")
_PRICES = ("open", "high", "low", "close")
_SCHEMA = {
    "symbol": pl.String,
    "date": pl.Date,
    **dict.fromkeys(_PRICES, pl.Float64),
    "volume": pl.Float64,
    "amount": pl.Float64,
    **{f"raw_{name}": pl.Float64 for name in _PRICES},
}


@dataclass(frozen=True)
class DailySnapshotScope:
    start: date
    end: date
    symbols: dict[str, str]
    source_id: str
    baseline_id: str
    bars: tuple[dict, ...]
    factors: tuple[dict, ...]

    def price_anchor_date(self, price_basis: str) -> date:
        if price_basis not in SNAPSHOT_PRICE_BASES:
            raise ValueError("日线快照支持前复权和后复权")
        return self.start if price_basis == "hfq" else self.end


@dataclass(frozen=True)
class PublishedDailySnapshot:
    scope: DailySnapshotScope | None
    directory: Path
    cutoff: datetime
    snapshot_id: str
    artifact: ArtifactReference
    datasets: tuple[dict, ...]


def _identity(document) -> str:
    payload = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode("utf-8")).hexdigest()


def _aware(iso: str) -> datetime:
    stamp = datetime.fromisoformat(iso)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("快照时间缺少时区")
    return stamp.astimezone(UTC)


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=CN_TZ).astimezone(UTC)


def _scope(inputs, datasets) -> DailySnapshotScope:
    if len(inputs) != 2 or len(datasets) != 2:
        raise ValueError("快照需要同一范围的原始日K与完整复权因子")
    sources = {item["source"]["kind"]: item["source"] for item in inputs}
    daily = sources.get("tsp_repository_daily")
    factors = sources.get("tsp_repository_factors")
    if not daily or not factors:
        raise ValueError("快照需要同一范围的原始日K与完整复权因子")
    request = daily["request"]
    factor_request = factors["request"]
    provider = daily["expected_provider"]
    if (
        daily["layout"] != "daily_raw_v1" or request["price_basis"] != "raw" or request["timeframe"] != "1d"
        or factors["layout"] != "event_factors_v1" or factors["representation"] != "cumulative_forward"
        or daily["symbols"] != factors["symbols"] or provider != factors["expected_provider"]
        or any(request[key] != factor_request[key] for key in ("start", "end", "instrument_ids", "market_id", "asset_class"))
        or (request["market_id"], request["asset_class"]) != ("cn.equity", "equity")
    ):
        raise ValueError("快照需要同一范围的原始日K与完整复权因子")
    symbols = {entry["instrument_id"]: entry["symbol"] for entry in daily["symbols"]}
    if set(symbols) != set(request["instrument_ids"]) or len(symbols) != len(set(symbols.values())):
        raise ValueError("快照证券代码映射不完整或重复")

    bar_data = datasets[request["dataset_id"]]["contents"]
    factor_data = datasets[factor_request["dataset_id"]]["contents"]
    for data, fact_type in ((bar_data, "bar"), (factor_data, "adjustment_factor")):
        if (data["record_type"] != fact_type or data["source_ids"] != [provider]
                or any(data["scope"][key] != request[key] for key in ("start", "end", "instrument_ids", "market_id", "asset_class"))):
            raise ValueError("快照数据集与原锁定来源或范围不一致")
    if (
        bar_data["price_basis"] != "raw" or bar_data["scope"]["bar_convention_id"] != _REPOSITORY_DAY
        or bar_data["coverage"]["status"] not in {"complete", "partial"}
        or factor_data["coverage"]["status"] != "complete"
    ):
        raise ValueError("快照需要同一范围的原始日K与完整复权因子")
    since, until = (_aware(request[key]).astimezone(CN_TZ) for key in ("start", "end"))
    if since >= until or since.time() != time.min or until.time() != time.min:
        raise ValueError("日线快照区间必须使用北京时间日界")
    baseline = date.fromisoformat(factors["baseline_date"])
    return DailySnapshotScope(since.date(), until.date() - timedelta(days=1), symbols, provider,
                              f"v1:{provider}:{baseline}", tuple(bar_data["artifacts"]), tuple(factor_data["artifacts"]))


def _published_manifest(store, job_id, node_id):
    stage_id = node_id + ".snapshot"
    nodes = store.get(job_id)["nodes"]
    stage = nodes.get(stage_id)
    if not stage or stage["status"] != "succeeded" or not stage["attempts"]:
        raise JobError("STATE_CONFLICT", "快照节点尚未发布")
    attempt = stage["attempts"][-1]
    if type(attempt["number"]) is not int or not 1 <= attempt["number"] <= 10:
        raise JobError("ARTIFACT_CORRUPT", "快照执行记录无效")
    artifact = ArtifactReference.model_validate(stage["artifact"])
    if artifact.kind != "snapshot" or artifact.path != f"jobs/{job_id}/{stage_id}/{attempt['number']}/output":
        raise JobError("ARTIFACT_CORRUPT", "快照文件与发布位置不一致")
    directory = store.path(artifact.path)
    manifest = read_document(store.path(artifact.path, "bundle.json"))
    if sha256(manifest).hexdigest() != artifact.identity:
        raise JobError("ARTIFACT_CORRUPT", "快照清单与已发布记录不符")
    return nodes, attempt, artifact, directory, manifest


def open_daily_snapshot(store, job_id, node_id, expected_snapshot_id=None) -> PublishedDailySnapshot:
    plan = store.plan_document(job_id)
    if plan["plan_version"] == "1.6":
        from app.services.engine_jobs.local_snapshot_models import LOCAL_DAILY_NODE

        from .local_daily_bundle import read_local_daily_bundle

        if node_id != LOCAL_DAILY_NODE:
            raise JobError("NOT_FOUND", "任务中没有这个快照节点")
        _, _, artifact, directory, manifest = _published_manifest(store, job_id, node_id)
        local = read_local_daily_bundle(directory, store.plan(job_id), manifest=manifest)
        if expected_snapshot_id is not None and local.snapshot_id != expected_snapshot_id:
            raise ValueError("快照标识已改变，请从引擎研究重新打开")
        return PublishedDailySnapshot(local.scope, directory, local.cutoff, local.snapshot_id, artifact, local.datasets)

    locked = next((item for item in plan["inputs"] if item["request"]["node_id"] == node_id), None)
    if locked is None or not locked.get("preparation"):
        raise JobError("NOT_FOUND", "任务中没有这个快照节点")
    nodes, attempt, artifact, directory, manifest = _published_manifest(store, job_id, node_id)
    bundle = json.loads(manifest)
    if (bundle["format"], bundle["format_version"], bundle["encoding"]) != ("tivelo-snapshot-bundle", "1.0", "parquet-v2"):
        raise ValueError("当前工作台不支持此快照文件格式")
    snapshot = bundle["snapshot"]
    snapshot_id = snapshot["snapshot_id"]
    if expected_snapshot_id is not None and snapshot_id != expected_snapshot_id:
        raise ValueError("快照标识已改变，请从引擎研究重新打开")
    contents = snapshot["contents"]
    if _identity(contents) != snapshot_id or (contents["schema_version"], contents["hash_encoding"]) != ("2.0", "tivelo-json-v1"):
        raise JobError("ARTIFACT_CORRUPT", "已锁定的快照身份无法核对")
    datasets = {v["contents"]["dataset_id"]: v for v in bundle["datasets"]}
    versions = [{"dataset_id": key, "version_id": item["version_id"]} for key, item in datasets.items()]
    if len(datasets) != len(bundle["datasets"]) or versions != contents["datasets"]:
        raise JobError("ARTIFACT_CORRUPT", "快照数据集与发布清单不一致")
    sources = locked["preparation"]["sources"]
    scope = _scope(sources, datasets)
    for index, locked in enumerate(sources):
        dataset = datasets[locked["source"]["request"]["dataset_id"]]
        published = nodes[f"{node_id}.publish_{index:02d}"]
        if (published["status"] != "succeeded" or published["artifact"]["kind"] != "dataset"
                or dataset["version_id"] != published["artifact"]["identity"]
                or dataset["version_id"] != _identity(dataset["contents"])):
            raise JobError("ARTIFACT_CORRUPT", "快照引用的数据集与发布版本不一致")
    return PublishedDailySnapshot(scope, directory, _aware(attempt["finished_at"]), snapshot_id, artifact,
                                  tuple(bundle["datasets"]))


@contextmanager
def _verified_member(directory: Path, part):
    digest = part["sha256"]
    if not isinstance(digest, str) or len(digest) != 64 or set(digest) - set("0123456789abcdef"):
        raise ValueError("快照文件指纹格式无效")
    expected = f"datasets/{digest[:2]}/{digest}.parquet"
    if part["path"] != expected:
        raise ValueError("快照文件未使用内容寻址路径")
    filename = directory / expected
    if filename.resolve() != filename:
        raise ValueError("快照文件路径不能含符号链接")
    with filename.open("rb") as handle:
        initial = os.fstat(handle.fileno())
        if initial.st_size != part["size_bytes"] or file_digest(handle, "sha256").hexdigest() != digest:
            raise ValueError("快照文件内容与发布摘要不一致")
        handle.seek(0)
        yield handle
        final = os.fstat(handle.fileno())
    if (initial.st_size, initial.st_mtime_ns) != (final.st_size, final.st_mtime_ns):
        raise ValueError("快照文件在读取时改变")


def daily_snapshot_summary(store, job_id, node_id) -> dict:
    try:
        snapshot = open_daily_snapshot(store, job_id, node_id)
        for dataset in snapshot.datasets:
            for part in dataset["contents"]["artifacts"]:
                with _verified_member(snapshot.directory, part):
                    pass
        fields = ("dataset_id", "record_type", "knowledge_basis", "source_ids", "price_basis", "scope", "coverage")
        datasets = [
            {"version_id": dataset["version_id"], **{key: dataset["contents"][key] for key in fields}}
            for dataset in snapshot.datasets
        ]
    except (AttributeError, KeyError, TypeError) as exc:
        raise JobError("ARTIFACT_CORRUPT", "快照清单格式不正确") from exc
    scope = snapshot.scope
    return {
        "snapshot_id": snapshot.snapshot_id, "bundle_id": snapshot.artifact.identity, "path": snapshot.artifact.path,
        "backtest": {"symbols": sorted(scope.symbols.values()), "start": scope.start, "end": scope.end} if scope else None,
        "datasets": datasets,
    }


def _facts(directory: Path, artifacts):
    for part in artifacts:
        with _verified_member(directory, part) as handle:
            frame = pl.read_parquet(handle)
        if frame.height != part["row_count"]:
            raise ValueError("快照文件行数与索引不符")
        yield from frame.iter_rows(named=True)


def _number(value) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite() or value.copy_abs() >= _DECIMAL_BOUND:
        raise ValueError("快照行情或因子缺少有效定点数")
    return value


def _factor_index(scope, directory, bindings, cutoff):
    revisions = {}
    for row in _facts(directory, scope.factors):
        key = row["instrument_id"], row["factor_id"]
        if key[0] not in bindings or row["available_at"] > cutoff:
            continue
        expected = (_CUMULATIVE_FACT, scope.baseline_id, "cumulative_forward", scope.source_id)
        if tuple(row[field] for field in ("definition_id", "baseline_id", "factor_kind", "source_id")) != expected:
            raise ValueError("快照除权因子的定义、基线或来源不一致")
        current = revisions.get(key)
        if current is None or current["available_at"] < row["available_at"]:
            revisions[key] = row
        elif current["available_at"] == row["available_at"] and current != row:
            raise ValueError("快照包含同一时点的冲突因子修订")

    by_symbol = defaultdict(list)
    for row in revisions.values():
        if row["cancelled"] or row["effective_at"] > cutoff:
            continue
        value = _number(row["value"])
        if value <= 0:
            raise ValueError("快照累计除权因子必须为正")
        by_symbol[row["instrument_id"]].append((row["effective_at"], value))
    result = {}
    for instrument in bindings:
        pairs = sorted(by_symbol[instrument])
        dates = [stamp for stamp, _ in pairs]
        if len(set(dates)) != len(dates):
            raise ValueError("快照包含重复生效的累计除权因子")
        result[instrument] = (dates, [value for _, value in pairs])
    return result


def _raw_bars(scope, directory, bindings, start, end, cutoff):
    seen = set()
    for row in _facts(directory, scope.bars):
        instrument = row["instrument_id"]
        day = row["trading_date"]
        if instrument not in bindings or not start <= day <= end or row["available_at"] > cutoff:
            continue
        expected = ("2.0", "1d", "raw", "CNY", "share", _REPOSITORY_DAY, scope.source_id)
        fields = ("schema_version", "timeframe", "price_basis", "quote_currency", "quantity_unit", "session_id", "source_id")
        if (tuple(row[k] for k in fields) != expected
                or row["bar_start"] != _midnight(day) or row["bar_end"] != _midnight(day + timedelta(days=1))
                or not row["bar_end"] <= row["available_at"] <= row["ingested_at"]
                or not row["is_final"] or row["bar_end"] > cutoff):
            raise ValueError("快照日K的数据口径、时点或来源不一致")
        key = instrument, day
        if key in seen:
            raise ValueError("快照中同一证券和日期存在多条日K")
        seen.add(key)
        yield row


def read_daily_panel(scope, directory, bindings, start, end, cutoff, *, price_basis="qfq") -> pl.DataFrame:
    anchor_time = _midnight(scope.price_anchor_date(price_basis))
    if anchor_time > cutoff:
        raise ValueError("复权锚点晚于快照可知时间")
    backward = price_basis == "hfq"
    schema = {**_SCHEMA, LEGACY_PRICE_SCALE: pl.Float64} if backward else _SCHEMA
    rows = list(_raw_bars(scope, directory, bindings, start, end, cutoff))
    if not rows:
        return pl.DataFrame(schema=schema)
    index = _factor_index(scope, directory, {row["instrument_id"] for row in rows}, cutoff)
    output = []
    with localcontext() as context:
        context.prec = 96
        context.rounding = ROUND_HALF_EVEN
        for bar in rows:
            instrument = bar["instrument_id"]
            dates, factors = index[instrument]
            anchor = bisect_right(dates, anchor_time) - 1
            observed = bisect_right(dates, bar["bar_start"]) - 1
            if min(anchor, observed) < 0 or (observed + 1 < len(dates) and dates[observed + 1] < bar["bar_end"]):
                raise ValueError("快照缺少当日累计因子或日内因子发生变化")
            prices = {name: _number(bar[name]) for name in _PRICES}
            volume = _number(bar["volume"])
            amount = None if bar["turnover"] is None else _number(bar["turnover"])
            if (not prices["low"] <= min(prices["open"], prices["close"]) <= max(prices["open"], prices["close"]) <= prices["high"]
                    or volume < 0 or (amount is not None and amount < 0)):
                raise ValueError("快照日K价格边界或成交量额无效")
            adjusted = {name: round(value * factors[observed] / factors[anchor], 12) for name, value in prices.items()}
            if any(abs(value) >= _DECIMAL_BOUND or (prices[name] and not value) for name, value in adjusted.items()):
                raise ValueError("快照复权价格超出定点数范围")
            row = {
                "symbol": bindings[instrument], "date": bar["trading_date"],
                **{name: float(value) for name, value in adjusted.items()},
                "volume": float(volume / 100),
                "amount": None if amount is None else float(amount),
                **{f"raw_{name}": float(value) for name, value in prices.items()},
            }
            if backward:
                # The matcher needs the archived per-day scale for raw-price fills and lot sizing.
                row[LEGACY_PRICE_SCALE] = float(factors[observed] / factors[anchor])
            output.append(row)
    return pl.DataFrame(output, schema=schema).sort("symbol", "date")
