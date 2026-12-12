"""LOWFREQ-01 低频数据三件套验收测试 (不依赖真实网络)。

对齐任务卡验收标准:
1. metrics 自动计划生效且频率维持 7 天不变 (main.py auto_schedule=True + 节拍断言)
2. 报表周计划注册并可执行一次 (run_reports_once 依次跑四张报表)
3. 龙虎榜次日 cron 注册 (mon-fri 08:35 Asia/Shanghai) 且手动触发一次落 JSON 缓存
4. kline_ext 五处删除后, 非 kline_ext 扩展表读端无回归
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import duckdb
import polars as pl
import pytest

from app.api import ext_data
from app.jobs import daily_pipeline
from app.services import dragon_tiger as dt
from app.services import financial_sync
from app.services import preferences as _prefs
from app.tickflow.capabilities import Cap, CapabilityLimits, CapabilitySet
from app.tickflow.repository import DataStore, KlineRepository

_BACKEND = Path(__file__).resolve().parents[1]


def _capset() -> CapabilitySet:
    return CapabilitySet({Cap.FINANCIAL: CapabilityLimits()})


# ------------------------------------------------------------------
# 1. metrics 自动计划: 开关 + 7 天节拍不变
# ------------------------------------------------------------------

def test_main_passes_auto_schedule_true():
    """main.py 启动路径必须传 auto_schedule=True, 手动同步默认值保持 False。"""
    main_src = (_BACKEND / "app" / "main.py").read_text(encoding="utf-8")
    assert re.search(
        r"financial_scheduler\.start\(\s*store\.data_dir\s*,\s*capset\s*,"
        r"\s*auto_schedule\s*=\s*True\s*\)",
        main_src,
    ), "main.py 未把 financial_scheduler 切到 auto_schedule=True"

    sync_src = (_BACKEND / "app" / "services" / "financial_sync.py").read_text(encoding="utf-8")
    assert re.search(r"def start\([^)]*auto_schedule: bool = False", sync_src), (
        "手动同步路径的 auto_schedule 默认值必须仍是 False (其余调用方行为不变)"
    )


def test_auto_schedule_flag_spawns_metrics_and_report_loops(monkeypatch, tmp_path):
    """auto_schedule=True 才起两条计划; 默认只做手动同步初始化。"""
    capset = _capset()

    async def scenario():
        on = financial_sync.FinancialScheduler()
        on.start(tmp_path, capset, auto_schedule=True)
        assert on._task is not None, "metrics 自动计划未注册"
        assert on._report_task is not None, "报表周计划未注册"
        tasks = [on._task, on._report_task]
        on.stop()
        await asyncio.gather(*tasks, return_exceptions=True)

        off = financial_sync.FinancialScheduler()
        off.start(tmp_path, capset)
        assert off._task is None and off._report_task is None

    asyncio.run(scenario())


class _SleepRecorder:
    """劫持 financial_sync.asyncio.sleep: 记录节拍, 条件满足后抛 CancelledError 收尾。

    只替换 financial_sync 模块内的引用, 不影响测试自身的 asyncio。
    """

    CancelledError = asyncio.CancelledError

    def __init__(self, stop) -> None:
        self.sleeps: list[float] = []
        self._stop = stop

    async def sleep(self, seconds) -> None:
        if self._stop():
            raise asyncio.CancelledError
        self.sleeps.append(seconds)


def test_metrics_schedule_keeps_seven_day_cadence(monkeypatch):
    """两次 metrics 同步之间 = 1 次首跑延时 + 7*24*60 次分钟 tick (频率不变)。"""
    marks: list[int] = []

    def fake_sync(*_args, **_kwargs) -> int:
        marks.append(len(recorder.sleeps))
        return 0

    recorder = _SleepRecorder(stop=lambda: len(marks) >= 2)
    monkeypatch.setattr(financial_sync, "sync_metrics", fake_sync)
    monkeypatch.setattr(financial_sync, "asyncio", recorder)

    async def drive():
        sched = financial_sync.FinancialScheduler()
        sched._running = True
        await sched._run_loop()

    asyncio.run(drive())

    assert financial_sync.METRICS_FIRST_DELAY_S == 60
    assert financial_sync.METRICS_INTERVAL_MINUTES == 7 * 24 * 60
    assert len(marks) == 2, "metrics 应完成两轮同步"
    assert recorder.sleeps[0] == financial_sync.METRICS_FIRST_DELAY_S
    # 第 2 轮同步前: 首跑延时 1 次 + 分钟 tick METRICS_INTERVAL_MINUTES 次
    assert marks[1] - marks[0] == financial_sync.METRICS_INTERVAL_MINUTES + 1
    assert set(recorder.sleeps) == {60}


# ------------------------------------------------------------------
# 2. 报表周计划
# ------------------------------------------------------------------

def test_report_loop_runs_weekly_offset_from_metrics(monkeypatch):
    """报表周计划: 首跑错后 24h (与 metrics 60s 首跑错峰), 之后每 7 天一轮。"""
    marks: list[int] = []

    sched = financial_sync.FinancialScheduler()

    def fake_reports() -> dict[str, int]:
        marks.append(len(recorder.sleeps))
        return {}

    recorder = _SleepRecorder(stop=lambda: len(marks) >= 2)
    monkeypatch.setattr(financial_sync, "asyncio", recorder)
    sched.run_reports_once = fake_reports  # type: ignore[method-assign]
    sched._running = True

    asyncio.run(sched._run_report_loop())

    assert financial_sync.REPORT_FIRST_DELAY_S == 24 * 60 * 60
    assert financial_sync.REPORT_INTERVAL_MINUTES == 7 * 24 * 60
    # 首跑与 metrics 首跑不在同一请求窗口
    assert financial_sync.REPORT_FIRST_DELAY_S != financial_sync.METRICS_FIRST_DELAY_S
    assert len(marks) == 2, "报表周计划应完成两轮"
    assert marks[1] - marks[0] == financial_sync.REPORT_INTERVAL_MINUTES + 1
    # 第 1 次 sleep 是 24h 首跑延时, 之后是 7 天的分钟 tick, 末尾是下一轮首跑延时
    assert recorder.sleeps[0] == financial_sync.REPORT_FIRST_DELAY_S
    assert recorder.sleeps[-1] == financial_sync.REPORT_FIRST_DELAY_S
    assert recorder.sleeps[1:-1] == [60] * financial_sync.REPORT_INTERVAL_MINUTES


def test_report_weekly_plan_executes_four_tables_once(monkeypatch, tmp_path):
    """单轮报表周计划依次同步四张报表并记录 last_sync; metrics 不在其中。"""
    calls: list[str] = []

    for table in financial_sync.REPORT_TABLES:
        def _stub(*_args, _table=table, **_kwargs) -> int:
            calls.append(_table)
            return 42

        monkeypatch.setattr(financial_sync, f"sync_{table}", _stub)

    recorded: list[str] = []
    monkeypatch.setattr(
        _prefs, "set_financial_sync_time", lambda table, ts: recorded.append(table)
    )

    sched = financial_sync.FinancialScheduler()
    sched._data_dir = tmp_path
    sched._capset = _capset()
    result = sched.run_reports_once()

    assert calls == list(financial_sync.REPORT_TABLES)
    assert result == {table: 42 for table in financial_sync.REPORT_TABLES}
    assert recorded == list(financial_sync.REPORT_TABLES)
    assert "metrics" not in calls, "metrics 由独立的自动计划负责, 不进报表周计划"


# ------------------------------------------------------------------
# 3. 龙虎榜次日 cron
# ------------------------------------------------------------------

class _RecordingScheduler:
    """替代 AsyncIOScheduler: 只记录 add_job 的 (callback, trigger, args)。"""

    def __init__(self, **_kwargs) -> None:
        self.jobs: dict[str, tuple] = {}

    def add_job(self, callback, *, id, trigger=None, args=(), **_kwargs) -> None:
        self.jobs[id] = (callback, trigger, tuple(args))

    def start(self) -> None:
        pass

    def run(self, job_id: str):
        callback, _trigger, args = self.jobs[job_id]
        return callback(*args)


class _FakeDragonTigerProvider:
    """按 (board, date) 记录调用; 返回最小可用三榜 payload。"""

    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def dragon_tiger(self, board_type: str, date: str | None) -> dict:
        self.calls.append((board_type, date))
        iso = date or "2026-08-28"
        return {
            "trade_date": iso,
            "count": 1,
            "stock_count": 1,
            "stock_items": [
                {"thscode": "600519.SH", "ticker": "600519", "name": "贵州茅台",
                 "change": 0.05, "net_value": 1.5e8, "net_rate": 0.01,
                 "buy_value": 2e8, "sell_value": 0.5e8, "hot_rank": 3,
                 "range_days": 1, "org_net_value": 0.8e8},
            ],
            "hot_money_items": [],
        }


def test_dragon_tiger_next_day_job_registered_and_prefetches_cache(monkeypatch, tmp_path):
    """工作日 08:35 注册次日预取 job; 手动触发一次把 T 日榜单落 JSON 缓存。"""
    monkeypatch.setattr(daily_pipeline, "AsyncIOScheduler", _RecordingScheduler)
    monkeypatch.setattr(_prefs, "get_pipeline_schedule", lambda: {"hour": 15, "minute": 35})
    monkeypatch.setattr(_prefs, "get_instruments_schedule", lambda: {"hour": 9, "minute": 10})
    monkeypatch.setattr(_prefs, "get_depth_finalize_time", lambda: {"hour": 15, "minute": 2})
    monkeypatch.setattr(_prefs, "get_review_schedule", lambda: {"enabled": False, "hour": 20, "minute": 0})

    repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    caps = SimpleNamespace(has=lambda *_args: False)

    # 本地交易日 08-27/08-28, 当日 08-29 → 08-28 榜单是历史日, 应落缓存
    for day in ("2026-08-27", "2026-08-28"):
        (tmp_path / "kline_daily" / f"date={day}").mkdir(parents=True, exist_ok=True)

    scheduler = daily_pipeline.start_scheduler(repo, caps)

    # 注册成功 + 与既有 job 不冲突
    expected = {
        "pre_market_instruments", "daily_pipeline", "adjustment_followup",
        "depth_finalize", "reprobe_capabilities", "dragon_tiger_prefetch",
    }
    assert expected <= set(scheduler.jobs)

    callback, trigger, _args = scheduler.jobs["dragon_tiger_prefetch"]
    spec = str(trigger)
    assert "mon-fri" in spec, spec
    assert "hour='8'" in spec and "minute='35'" in spec, spec
    assert str(trigger.timezone) == "Asia/Shanghai"

    # 手动触发一次: 真 get_dragon_tiger + 假 provider → 落缓存
    provider = _FakeDragonTigerProvider()
    monkeypatch.setattr(dt, "_provider", lambda: provider)
    monkeypatch.setattr(dt, "cn_today", lambda: date(2026, 8, 29))

    payload = scheduler.run("dragon_tiger_prefetch")
    cache = tmp_path / "dragon_tiger" / "date=2026-08-28.json"
    assert payload["state"] == "ok"
    assert payload["trade_date"] == "2026-08-28"
    assert cache.exists(), "次日预取未落 JSON 缓存"
    assert json.loads(cache.read_text(encoding="utf-8"))["trade_date"] == "2026-08-28"
    # 显式请求的就是本地最近交易日 08-28
    assert {d for _b, d in provider.calls} == {"2026-08-28"}

    # 第二次触发纯本地命中, 不再打上游
    before = len(provider.calls)
    again = scheduler.run("dragon_tiger_prefetch")
    assert len(provider.calls) == before
    assert again["state"] == "ok"

    # 回执形状: job 返回统一容器, 供日志/回执留痕
    assert callback.__name__ == "_prefetch_dragon_tiger"


# ------------------------------------------------------------------
# 4. kline_ext 归档废弃: 读端无回归
# ------------------------------------------------------------------

def _view_names(repo: KlineRepository) -> set[str]:
    rows = repo.db.execute("SELECT view_name FROM duckdb_views()").fetchall()
    return {r[0] for r in rows}


def test_repository_no_longer_creates_kline_ext_dir(tmp_path):
    """目录清单: kline_ext 已废弃不再创建, 其余扩展目录保留。"""
    store = DataStore(tmp_path)
    repo = KlineRepository(store)
    try:
        assert not (tmp_path / "kline_ext").exists()
        assert (tmp_path / "instruments_ext").is_dir()
        assert "kline_ext" not in _view_names(repo)
    finally:
        store.close()


def test_kline_ext_retired_and_ext_tables_still_read(tmp_path):
    """kline_ext 不再建视图; 现有 4 张扩展表 (ext_data 新路径) 读取正常。"""
    store = DataStore(tmp_path)

    # 4 张扩展表 (snapshot: config.json 与 part.parquet 同级)
    ext_ids = ("ext_gn_ths", "ext_hy_ths", "ext_alpha", "ext_beta")
    for i, cfg_id in enumerate(ext_ids):
        cfg_dir = tmp_path / "ext_data" / cfg_id
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "config.json").write_text(
            json.dumps({"id": cfg_id, "mode": "snapshot"}), encoding="utf-8"
        )
        pl.DataFrame({"symbol": ["600519.SH"], "value": [float(i)]}).write_parquet(
            cfg_dir / "part.parquet"
        )

    # 残留的旧 kline_ext 目录 (带数据) —— 读端不得再为它注册视图
    legacy = tmp_path / "kline_ext" / "date=2026-08-28"
    legacy.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"symbol": ["600519.SH"]}).write_parquet(legacy / "part.parquet")

    repo = KlineRepository(store)
    try:
        # 视图清单: 启动注册不再包含 kline_ext (即使旧目录带数据)
        assert "kline_ext" not in _view_names(repo)

        # 4 张扩展表读端 (走既有 _refresh_views 新路径)
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(repo=repo)))
        ext_data._refresh_views(request)

        names = _view_names(repo)
        expected_views = {f"ext_{cfg_id}" for cfg_id in ext_ids}
        assert expected_views <= names, f"扩展视图缺失: {sorted(expected_views - names)}"
        for i, cfg_id in enumerate(ext_ids):
            rows = repo.db.execute(f"SELECT symbol, value FROM ext_{cfg_id}").fetchall()
            assert rows == [("600519.SH", float(i))], cfg_id

        # 旧 kline_ext 目录即使有数据也不再被读端回退注册
        assert "kline_ext" not in _view_names(repo)
        with pytest.raises(duckdb.CatalogException):
            repo.db.execute("SELECT * FROM kline_ext LIMIT 1")
    finally:
        store.close()


def test_ext_read_helpers_no_longer_fall_back_to_kline_ext(tmp_path):
    """_latest_sync_date / _date_range 的旧路径回退已删除: 无新路径时返回 None。"""
    config = SimpleNamespace(id="ext_missing", mode="timeseries", pull=None)

    # 造一个带分区的旧 kline_ext 目录: 回退若还在, 会错误地读出日期
    legacy = tmp_path / "kline_ext" / "date=2026-08-28"
    legacy.mkdir(parents=True)
    (legacy / "part.parquet").write_bytes(b"")

    assert ext_data._latest_sync_date(config, tmp_path) is None
    assert ext_data._date_range(config, tmp_path) is None
