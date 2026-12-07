import json
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

from app.data_providers.adjustment import AdjustmentWindow
from app.market_time import CN_TZ
from app.services import kline_sync
from app.services.kline_sync import _merge_adj_factor_store
from app.tickflow.adjustment_coverage import (
    adjustment_coverage_summary,
    complete_adjustment_windows,
)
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
        events = pl.DataFrame({
            "symbol": ["600000.SH", "600000.SH", "000001.SZ"],
            "trade_date": [date(2025, 6, 27), date(2025, 7, 2), date(2025, 7, 2)],
            "ex_factor": [1.5, 2.0, 1.25],
        })
        selected = frozenset({"600000.SH"})
        _merge_adj_factor_store(
            factors, events, provider="fixture",
            window=AdjustmentWindow(date(2025, 7, 1), date(2025, 7, 2), date(2025, 7, 2), selected, selected),
        )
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


def test_sparse_legacy_event_rows_do_not_prove_coverage_of_a_requested_window(local_prices):
    repository, factors = local_prices
    pl.read_parquet(factors).write_parquet(factors)
    start, end = date(2025, 7, 1), date(2025, 7, 2)
    result = repository.read_local_daily_snapshot(["600000.SH"], start, end)
    assert result.factor_events["ex_factor"].to_list() == [2.0]
    assert result.factor_covered_symbols == frozenset()


def test_fuyao_sync_certifies_empty_event_windows_and_refreshes_the_release(monkeypatch, local_prices, tmp_path):
    from app.data_providers import custom
    from app.plugins.fuyao import provider as fuyao

    repository, archive = local_prices
    start, end = date(2025, 7, 1), date(2025, 7, 2)
    # This stock is in the exchange's daily export with no events. The other
    # stock has an event that the provider cannot derive into a valid ratio.
    without_events, rejected, unknown = "600000.SH", "000001.SZ", "600001.SH"
    requested = [without_events, rejected, unknown]
    releases = []

    class MarketExport:
        released = start

        def dump_download_url(self, kind):
            releases.append((kind, self.released))
            return {"presigned_url": f"https://example.test/releases/{self.released:%Y%m%d}/data"}

        def download_dump(self, kind, dest, *, presigned_url):
            assert f"/{self.released:%Y%m%d}/" in presigned_url
            if kind == "adjustment-factors":
                pl.DataFrame({
                    "thscode": [rejected],
                    "ex_date_ms": [fuyao._ms_of_date(start)],
                    "dividend_per_share": [0.0], "per_share_bonus": [0.0],
                    "allotment_ratio": [1.0], "allotment_price": [0.0],
                }).write_parquet(dest)
            else:
                pl.DataFrame({
                    "thscode": [without_events, rejected],
                    "adjusted": ["none", "none"],
                    "date_ms": [fuyao._ms_of_date(self.released)] * 2,
                }).write_parquet(dest)
            return dest

    clone = tmp_path / "exports"
    clone.mkdir()
    provider = fuyao.FuyaoProvider()
    export = MarketExport()
    monkeypatch.setattr(provider, "_get_client", lambda: export)
    monkeypatch.setattr(fuyao, "_cache_dir", lambda: clone)
    monkeypatch.setattr(fuyao, "cn_today", lambda: date(2025, 7, 3))
    monkeypatch.setattr(kline_sync.preferences, "get_adj_factor_provider", lambda: "fuyao")
    monkeypatch.setattr(custom, "provider_has_dataset", lambda *args: True)
    monkeypatch.setattr(custom, "get_provider", lambda name: provider)
    capset = SimpleNamespace(has=lambda key: False)

    pl.read_parquet(archive).write_parquet(archive)
    args = dict(start_time=datetime(2025, 7, 1), end_time=datetime(2025, 7, 2))
    kline_sync.sync_adj_factor(requested, repository, capset, **args)
    assert complete_adjustment_windows(archive, requested, start, start) == {without_events: "fuyao"}
    assert not complete_adjustment_windows(archive, requested, start, end)
    export.released = end
    _, changed = kline_sync.sync_adj_factor(requested, repository, capset, **args)
    assert changed == [without_events]
    assert complete_adjustment_windows(archive, requested, start, end) == {without_events: "fuyao"}
    assert releases.count(("adjustment-factors", start)) == releases.count(("adjustment-factors", end)) == 1
    captured = repository.read_local_daily_snapshot([without_events], start, end)
    assert captured.factor_events.is_empty()
    assert captured.factor_covered_symbols == frozenset({without_events})
    assert captured.factor_providers == ("fuyao",)
    assert adjustment_coverage_summary(archive, requested, start, end) == {
        "start": "2025-07-01", "through": "2025-07-02", "confirmed_symbols": 1, "requested_symbols": 3,
    }
    revision = captured.revision
    assert kline_sync.sync_adj_factor(requested, repository, capset, **args) == (0, [])
    assert repository.local_daily_snapshot_revision(start, end) == revision


def test_unverified_factor_change_invalidates_only_its_segment(local_prices):
    repository, archive = local_prices
    start, end = date(2025, 7, 1), date(2025, 7, 2)
    symbols = ["600000.SH"]
    data = pl.DataFrame({"symbol": symbols, "trade_date": [end], "ex_factor": [3.0]})
    _merge_adj_factor_store(archive, data)
    assert not complete_adjustment_windows(archive, symbols, start, end)
    assert complete_adjustment_windows(archive, symbols, start, start) == {"600000.SH": "fixture"}
    assert repository.read_local_daily_snapshot(symbols, start, end).factor_events["ex_factor"].to_list() == [3.0]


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


def test_legacy_local_snapshot_retains_identity_and_reports_unverified_window(local_prices, tmp_path):
    from app.backtest.local_daily_bundle import read_local_daily_bundle, write_local_daily_bundle
    from app.backtest.native_daily_snapshot import _identity
    from app.services.engine_jobs.local_snapshot_models import LocalDailyPlan, LocalDailyRequest

    repository, _ = local_prices
    start, end = date(2025, 7, 1), date(2025, 7, 2)
    request = LocalDailyRequest(idempotency_key="legacy", symbols=("600000.SH",), start=start, end=end)
    inputs = repository.read_local_daily_snapshot(list(request.symbols), start, end)
    plan = LocalDailyPlan(request=request, source_revision=inputs.revision)
    directory = tmp_path / "legacy"
    write_local_daily_bundle(directory, plan, inputs)
    manifest = directory / "bundle.json"
    document = json.loads(manifest.read_text())
    document.pop("snapshot_id")
    factors = document["datasets"][-1]
    factors["contents"]["scope"].pop("coverage_basis")
    factors["contents"]["scope"].pop("providers")
    factors["version_id"] = _identity(factors["contents"])
    snapshot_id = _identity(document)
    archived = json.dumps({**document, "snapshot_id": snapshot_id}).encode()
    manifest.write_bytes(archived)
    bundle = read_local_daily_bundle(directory, plan, verify_files=True)
    assert bundle.snapshot_id == snapshot_id and bundle.scope is None
    assert bundle.datasets[1]["contents"]["coverage"]["completed_units"] == 0
    assert manifest.read_bytes() == archived
