"""Native backtest and saved filter replay with optional engine imports blocked."""

import hashlib
import os
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
from tivelo_contracts.base import canonical_bytes

from app.backtest.entry_inputs import _InputFile, _InputManifest


def test_native_portfolio_and_filter_replay_with_optional_engines_blocked(tmp_path: Path) -> None:
    day = date(2025, 2, 3)
    archive = tmp_path / "backtest_filter_data"
    archive.mkdir()
    calendar_path = tmp_path / "calendar.parquet"
    pl.DataFrame({
        "date": [day],
        "decision_at": [datetime(2025, 2, 3, 7, tzinfo=UTC)],
        "previous_date": [date(2025, 1, 27)],
    }).write_parquet(calendar_path)
    digest = hashlib.sha256(calendar_path.read_bytes()).hexdigest()
    calendar_path.rename(archive / f"{digest}.parquet")
    payload = canonical_bytes(_InputManifest(
        start=day, end=day, symbols=None,
        files={"calendar": _InputFile(digest=digest, label="市场交易日历")},
    ))
    version = hashlib.sha256(payload).hexdigest()
    (archive / f"{version}.json").write_bytes(payload)

    backend = Path(__file__).resolve().parents[2]
    fixture = Path(__file__).with_name("test_composite_backtest_e2e.py")
    child = subprocess.run(
        [sys.executable, "-c", """
import importlib.abc
import runpy
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import polars as pl
from fastapi import FastAPI
from fastapi.testclient import TestClient

class NoOptionalEngine(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith("tivelo_"):
            raise ImportError("Optional engine import: " + fullname)

assert not any(name.startswith("tivelo_") for name in sys.modules)
sys.meta_path.insert(0, NoOptionalEngine())

from app.api.backtest import router
from app.backtest.entry_inputs import EntryInputData
from app.backtest.evidence import load_evidence
from app.backtest.strategy import StrategyBacktestConfig
from app.strategy.scoring import materialize_scoring_columns

root, version, fixture = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
locked = EntryInputData(root, version)
day = date(2025, 2, 3)
locked.set_scope(day, day, None)
assert locked.calendar()["previous_date"].to_list() == [date(2025, 1, 27)]
assert locked.freeze() == version

fresh = EntryInputData(root)
reopen = date(2026, 2, 24)
fresh.set_scope(reopen, reopen, None)
calendar = fresh.calendar()
assert date(2026, 2, 23) not in calendar["date"].to_list()
assert calendar.filter(pl.col("date") == reopen)["previous_date"].to_list() == [date(2026, 2, 13)]
assert calendar["decision_at"].to_list()[-1].isoformat() == "2026-02-24T07:00:00+00:00"
fresh_id = fresh.freeze()
assert fresh_id and fresh_id != version
replay = EntryInputData(root, fresh_id)
replay.set_scope(reopen, reopen, None)
assert replay.calendar().equals(calendar)

year_boundary = EntryInputData(root)
year_boundary.set_scope(date(2024, 1, 2), date(2024, 1, 2), None)
archived_day = root / "kline_daily" / "date=2023-12-29"
archived_day.mkdir(parents=True)
pl.DataFrame({"close": [10.0]}).write_parquet(archived_day / "quotes.parquet")
assert year_boundary.calendar()["date"].to_list() == [date(2023, 12, 29), date(2024, 1, 2)]
assert year_boundary.calendar()["previous_date"].to_list() == [None, date(2023, 12, 29)]

quotes = pl.DataFrame({
    "close": [5.0, 5.0], "raw_close": [10.0, None], "volume": [1.0, 1.0],
    "amount": [1000.0, 1000.0], "turnover_rate": [1.0, 1.0],
})
factors = materialize_scoring_columns(quotes, {"vwap_bias", "log_float_mv"})
assert factors["vwap_bias"].to_list() == [0.0, None]
assert abs(factors["log_float_mv"][0] - 2.302585092994046) < 1e-12
assert factors["log_float_mv"][1] is None

suite = runpy.run_path(fixture)
fixture_path = root / "strategy-fixture"
fixture_path.mkdir()
configured = suite["composite_setup"].__wrapped__(fixture_path)
service, _ = configured
service.engine.repo.store = SimpleNamespace(data_dir=root)
config = StrategyBacktestConfig(
    strategy_id="custom_e2e_blend", symbols=None,
    start=date(2025, 2, 1), end=date(2025, 5, 1),
    mode="position", max_positions=5, holding_days=10,
    overrides={"basic_filter": {"enabled": False}},
)
result = service.run_with_evidence(config)
assert result.error is None, result.error
assert result.trades and result.equity_curve
assert {child["id"] for child in result.strategy_info["composite_children"]} == {
    "ma_golden_cross", "macd_golden",
}
saved = load_evidence(root, result.run_id)
assert saved["persistence"] == {"status": "saved"}
assert saved["run_id"] == result.run_id
application = FastAPI()
application.include_router(router)
with TestClient(application) as client:
    assert client.get("/api/backtest/status").json() == {"available": True}
    fetched = client.get(f"/api/backtest/strategy/runs/{result.run_id}/evidence")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json() == saved
    assert client.get("/api/backtest/strategy/runs/invalid/evidence").status_code == 400
assert not any(name.startswith("tivelo_") for name in sys.modules)
""", str(tmp_path), version, str(fixture)],
        cwd=backend,
        env={**os.environ, "DATA_DIR": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    assert child.returncode == 0, child.stdout + child.stderr
