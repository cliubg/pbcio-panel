"""#203 回归: PullScheduler.refresh 的 _tasks 增删 diff 全部在主循环闭包内完成。

refresh 可能从 FastAPI worker 线程调用; 旧实现先在调用方线程读 _tasks
做 diff 再提交闭包, 两步之间主循环可能已改动字典 (TOCTOU)。
本测试验证行为正确性 (增/删/幂等); 竞态本身无法确定性复现。
"""
from __future__ import annotations

import asyncio
import contextlib

import pytest

from app.services import ext_pull
from app.services.ext_data import ExtConfig, ExtConfigStore, PullConfig
from app.services.ext_pull import PullScheduler


def _cfg(cid: str, enabled: bool = True) -> ExtConfig:
    return ExtConfig(
        id=cid, label=cid, mode="snapshot", fields=[],
        pull=PullConfig(
            enabled=enabled, url=f"https://example.test/{cid}",
            schedule_minutes=60,
        ) if enabled else None,
    )


@pytest.fixture()
def scheduler(monkeypatch, tmp_path):
    """跑在真实事件循环上的调度器; _run_loop 打桩避免真实网络。"""
    loop = asyncio.new_event_loop()
    s = PullScheduler()
    s._loop = loop
    s._running = True

    async def _idle(self, config):  # 打桩: 挂起不退出, 等 cancel (self 因类级打桩传入)
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.Event().wait()

    monkeypatch.setattr(PullScheduler, "_run_loop", _idle)
    configs: list[ExtConfig] = []

    def _load_all(self):
        return list(configs)

    monkeypatch.setattr(ext_pull.ExtConfigStore, "load_all", _load_all)
    yield s, loop, configs
    for t in list(s._tasks.values()):
        t.cancel()
    loop.run_until_complete(asyncio.sleep(0))  # 让取消送达协程
    loop.close()


def _drain(loop):
    loop.run_until_complete(asyncio.sleep(0))


def test_refresh_schedules_enabled_configs(scheduler, tmp_path) -> None:
    s, loop, configs = scheduler
    configs.extend([_cfg("a"), _cfg("b"), _cfg("c", enabled=False)])

    s.refresh(tmp_path)  # data_dir 仅透传, 配置来自打桩的 load_all
    _drain(loop)
    assert set(s._tasks) == {"a", "b"}

    # 幂等: 重复 refresh 不重复建任务
    s.refresh(tmp_path)
    _drain(loop)
    assert set(s._tasks) == {"a", "b"}


def test_refresh_removes_disabled_configs(scheduler, tmp_path) -> None:
    s, loop, configs = scheduler
    configs.extend([_cfg("a"), _cfg("b")])
    s.refresh(tmp_path)
    _drain(loop)
    assert set(s._tasks) == {"a", "b"}

    # b 被禁用 → 下次 refresh 移除其任务
    configs[:] = [_cfg("a")]
    s.refresh(tmp_path)
    _drain(loop)
    assert set(s._tasks) == {"a"}


@pytest.mark.asyncio
async def test_completed_pull_preserves_pause_and_recipe_changed_while_writing_receipt(monkeypatch, tmp_path):
    store = ExtConfigStore(tmp_path)
    other_client = ExtConfigStore(tmp_path)
    config = _cfg("plan")
    config.pull.next_run = "2026-10-01T01:00:00Z"
    store.upsert(config)

    async def fetch_result(*args, **kwargs):
        return ext_pull.PullOutcome(6, "2026-10-01", status="success", message="收到 6 行")

    applied_pause = False

    async def pause_before_receipt_write(operation, *args, **kwargs):
        nonlocal applied_pause
        if getattr(operation, "__self__", None) is store and operation != store.get and not applied_pause:
            changed = other_client.get("plan")
            changed.pull.enabled = False
            changed.pull.schedule_minutes = 180
            changed.pull.next_run = None
            other_client.upsert(changed)
            applied_pause = True
        return operation(*args, **kwargs)

    monkeypatch.setattr(ext_pull, "fetch_and_ingest", fetch_result)
    monkeypatch.setattr(ext_pull, "run_ext_data_io", pause_before_receipt_write)
    await ext_pull.execute_and_record_pull(config, tmp_path, store=store)
    saved = other_client.get("plan").pull
    assert applied_pause
    assert (saved.enabled, saved.schedule_minutes, saved.next_run) == (False, 180, None)
    assert (saved.last_status, saved.last_rows, saved.last_message) == ("success", 6, "收到 6 行")


@pytest.mark.asyncio
async def test_manual_and_automatic_entry_share_one_running_pull(monkeypatch, tmp_path):
    store = ExtConfigStore(tmp_path)
    config = _cfg("plan")
    store.upsert(config)
    requested, complete = asyncio.Event(), asyncio.Event()
    calls = []

    async def fetch(config, *args, **kwargs):
        calls.append(config.id)
        if len(calls) == 1:
            requested.set()
            await complete.wait()
        return 6, "2026-10-01"

    monkeypatch.setattr(ext_pull, "fetch_and_ingest", fetch)
    active = asyncio.create_task(ext_pull.execute_and_record_pull(config, tmp_path, store=store))
    await asyncio.wait_for(requested.wait(), timeout=3)
    try:
        with pytest.raises(RuntimeError, match="正在更新"):
            await ext_pull.execute_and_record_pull(config, tmp_path, store=store)
    finally:
        complete.set()
        await asyncio.wait_for(active, timeout=3)
    assert calls == ["plan"]
    assert store.get("plan").pull.last_rows == 6
