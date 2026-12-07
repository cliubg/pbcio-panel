"""Read immutable daily prices for the ordinary TSP strategy service."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import polars as pl

from app.backtest.native_daily_snapshot import (
    DailySnapshotScope,
    open_daily_snapshot,
    read_daily_panel,
)
from app.services.engine_jobs.storage import JobError, JobStore
from app.snapshot_refs import SNAPSHOT_PRICE_BASES, DailySnapshotRef


@dataclass(frozen=True)
class SnapshotDailySource:
    ref: DailySnapshotRef
    scope: DailySnapshotScope
    path: Path
    as_of: datetime

    @classmethod
    def open(cls, data_dir: Path, ref: DailySnapshotRef):
        try:
            store = JobStore(data_dir)
            snapshot = open_daily_snapshot(store, ref.job_id, ref.node_id, ref.snapshot_id)
            if snapshot.scope is None:
                raise ValueError("快照需要同一范围的原始日K与完整复权因子")
            return cls(ref, snapshot.scope, snapshot.directory, snapshot.cutoff)
        except JobError as exc:
            raise ValueError(f"无法打开回测快照。{exc}") from exc
        except (OSError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError("回测快照缺失或校验失败，请检查研究任务") from exc

    def validate_config(self, config) -> None:
        if config.asset_type != "stock" or config.price_basis not in SNAPSHOT_PRICE_BASES:
            raise ValueError("此快照支持 A 股日线前复权和后复权回测")
        if config.minute_fill or config.exit_fill == "signal_next_minute":
            raise ValueError("日线快照缺少分钟K，请选择日线成交方式")
        if not self.scope.start <= config.start <= config.end <= self.scope.end:
            raise ValueError("回测日期必须在快照范围内")
        if config.symbols and set(config.symbols) - set(self.scope.symbols.values()):
            raise ValueError("回测标的必须在快照范围内")

    def read_panel(self, repo, symbols, start, end, fields, *, price_basis="qfq") -> pl.DataFrame:
        bindings = self.scope.symbols
        if symbols:
            wanted_symbols = set(symbols)
            bindings = {key: symbol for key, symbol in bindings.items() if symbol in wanted_symbols}
        try:
            panel = read_daily_panel(
                self.scope, self.path, bindings, max(start, self.scope.start), min(end, self.scope.end), self.as_of,
                price_basis=price_basis,
            )
        except (OSError, ArithmeticError, KeyError, TypeError, ValueError, pl.exceptions.PolarsError) as exc:
            raise ValueError("固定日K或复权因子校验失败，请检查研究任务") from exc
        missing = set(bindings.values()) - set(panel["symbol"].unique())
        if missing:
            raise ValueError(f"所选区间缺少部分标的的日K（{', '.join(sorted(missing))}）")

        # These enriched columns are calculated from pinned bars and the usual
        # workspace instrument table. No current daily/factor partitions are read.
        derived = set(fields) & {"turnover_rate", "consecutive_limit_ups", "consecutive_limit_downs"}
        if derived:
            from app.indicators.pipeline import compute_limit_signals

            instruments = repo.get_instruments_asset("stock")
            if instruments.is_empty():
                raise ValueError("策略需要股本或涨跌停信息，请先补齐本地标的资料")
            shares = repo.get_historical_shares() if "turnover_rate" in derived else None
            panel = compute_limit_signals(panel, instruments, needed=derived, historical_shares=shares)
        return panel
