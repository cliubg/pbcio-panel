"""Range-scoped reads of the workbench's raw daily bars and adjustment events."""

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import polars as pl

from app.market_time import CN_TZ
from app.polars_guard import guarded_collect
from app.tickflow.adjustment_coverage import complete_adjustment_windows

_PRICES = ("open", "high", "low", "close")
_PRICE_SCHEMA = {"symbol": pl.String, "date": pl.Date, **dict.fromkeys(_PRICES, pl.Float64)}
_BAR_SCHEMA = {**_PRICE_SCHEMA, "volume": pl.Float64, "amount": pl.Float64, "quote_ts": pl.Int64}


class LocalDailyRevisionError(ValueError):
    """The requested local archive was replaced after snapshot admission."""


class LocalDailyAwaitingCoverage(ValueError):
    """The scheduled range has yet to acquire verified adjustment coverage."""


@dataclass(frozen=True)
class LocalDailySnapshotInputs:
    bars: pl.DataFrame
    factor_events: pl.DataFrame
    factor_covered_symbols: frozenset[str]
    observed_day_partitions: tuple[date, ...]
    revision: str
    observed_at: datetime
    factor_providers: tuple[str, ...] = ()


@dataclass(frozen=True)
class _InputFile:
    path: Path
    stamp: tuple[int, int, int, int, int]


def _file_identity(path: Path) -> _InputFile:
    if path.is_symlink():
        raise ValueError("原始日 K 或复权因子归档不能使用符号链接")
    stat = path.stat()
    if not path.is_file():
        raise ValueError("原始日 K 或复权因子归档不是普通文件")
    return _InputFile(path, (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))


def _daily_partitions(
    table: Path, start: date, end: date, *, required: bool = True,
) -> dict[date, tuple[_InputFile, ...]]:
    if start > end:
        raise ValueError("开始日期不能晚于结束日期")
    if table.is_symlink():
        raise ValueError("原始日 K 目录不能使用符号链接")
    partitions = {}
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        directory = table / f"date={day}"
        if directory.is_symlink():
            raise ValueError("原始日 K 日期分区不能使用符号链接")
        members = tuple(_file_identity(path) for path in sorted(directory.glob("*.parquet")))
        if members:
            partitions[day] = members
    if required and not partitions:
        raise ValueError("回测区间没有本地原始日 K，请先同步行情")
    return partitions


def archived_daily_symbols(table: Path, start: date, end: date) -> set[str]:
    partitions = _daily_partitions(table, start, end, required=False)
    files = [file.path for members in partitions.values() for file in members]
    if not files:
        return set()
    rows = guarded_collect(pl.scan_parquet(files, glob=False).select(pl.col("symbol").drop_nulls().unique()))
    return set(rows["symbol"])


def recent_archived_daily_scope(
    table: Path, start: date, end: date,
) -> tuple[date, date, tuple[str, ...]] | None:
    partitions = _daily_partitions(table, start, end, required=False)
    if not partitions:
        return None
    latest = max(partitions)
    symbols = archived_daily_symbols(table, latest, latest)
    return (min(partitions), latest, tuple(sorted(symbols))) if symbols else None


def _factor_archive(root: Path) -> _InputFile:
    directory = root / "adj_factor"
    if directory.is_symlink():
        raise ValueError("复权因子归档目录不能使用符号链接")
    try:
        return _file_identity(directory / "all.parquet")
    except FileNotFoundError as exc:
        raise ValueError("缺少本地复权因子归档，请先同步除权因子") from exc


def _source_revision(root: Path, partitions, factors: _InputFile) -> str:
    files = [file for members in partitions.values() for file in members] + [factors]
    items = [(file.path.relative_to(root).as_posix(), file.stamp) for file in files]
    payload = json.dumps(["local-daily-v1", items], separators=(",", ":")).encode()
    return sha256(payload).hexdigest()


def local_daily_snapshot_revision(table: Path, start: date, end: date) -> str:
    return _source_revision(table.parent, _daily_partitions(table, start, end), _factor_archive(table.parent))


def _read_raw(partitions, symbols, schema, *, nullable_columns=False) -> pl.DataFrame:
    files = [file.path for members in partitions.values() for file in members]
    query = pl.scan_parquet(
        files, glob=False, hive_partitioning=True, extra_columns="ignore",
        schema=schema,
        missing_columns="insert" if nullable_columns else "raise",
        cast_options=pl.ScanCastOptions(float_cast="upcast", integer_cast="allow-float"),
    )
    if symbols:
        query = query.filter(pl.col("symbol").is_in(symbols))
    rows = guarded_collect(query.select(list(schema)).sort("symbol", "date"))
    if rows.is_empty():
        raise ValueError("所选标的没有本地原始日 K，请先同步行情")
    return rows


def read_backtest_raw_prices(table: Path, symbols, start: date, end: date) -> pl.DataFrame:
    try:
        partitions = _daily_partitions(table, start, end)
        rows = _read_raw(partitions, symbols, _PRICE_SCHEMA)
        if partitions != _daily_partitions(table, start, end):
            raise ValueError("回测期间原始日 K 已更新，请重新运行")
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise ValueError("无法读取完整的原始日 K，请检查行情同步状态") from exc
    return rows.rename({name: f"raw_{name}" for name in _PRICES})


def read_local_daily_snapshot(
    table: Path, symbols: list[str], start: date, end: date, *,
    expected_revision: str | None = None, require_verified: bool = False,
) -> LocalDailySnapshotInputs:
    if not symbols:
        raise ValueError("请选择至少一只股票")
    try:
        partitions = _daily_partitions(table, start, end)
        factor_file = _factor_archive(table.parent)
        revision = _source_revision(table.parent, partitions, factor_file)
        if expected_revision is not None and revision != expected_revision:
            raise LocalDailyRevisionError("日 K 或除权因子在检查后已更新，请重新生成快照")

        covered = complete_adjustment_windows(factor_file.path, symbols, start, end)
        if require_verified and len(covered) != len(set(symbols)):
            raise LocalDailyAwaitingCoverage(
                f"等待复权区间核验。{start} 至 {end} 已核 {len(covered)}/{len(set(symbols))} 只股票。"
            )
        observed_at = datetime.now(UTC)
        rows = _read_raw(partitions, symbols, _BAR_SCHEMA, nullable_columns=True)
        if require_verified and (rows["symbol"].n_unique() != len(set(symbols)) or end not in rows["date"]):
            raise ValueError("等待所选股票的本地日 K 完成归档")
        event_query = (
            pl.scan_parquet(factor_file.path, glob=False)
            .filter(pl.col("symbol").is_in(symbols))
            .select("symbol", pl.col("trade_date").cast(pl.Date), pl.col("ex_factor").cast(pl.Float64))
            .filter(pl.col("trade_date").is_null() | (pl.col("trade_date") <= end))
        )
        archived_events = guarded_collect(event_query)
        if revision != local_daily_snapshot_revision(table, start, end):
            raise LocalDailyRevisionError("生成快照时原始日 K 或除权因子已更新，请重新生成")
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise ValueError("无法读取本地原始日 K 与复权因子，请检查数据同步状态") from exc

    if (
        rows.select(pl.struct("symbol", "date").is_duplicated().any()).item()
        or rows.filter(
            pl.any_horizontal(
                ~pl.col(name).is_finite().fill_null(False) for name in (*_PRICES, "volume")
            )
            | pl.col("date").is_null()
            | ~pl.col("date").is_in(tuple(partitions))
            | (pl.col("volume") < 0)
            | (pl.col("amount").is_not_null() & (~pl.col("amount").is_finite() | (pl.col("amount") < 0)))
            | (pl.col("low") > pl.min_horizontal("open", "close"))
            | (pl.col("high") < pl.max_horizontal("open", "close"))
        ).height
    ):
        raise ValueError("本地原始日 K 有重复记录、缺失字段或无效量价，请先修复行情")
    day_ms = 86_400_000
    cn_offset_ms = int(CN_TZ.utcoffset(observed_at).total_seconds() * 1_000)
    midnight = pl.col("date").cast(pl.Datetime("ms")).dt.epoch("ms") - cn_offset_ms
    finalization_ms = 15 * 3_600_000 + 30 * 60_000
    not_final = rows.filter(
        pl.col("quote_ts").is_not_null()
        & (
            (pl.col("quote_ts") < midnight + finalization_ms)
            | (pl.col("quote_ts") >= midnight + day_ms)
            | (pl.col("quote_ts") > int(observed_at.timestamp() * 1_000))
        )
    )
    if not_final.height:
        first = not_final.row(0, named=True)
        raise ValueError(f"{first['symbol']} {first['date']} 的原始日 K 未定版，请先同步盘后行情")

    events = (
        archived_events.filter(pl.col("trade_date").is_null() | (pl.col("trade_date") >= start))
        .unique()
        .sort("symbol", "trade_date")
    )
    if (
        events.select(pl.struct("symbol", "trade_date").is_duplicated().any()).item()
        or events.filter(
            pl.col("trade_date").is_null()
            | ~pl.col("ex_factor").is_finite().fill_null(False)
            | (pl.col("ex_factor") <= 0)
        ).height
    ):
        raise ValueError("本地复权因子有重复记录或无效比率，请先修复除权数据")
    return LocalDailySnapshotInputs(
        rows, events, frozenset(covered), tuple(partitions), revision, observed_at, tuple(sorted(set(covered.values()))),
    )
