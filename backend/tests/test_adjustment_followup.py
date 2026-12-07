from datetime import date, datetime, timedelta
from types import SimpleNamespace

import polars as pl

from app.data_providers import custom
from app.data_providers.adjustment import AdjustmentBatch, AdjustmentWindow
from app.jobs import daily_pipeline
from app.market_time import CN_TZ
from app.services.adjustment_followup import due_adjustment_followup
from app.tickflow.adjustment_coverage import complete_adjustment_windows


def test_existing_scheduler_follows_late_adjustments_and_remembers_attempts_on_restart(monkeypatch, tmp_path):
    published, day = date(2025, 6, 30), date(2025, 7, 1)
    stock, calls, history = frozenset({"600000.SH"}), [], []
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path), earliest_daily_date=lambda: published, refresh_cache=lambda: None,
    )
    caps = SimpleNamespace(has=lambda *_args: False)
    for session in (published, day):
        partition = tmp_path / "kline_daily" / f"date={session}"
        partition.mkdir(parents=True)
        pl.DataFrame({"symbol": ["600000.SH"]}).write_parquet(partition / "part.parquet")

    class Scheduler:
        def __init__(self, **_kwargs):
            self.jobs = {}

        def add_job(self, callback, *, id, **_kwargs):
            self.jobs[id] = lambda: callback(*_kwargs.get("args", ()))

        def start(self):
            pass

    def tracked(fn, label):
        assert label == "adjustment_followup"
        history.append(fn())
        return True

    def load(symbols, *, start_time, end_time, **_kw):
        calls.append((symbols, start_time.date(), end_time.date()))
        data = pl.DataFrame(schema={"symbol": pl.String, "trade_date": pl.Date, "ex_factor": pl.Float64})
        return AdjustmentBatch(data, AdjustmentWindow(published, released, released, stock, stock))

    provider = SimpleNamespace(get_adj_factor_batch=load)
    released = published
    instant = datetime(2025, 7, 1, 16, 0, tzinfo=CN_TZ)
    monkeypatch.setattr(daily_pipeline, "cn_now", lambda: instant)
    monkeypatch.setattr(daily_pipeline, "AsyncIOScheduler", Scheduler)
    monkeypatch.setattr(daily_pipeline, "_run_tracked", tracked)
    monkeypatch.setattr(daily_pipeline, "_refresh_single_view", lambda *_args: None)
    monkeypatch.setattr(daily_pipeline, "_invalidate", lambda *_args: None)
    monkeypatch.setattr(daily_pipeline._prefs, "get_pipeline_schedule", lambda: {"hour": 15, "minute": 35})
    monkeypatch.setattr(daily_pipeline._prefs, "get_pipeline_pull_a_share", lambda: True)
    monkeypatch.setattr(daily_pipeline._prefs, "get_adj_factor_provider", lambda: "fuyao")
    monkeypatch.setattr(custom, "get_provider", lambda _name: provider)
    monkeypatch.setattr(custom, "provider_has_dataset", lambda *_args: True)

    scheduler = daily_pipeline.start_scheduler(repo, caps)
    assert "adjustment_followup" in scheduler.jobs
    scheduler.jobs["adjustment_followup"]()
    assert len(calls) == 1 and calls[0] == (["600000.SH"], published, day)
    assert history[0]["adj_followup"]["status"] == "waiting"

    instant = datetime(2025, 7, 1, 16, 20, tzinfo=CN_TZ)
    scheduler = daily_pipeline.start_scheduler(repo, caps)
    scheduler.jobs["adjustment_followup"]()
    assert len(calls) == len(history) == 1

    released = day
    instant = datetime(2025, 7, 1, 16, 45, tzinfo=CN_TZ)
    scheduler.jobs["adjustment_followup"]()
    assert len(calls) == 2
    assert history[-1]["adj_followup"]["status"] == "complete"
    assert complete_adjustment_windows(tmp_path / "adj_factor" / "all.parquet", list(stock), published, day) == {
        "600000.SH": "fuyao",
    }
    instant = datetime(2025, 7, 2, 8, 15, tzinfo=CN_TZ)
    scheduler.jobs["adjustment_followup"]()
    assert len(calls) == len(history) == 2


def test_automatic_retry_ceiling_survives_restart_and_resets_for_a_new_archived_day(monkeypatch, tmp_path):
    day = date(2025, 7, 1)
    monkeypatch.setattr(daily_pipeline._prefs, "get_pipeline_schedule", lambda: {"hour": 15, "minute": 35})
    monkeypatch.setattr(daily_pipeline._prefs, "get_pipeline_pull_a_share", lambda: True)
    monkeypatch.setattr(daily_pipeline._prefs, "get_adj_factor_provider", lambda: "fuyao")
    monkeypatch.setattr(custom, "provider_has_dataset", lambda *_args: True)
    monkeypatch.setattr(custom, "get_provider", lambda _name: SimpleNamespace(get_adj_factor_batch=lambda: None))

    def raw_day(session):
        partition = tmp_path / "kline_daily" / f"date={session}"
        partition.mkdir(parents=True)
        pl.DataFrame({"symbol": ["600000.SH"]}).write_parquet(partition / "part.parquet")

    raw_day(day)
    at = datetime(2025, 7, 1, 16, 0, tzinfo=CN_TZ)
    for number in range(1, 11):
        due = due_adjustment_followup(tmp_path, at)
        assert due and due.attempt == number and due.end == day
        due.reserve()
        if number < 10:
            assert due.next_retry and due.next_retry >= at + timedelta(minutes=30)
            assert due_adjustment_followup(tmp_path, at) is None
            at = due.next_retry
        else:
            assert due.next_retry is None
            status = due.result(tmp_path / "adj_factor" / "all.parquet")
            assert status["status"] == "retry_limit" and status["remaining_symbols"] == 1
    assert due_adjustment_followup(tmp_path, at + timedelta(hours=1)) is None

    next_day = date(2025, 7, 2)
    raw_day(next_day)
    assert due_adjustment_followup(tmp_path, datetime(2025, 7, 2, 14, 0, tzinfo=CN_TZ)) is None
    latest = due_adjustment_followup(tmp_path, datetime(2025, 7, 2, 16, 0, tzinfo=CN_TZ))
    assert latest and latest.end == next_day and latest.attempt == 1
