import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import polars as pl
import pytest

from app.market_time import CN_TZ
from app.tickflow.repository import DataStore, KlineRepository


@pytest.fixture
def local_prices(tmp_path):
    repository = KlineRepository(DataStore(tmp_path))
    frame = pl.DataFrame({
        "symbol": ["600000.SH", "600000.SH", "000001.SZ"],
        "date": [date(2025, 7, 1), date(2025, 7, 2), date(2025, 7, 2)],
        "open": [10.0, 5.0, 21.0],
        "high": [11.0, 6.0, 22.0],
        "low": [9.0, 4.0, 20.0],
        "close": [10.5, 5.5, 21.5],
        "volume": [1_000.0, 2_000.0, 3_000.0],
        "amount": [500_000.0, None, 900_000.0],
    })
    try:
        repository.append_daily(frame)
        repository.append_enriched(frame.with_columns(pl.col("close") / 2))
        factors = tmp_path / "adj_factor" / "all.parquet"
        pl.DataFrame({
            "symbol": ["600000.SH", "600000.SH", "000001.SZ"],
            "trade_date": [date(2025, 6, 27), date(2025, 7, 2), date(2025, 7, 2)],
            "ex_factor": [1.5, 2.0, 1.25],
        }).write_parquet(factors)
        yield repository, factors
    finally:
        repository.db.close()


def test_prepare_new_daily_snapshot_inputs_without_engine_packages(local_prices):
    repository, _ = local_prices
    script = """
import importlib.abc
import sys
from datetime import date
from pathlib import Path

class WithholdOptionalEngine(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, *args):
        if fullname.startswith("tivelo_"):
            raise ModuleNotFoundError("Optional engine absent", name=fullname)

sys.meta_path.insert(0, WithholdOptionalEngine())
from app.tickflow.repository import DataStore, KlineRepository

repo = KlineRepository(DataStore(Path(sys.argv[1])))
try:
    start, end = date(2025, 7, 1), date(2025, 7, 2)
    prices = repo.get_backtest_raw_daily(["600000.SH"], start, end)
    assert prices["raw_close"].to_list() == [10.5, 5.5]
    source = repo.read_local_daily_snapshot(["600000.SH"], start, end)
    assert source.bars["symbol"].to_list() == ["600000.SH"] * 2
    assert source.bars["close"].to_list() == [10.5, 5.5]
    assert source.bars["volume"].to_list() == [1000.0, 2000.0]
    assert source.bars["amount"].to_list() == [500000.0, None]
    assert source.factor_events["ex_factor"].to_list() == [2.0]
    assert source.factor_covered_symbols == frozenset({"600000.SH"})
    assert source.observed_day_partitions == (start, end)
    assert all(not name.startswith("tivelo_") for name in sys.modules)
finally:
    repo.db.close()
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(repository.store.data_dir)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True, text=True, check=False, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_local_daily_snapshot_uses_factors_from_one_input_revision(local_prices):
    repository, factors = local_prices
    start, end = date(2025, 7, 1), date(2025, 7, 2)
    revision = repository.local_daily_snapshot_revision(start, end)
    reading = repository.read_local_daily_snapshot(["600000.SH"], start, end, expected_revision=revision)
    assert reading.revision == revision
    revised = pl.read_parquet(factors).with_columns(pl.col("ex_factor") * 2)
    replacement = factors.with_name("revised.parquet")
    revised.write_parquet(replacement)
    replacement.replace(factors)
    with pytest.raises(ValueError, match="检查后已更新"):
        repository.read_local_daily_snapshot(["600000.SH"], start, end, expected_revision=revision)
    assert repository.read_local_daily_snapshot(["600000.SH"], start, end).factor_events["ex_factor"].item() == 4.0


def test_local_daily_snapshot_distinguishes_missing_factor_archive_from_no_events(local_prices):
    repository, factors = local_prices
    start = date(2025, 7, 1)
    result = repository.read_local_daily_snapshot(["600000.SH"], start, start)
    assert result.factor_events.is_empty()
    assert result.factor_covered_symbols == frozenset({"600000.SH"})
    all_factors = pl.read_parquet(factors)
    all_factors.filter(pl.col("trade_date") > start).write_parquet(factors)
    unknown = repository.read_local_daily_snapshot(["600000.SH"], start, start)
    assert unknown.factor_covered_symbols == frozenset()
    factors.unlink()
    with pytest.raises(ValueError, match="复权因子归档"):
        repository.read_local_daily_snapshot(["600000.SH"], start, start)


def test_local_daily_snapshot_rejects_rows_from_unfinished_session(local_prices):
    repository, _ = local_prices
    day = date(2025, 7, 2)
    file = repository.store.data_dir / "kline_daily" / f"date={day}" / "part.parquet"
    bars = pl.read_parquet(file)
    during_session = datetime(2025, 7, 2, 14, 59, tzinfo=CN_TZ)
    bars.with_columns(quote_ts=pl.lit(int(during_session.timestamp() * 1_000))).write_parquet(file)
    with pytest.raises(ValueError, match="未定版"):
        repository.read_local_daily_snapshot(["600000.SH"], day, day)
    completed = datetime(2025, 7, 2, 15, 30, tzinfo=CN_TZ)
    bars.with_columns(quote_ts=pl.lit(int(completed.timestamp() * 1_000))).write_parquet(file)
    captured = repository.read_local_daily_snapshot(["600000.SH"], day, day)
    assert captured.bars["close"].to_list() == [5.5]


def test_workbench_writes_and_replays_fresh_snapshot_after_source_updates(local_prices, tmp_path):
    from app.backtest.local_daily_bundle import read_local_daily_bundle, write_local_daily_bundle
    from app.backtest.native_daily_snapshot import read_daily_panel
    from app.services.engine_jobs.local_snapshot_models import LocalDailyPlan, LocalDailyRequest
    from app.services.engine_jobs.storage import JobError

    repository, factors = local_prices
    start, end = date(2025, 7, 1), date(2025, 7, 2)
    request = LocalDailyRequest(idempotency_key="stable", symbols=("600000.SH",), start=start, end=end)
    inputs = repository.read_local_daily_snapshot(list(request.symbols), start, end)
    plan = LocalDailyPlan(request=request, source_revision=inputs.revision)
    directory = tmp_path / "fresh-capture"
    write_local_daily_bundle(directory, plan, inputs)

    updated = inputs.bars.drop("quote_ts").with_columns(pl.col("open", "high", "low", "close") * 10)
    repository.append_daily(updated)
    pl.read_parquet(factors).with_columns(pl.col("ex_factor") * 2).write_parquet(factors)

    bundle = read_local_daily_bundle(directory, plan, verify_files=True)
    assert bundle.scope is not None
    replay = read_daily_panel(bundle.scope, directory, bundle.scope.symbols, start, end, bundle.cutoff)
    assert replay["close"].to_list() == [5.25, 5.5]
    assert replay["raw_close"].to_list() == [10.5, 5.5]
    assert replay["volume"].to_list() == [1_000.0, 2_000.0]
    assert replay["amount"].to_list() == [500_000.0, None]
    assert bundle.datasets[0]["contents"]["knowledge_basis"] == "latest_reconstruction"

    member = directory / bundle.scope.bars[0]["path"]
    with member.open("r+b") as stream:
        stream.write(b"X")
    with pytest.raises(JobError, match="校验失败"):
        read_local_daily_bundle(directory, plan, verify_files=True)


def test_workbench_snapshot_displays_coverage_without_filling_missing_factors(local_prices, tmp_path):
    from app.backtest.local_daily_bundle import read_local_daily_bundle, write_local_daily_bundle
    from app.services.engine_jobs.local_snapshot_models import LocalDailyPlan, LocalDailyRequest

    repository, _ = local_prices
    day = date(2025, 7, 1)
    request = LocalDailyRequest(
        idempotency_key="partial", symbols=("000001.SZ", "600000.SH"), start=day, end=day,
    )
    inputs = repository.read_local_daily_snapshot(list(request.symbols), day, day)
    plan = LocalDailyPlan(request=request, source_revision=inputs.revision)
    directory = tmp_path / "partial-capture"
    write_local_daily_bundle(directory, plan, inputs)
    bundle = read_local_daily_bundle(directory, plan, verify_files=True)

    assert bundle.scope is None
    bars, factors = [dataset["contents"]["coverage"] for dataset in bundle.datasets]
    assert bars["status"] == factors["status"] == "partial"
    assert bars["requested_units"] == factors["requested_units"] == 2
    assert bars["completed_units"] == factors["completed_units"] == 1
    assert factors["issues"][0]["instrument_id"] == "cn-stock-000001.sz"
