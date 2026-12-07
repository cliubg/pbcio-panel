import json
from datetime import UTC, date, datetime
from hashlib import sha256

import polars as pl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.engine_job_records import recovery_router
from app.backtest.local_daily_bundle import write_local_daily_bundle
from app.custom.assistant import actions, chat_service
from app.custom.assistant.tools import ToolContext, execute_assistant_tool
from app.services.engine_jobs.artifact_records import ArtifactReference
from app.services.engine_jobs.local_snapshot_models import LocalDailyPlan, LocalDailyRequest
from app.services.engine_jobs.storage import JobStore
from app.tickflow.local_daily import LocalDailySnapshotInputs


def publish_snapshot(store, *, key="completed", factors=True):
    start, end = date(2025, 7, 1), date(2025, 7, 2)
    symbol = "600000.SH"
    plan = LocalDailyPlan(
        request=LocalDailyRequest(idempotency_key=key, symbols=(symbol,), start=start, end=end),
        source_revision="1" * 64,
    )
    store.create(plan)
    attempt = store.begin(plan.plan_id, "prices.snapshot")
    relative = f"jobs/{plan.plan_id}/prices.snapshot/{attempt['number']}/output"
    output = store.path(relative)
    data = LocalDailySnapshotInputs(
        bars=pl.DataFrame({
            "symbol": [symbol, symbol], "date": [start, end],
            **{name: [10.0, 5.2] for name in ("open", "high", "low", "close")},
            "volume": [1_000.0, 1_000.0], "amount": [500_000.0, 500_000.0],
        }),
        factor_events=pl.DataFrame({"symbol": [symbol], "trade_date": [end], "ex_factor": [2.0]}).head(1 if factors else 0),
        factor_covered_symbols=frozenset({symbol} if factors else ()),
        observed_day_partitions=(start, end),
        revision=plan.source_revision,
        observed_at=datetime(2025, 7, 4, tzinfo=UTC),
    )
    write_local_daily_bundle(output, plan, data)
    artifact = ArtifactReference(
        path=relative, kind="snapshot", identity=sha256((output / "bundle.json").read_bytes()).hexdigest(),
    )
    store.finish(plan.plan_id, "prices.snapshot", attempt["token"], "succeeded", artifact=artifact.model_dump())
    return plan.plan_id


@pytest.mark.asyncio
async def test_assistant_reads_the_published_snapshot_shown_on_the_page(tmp_path):
    store = JobStore(tmp_path)
    job_id = publish_snapshot(store)
    app = FastAPI()
    app.state.engine_job_archive = store
    app.include_router(recovery_router())
    with TestClient(app) as client:
        response = client.get(f"/api/engine-jobs/{job_id}/snapshots/prices")
        assert response.status_code == 200, response.text
        page = response.json()

    ctx = ToolContext(data_dir=tmp_path)
    ctx.engine_job_store = store
    ctx.engine_research = {"view": "snapshot", "job_id": job_id, "node_id": "prices", "snapshot_id": page["snapshot_id"]}
    query = await execute_assistant_tool("get_engine_research", {}, ctx)
    assert query["ok"], query
    outcome = query["result"]
    assert outcome["snapshot_id"] == page["snapshot_id"]
    assert outcome["backtest"]["symbols"] == page["backtest"]["symbols"]
    for tool_row, api_row in zip(outcome["datasets"], page["datasets"], strict=True):
        assert tool_row["version_id"] == api_row["version_id"]
        assert tool_row["coverage"]["row_count"] == api_row["coverage"]["row_count"]
        assert tool_row["knowledge_basis"] == api_row["knowledge_basis"]
        assert tool_row["source_ids"] == api_row["source_ids"]
    assert outcome["reference"] == {
        "kind": "snapshot_backtest", "job_id": job_id, "node_id": "prices", "snapshot_id": page["snapshot_id"],
    }
    assert "path" not in outcome

    ctx.engine_research["snapshot_id"] = "f" * 64
    stale = await execute_assistant_tool("get_engine_research", {}, ctx)
    assert not stale["ok"] and "重新打开" in stale["error"]


@pytest.mark.asyncio
async def test_assistant_incomplete_factors_have_no_replay_action(tmp_path):
    store = JobStore(tmp_path)
    job_id = publish_snapshot(store, key="partial", factors=False)
    ctx = ToolContext(data_dir=tmp_path)
    ctx.engine_job_store = store
    ctx.engine_research = {"view": "snapshot", "job_id": job_id, "node_id": "prices"}
    result = await execute_assistant_tool("get_engine_research", {}, ctx)
    assert result["ok"]
    data = result["result"]
    assert data["backtest"] is None
    assert data["datasets"][1]["coverage"]["status"] == "empty"
    assert data["reference"]["kind"] == "engine_job"

    invalid = await execute_assistant_tool("run_backtest", {"strategy_id": "demo"}, ctx)
    assert invalid["ok"] is False and "覆盖不足" in invalid["error"]


@pytest.mark.parametrize("approve", [True, False])
async def test_snapshot_backtest_confirmation_binds_the_worker_to_the_visible_version(tmp_path, monkeypatch, approve):
    from app.backtest import worker
    from app.services import heavy_job_limiter
    from app.services.engine_jobs.snapshot_query import read_snapshot_summary

    store = JobStore(tmp_path)
    job_id = publish_snapshot(store)
    visible = read_snapshot_summary(store, job_id, "prices")
    selection = {"view": "snapshot", "job_id": job_id, "node_id": "prices", "snapshot_id": visible["snapshot_id"]}
    task_calls = []
    confirmed = False

    def run_worker(task):
        assert confirmed and approve
        task_calls.append(task)
        return {
            "run_id": "d" * 10, "stats": {"n_trades": 1}, "evidence": {"persistence": {"status": "saved"}},
        }

    steps = iter((
        {"type": "round_end", "tool_calls": [{"id": "selected-run", "name": "run_backtest",
                                             "arguments": '{"strategy_id":"sample"}'}]},
        {"type": "round_end", "tool_calls": []},
    ))

    async def fake_round(*_args, **_kwargs):
        yield next(steps)

    monkeypatch.setattr(worker, "run_worker_task", run_worker)
    monkeypatch.setattr(heavy_job_limiter, "_memory_admission_ok", lambda: True)
    monkeypatch.setattr(chat_service, "ai_configured", lambda: True)
    monkeypatch.setattr(chat_service, "is_codex_cli_provider", lambda: False)
    monkeypatch.setattr(chat_service, "stream_openai_round", fake_round)
    monkeypatch.setattr(actions, "auto_approve_enabled", lambda: False)
    events = []
    async for line in chat_service.chat_stream(
        history=[{"role": "user", "content": "回测这个快照"}], context={"engine_research": selection},
        data_dir=str(tmp_path), engine_job_store=store,
    ):
        event = json.loads(line)
        events.append(event)
        if event["type"] == "action_confirm":
            assert not task_calls
            confirmed = True
            await actions.registry.resolve(event["call_id"], approve)

    assert confirmed
    preview = next(event["args"] for event in events if event["type"] == "tool_call")
    assert preview["snapshot_id"] == visible["snapshot_id"]
    assert preview["start"] == "2025-07-01" and preview["end"] == "2025-07-02"
    assert preview["symbols"] == ["600000.SH"] and preview["price_basis"] == "qfq"
    result = next(event for event in events if event["type"] == "tool_result")
    assert result["ok"] is approve
    if not approve:
        assert task_calls == []
        assert "reference" not in result
        return
    assert result["reference"] == {"kind": "backtest_evidence", "run_id": "d" * 10}
    assert len(task_calls) == 1
    config = task_calls[0]["config"]
    assert config["snapshot"] == {field: selection[field] for field in ("job_id", "node_id", "snapshot_id")}
    assert config["symbols"] == preview["symbols"]
    assert config["start"] == preview["start"] and config["end"] == preview["end"]
