from __future__ import annotations

import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import require_management
from app.custom.pbcio_quant.dashboard import (
    aligned_comparison,
    curve_metrics,
    model_iteration,
    nav_points,
    run_reliability,
    signal_change,
)
from app.custom.pbcio_quant.routes import build_router
from app.custom.pbcio_quant.service import QuantService, atomic_json, clean_result


def configure(tmp_path: Path, script: str | None = None) -> QuantService:
    service = QuantService(tmp_path)
    runner = tmp_path / "private_runner.py"
    runner.write_text(
        script
        or (
            "import argparse,json\n"
            "from pathlib import Path\n"
            "p=argparse.ArgumentParser()\n"
            "for key in ('strategy','mode','date','output','tsp-data-dir','start-date','end-date','candidate'):\n"
            "    p.add_argument('--'+key)\n"
            "a=p.parse_args()\n"
            "result={'strategy_id':a.strategy,'input_as_of':a.date,'health':'HEALTHY',"
            "'signals':[{'symbol':'600000.SH','score':0.125}],"
            "'paper':{'cash':1000,'positions':[]},'model_version':'fixture-v1'}\n"
            "if a.mode=='train':\n"
            "    result.update(signals=[],health='CANDIDATE',candidate={'model':'model.pkl','sha256':'a'*64},validation={'status':'passed'})\n"
            "Path(a.output,'result.json').write_text(json.dumps(result))\n"
        ),
        encoding="utf-8",
    )
    manifest = tmp_path / "manifest.json"
    atomic_json(manifest, {"as_of": "2026-12-04"})
    atomic_json(
        service.config_path,
        {
            "schema_version": 1,
            "strategies": [
                {
                    "id": "V3",
                    "python": sys.executable,
                    "runner": str(runner),
                    "input_manifest": str(manifest),
                    "schedule": {"enabled": False, "hour": 18, "minute": 45},
                }
            ],
        },
    )
    return service


def test_six_registry_entries_have_explicit_configuration_state(tmp_path):
    rows = QuantService(tmp_path).list_strategies()
    assert {row["id"] for row in rows} == {"V3", "V6", "T5", "DPM", "STR", "ETF_MACD"}
    assert all(row["status"] == "unconfigured" and row["reason"] for row in rows)


def test_archived_inference_health_does_not_claim_runner_is_ready(tmp_path):
    service = configure(tmp_path)
    recorded = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    assert service.tick()["result"]["health"] == "HEALTHY"
    atomic_json(service.config_path, {"schema_version": 1, "strategies": []})
    for view in (service.get_strategy("V3"), service.list_strategies(summary=True)[0]):
        assert view["runner_configured"] is False
        assert view["status"] == "unconfigured" and view["health"] is None
        assert view["last_inference_health"] == "HEALTHY"
        assert view["input_as_of"] == "2026-12-04"
    assert service.get_run(recorded["id"])["result"]["health"] == "HEALTHY"


def test_process_result_is_persisted_and_duplicate_submission_is_reused(tmp_path):
    service = configure(tmp_path)
    request = {"strategy_id": "V3", "mode": "infer", "date": "2026-12-04"}
    first = service.submit(request)
    assert service.submit(request)["id"] == first["id"]
    assert service.tick()["status"] == "succeeded"
    restored = QuantService(tmp_path)
    assert restored.get_run(first["id"])["result"]["signals"][0]["score"] == 0.125
    assert restored.submit(request)["status"] == "succeeded"
    assert len(restored.list_runs()) == 1


def test_runtime_manifest_change_rejects_old_queued_code_version(tmp_path):
    service = configure(tmp_path)
    manifest = tmp_path / "private_code_versions.json"
    atomic_json(manifest, {"revision": "first"})
    config = json.loads(service.config_path.read_text())
    config["strategies"][0]["runtime_manifest"] = str(manifest)
    atomic_json(service.config_path, config)
    old = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    atomic_json(manifest, {"revision": "second"})
    new = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    assert old["id"] != new["id"]
    assert service.tick()["status"] == "failed"
    assert "版本已更新" in service.get_run(old["id"])["error"]
    assert service.tick()["status"] == "succeeded"


def test_relative_third_party_outputs_stay_inside_the_private_task_directory(tmp_path):
    service = configure(tmp_path)
    runner = tmp_path / "private_runner.py"
    runner.write_text(
        "from pathlib import Path\nPath('quant-isolated-cwd-proof.txt').write_text('fixture')\n" + runner.read_text()
    )
    task = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    assert service.tick()["status"] == "succeeded"
    assert (service.root / "runs" / task["id"] / "quant-isolated-cwd-proof.txt").read_text() == "fixture"
    assert not (tmp_path / "quant-isolated-cwd-proof.txt").exists()


def test_failed_task_can_retry_and_preserves_last_successful_signals(tmp_path):
    service = configure(tmp_path)
    good = service.submit({"strategy_id": "V3", "date": "2026-12-03"})
    assert service.tick()["status"] == "succeeded"
    bad = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    runner = tmp_path / "private_runner.py"
    runner.write_text("raise RuntimeError('private-value-must-stay-local')\n")
    assert service.tick()["status"] == "failed"
    assert "private-value" not in service.get_run(bad["id"])["error"]
    strategy = service.get_strategy("V3")
    assert strategy["latest_signals"][0]["score"] == 0.125
    assert strategy["latest_run"]["id"] == bad["id"]
    assert strategy["input_as_of"] == good["request"]["date"]
    assert service.retry(bad["id"])["status"] == "queued"


def test_invalid_result_cannot_be_published():
    with pytest.raises(ValueError, match="无效数值"):
        clean_result({"score": float("nan")})


def test_unknown_strategy_or_path_request_is_rejected(tmp_path):
    service = configure(tmp_path)
    with pytest.raises(ValueError, match="未知量化策略"):
        service.submit({"strategy_id": "../outside"})
    with pytest.raises(ValueError, match="任务编号"):
        service.get_run("../../outside")


def test_only_one_worker_can_own_the_runtime_directory(tmp_path):
    first, second = configure(tmp_path), QuantService(tmp_path)
    try:
        assert first.start()
        assert not second.start()
        owner = json.loads((first.root / "worker_owner.json").read_text())
        assert owner["state"] == "running"
        second.stop()
        assert json.loads((first.root / "worker_owner.json").read_text()) == owner
    finally:
        second.stop()
        first.stop()


def test_graceful_restart_requeues_active_task_and_recovers_it(tmp_path):
    service = configure(tmp_path)
    runner = tmp_path / "private_runner.py"
    runner.write_text(
        "import time\nfrom pathlib import Path\n"
        "marker=Path(__file__).with_suffix('.started')\n"
        "if not marker.exists():\n"
        "    marker.touch()\n    time.sleep(60)\n" + runner.read_text()
    )
    task = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    assert service.start()
    deadline = time.monotonic() + 5
    while not runner.with_suffix(".started").exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert runner.with_suffix(".started").exists()
    service.stop()
    assert service.get_run(task["id"])["status"] == "queued"
    restored = QuantService(tmp_path)
    try:
        assert restored.start()
        deadline = time.monotonic() + 5
        while restored.get_run(task["id"])["status"] != "succeeded" and time.monotonic() < deadline:
            time.sleep(0.01)
        assert restored.get_run(task["id"])["status"] == "succeeded"
    finally:
        restored.stop()


def test_api_lists_configuration_and_validates_run_request(tmp_path):
    configure(tmp_path)
    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    app.include_router(build_router())
    app.dependency_overrides[require_management] = lambda: None
    with TestClient(app) as client:
        data = client.get("/api/custom/pbcio-quant/strategies").json()
        assert len(data["strategies"]) == 6
        assert data["strategies"][0]["schedule"]["enabled"] is False
        dashboard = client.get("/api/custom/pbcio-quant/dashboard").json()
        assert dashboard["summary"]["strategy_count"] == 6
        assert [row["id"] for row in dashboard["strategies"]] == ["V3", "V6", "T5", "DPM", "STR", "ETF_MACD"]
        assert client.post(
            "/api/custom/pbcio-quant/runs", json={"strategy_id": "V3", "mode": "live"}
        ).status_code == 422
        response = client.post(
            "/api/custom/pbcio-quant/runs",
            json={"strategy_id": "V3", "mode": "infer", "date": "2026-12-04"},
        )
        assert response.status_code == 200
        run = response.json()["run"]
        assert client.get("/api/custom/pbcio-quant/runs/" + run["id"]).status_code == 200


def test_write_api_requires_management_session(tmp_path):
    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    app.include_router(build_router())
    with TestClient(app) as client:
        assert client.post(
            "/api/custom/pbcio-quant/runs", json={"strategy_id": "V3"}
        ).status_code == 403
        assert client.post(
            "/api/custom/pbcio-quant/strategies/V3/models/rollback"
        ).status_code == 403


def test_schedule_edit_keeps_same_task_identity(tmp_path):
    service = configure(tmp_path)
    first = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    service.set_schedule("V3", True, 21, 15)
    assert service.submit({"strategy_id": "V3", "date": "2026-12-04"})["id"] == first["id"]


def test_training_candidate_preserves_last_signal_and_can_be_selected(tmp_path):
    service = configure(tmp_path)
    service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    assert service.tick()["status"] == "succeeded"
    trained = service.submit({"strategy_id": "V3", "mode": "train", "date": "2026-12-04"})
    assert service.tick()["result"]["validation"]["status"] == "passed"
    detail = service.get_strategy("V3")
    assert detail["latest_signals"][0]["score"] == 0.125
    assert detail["latest_training"]["id"] == trained["id"]
    assert detail["model_candidates"][0]["sha256"] == "a" * 64
    assert detail["status"] == "HEALTHY"
    assert detail["latest_inference"]["mode"] == "infer"
    activated = service.activate_model("V3", trained["id"])
    assert activated["mode"] == "activate"
    assert activated["request"]["candidate_run_id"] == trained["id"]


def test_unvalidated_candidate_cannot_be_activated(tmp_path):
    service = configure(tmp_path)
    signal = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    service.tick()
    with pytest.raises(ValueError, match="尚未通过验证"):
        service.activate_model("V3", signal["id"])


def test_monthly_training_schedule_runs_once_and_keeps_inference_identity(tmp_path):
    service = configure(tmp_path)
    original = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    service.set_training_schedule("V3", True, 1, 8, 5, "day_of_month")
    assert service.submit({"strategy_id": "V3", "date": "2026-12-04"})["id"] == original["id"]
    service._schedule(datetime(2026, 12, 7, 8, 6, tzinfo=ZoneInfo("Asia/Shanghai")))
    assert len([run for run in service.list_runs() if run["mode"] == "train"]) == 1
    service._schedule(datetime(2026, 12, 8, 9, 6, tzinfo=ZoneInfo("Asia/Shanghai")))
    assert len([run for run in service.list_runs() if run["mode"] == "train"]) == 1


def test_first_saturday_training_is_independent_of_weekday_inference(tmp_path):
    service = configure(tmp_path)
    service.set_schedule("V3", True, 7, 0)
    service.set_training_schedule("V3", True, 1, 8, 5, "first_saturday")
    service._schedule(datetime(2026, 12, 4, 9, 0, tzinfo=ZoneInfo("Asia/Shanghai")))
    assert not [run for run in service.list_runs() if run["mode"] == "train"]
    service._schedule(datetime(2026, 12, 5, 8, 4, tzinfo=ZoneInfo("Asia/Shanghai")))
    assert not [run for run in service.list_runs() if run["mode"] == "train"]
    service._schedule(datetime(2026, 12, 5, 8, 6, tzinfo=ZoneInfo("Asia/Shanghai")))
    assert len([run for run in service.list_runs() if run["mode"] == "train"]) == 1
    before = len([run for run in service.list_runs() if run["mode"] == "infer"])
    service._schedule(datetime(2026, 12, 12, 9, 0, tzinfo=ZoneInfo("Asia/Shanghai")))
    assert len([run for run in service.list_runs() if run["mode"] == "train"]) == 1
    assert len([run for run in service.list_runs() if run["mode"] == "infer"]) == before


def test_manual_training_does_not_consume_the_scheduled_first_saturday(tmp_path):
    service = configure(tmp_path)
    service.submit({"strategy_id": "V3", "mode": "train", "date": "2026-12-04"})
    service.set_training_schedule("V3", True, 1, 8, 5, "first_saturday")
    service._schedule(datetime(2026, 12, 5, 8, 6, tzinfo=ZoneInfo("Asia/Shanghai")))
    service._schedule(datetime(2026, 12, 5, 9, 6, tzinfo=ZoneInfo("Asia/Shanghai")))
    training = [run for run in service.list_runs() if run["mode"] == "train"]
    assert len(training) == 2
    assert len([run for run in training if run["request"].get("schedule_period")]) == 1


def test_inference_runs_after_persistent_refresh_dependency(tmp_path):
    service = configure(tmp_path)
    config = json.loads(service.config_path.read_text())
    config["strategies"][0]["refresh_before_infer"] = True
    atomic_json(service.config_path, config)
    inference = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    dependency = inference["request"]["refresh_run_id"]
    assert service.tick()["id"] == dependency
    assert service.get_run(dependency)["status"] == "succeeded"
    completed = service.tick()
    assert completed["id"] == inference["id"]
    assert completed["status"] == "succeeded"


def test_completed_refresh_can_fetch_again_while_active_refresh_is_shared(tmp_path):
    service = configure(tmp_path)
    request = {"strategy_id": "V3", "mode": "refresh", "date": "2026-12-04"}
    with ThreadPoolExecutor(max_workers=4) as pool:
        submitted = list(pool.map(lambda _: service.submit(request), range(4)))
    assert len({row["id"] for row in submitted}) == 1
    first = submitted[0]
    assert service.tick()["status"] == "succeeded"
    second = service.submit(request)
    assert second["id"] != first["id"]
    assert second["status"] == "queued"
    assert service.get_run(first["id"])["status"] == "succeeded"


def test_repeated_active_inference_shares_dependency_and_finished_run_gets_fresh_data(tmp_path):
    service = configure(tmp_path)
    config = json.loads(service.config_path.read_text())
    config["strategies"][0]["refresh_before_infer"] = True
    atomic_json(service.config_path, config)
    request = {"strategy_id": "V3", "mode": "infer"}
    first = service.submit(request)
    assert service.submit(request)["id"] == first["id"]
    assert service.tick()["mode"] == "refresh"
    assert service.submit(request)["id"] == first["id"]
    assert len(service.list_runs()) == 2
    assert service.tick()["id"] == first["id"]
    second = service.submit(request)
    assert second["id"] != first["id"]
    assert second["request"]["refresh_run_id"] != first["request"]["refresh_run_id"]
    assert len(service.list_runs()) == 4


def test_daily_schedule_runs_once_and_does_not_reuse_previous_days_refresh(tmp_path):
    service = configure(tmp_path)
    config = json.loads(service.config_path.read_text())
    config["strategies"][0].update(
        refresh_before_infer=True, schedule={"enabled": True, "hour": 23, "minute": 5},
    )
    atomic_json(service.config_path, config)
    friday = datetime(2026, 12, 4, 23, 5, tzinfo=ZoneInfo("Asia/Shanghai"))
    service._schedule(friday)
    assert len(service.list_runs()) == 2
    first = next(row for row in service.list_runs() if row["mode"] == "infer")
    assert first["request"]["schedule_period"] == "daily:2026-12-04"
    service.tick()
    service.tick()
    service._schedule(friday + timedelta(minutes=20))
    assert len(service.list_runs()) == 2
    service._schedule(friday + timedelta(days=3))
    assert len(service.list_runs()) == 4
    latest = next(row for row in service.list_runs() if row["mode"] == "infer")
    assert latest["request"]["schedule_period"] == "daily:2026-12-07"
    assert latest["request"]["refresh_run_id"] != first["request"]["refresh_run_id"]


def test_daily_inference_skips_a_published_exchange_closure(tmp_path):
    service = configure(tmp_path)
    service.set_schedule("V3", True, 23, 5)
    service.set_training_schedule("V3", True, 25, 8, 5, "day_of_month")
    tz = ZoneInfo("Asia/Shanghai")
    # SSE closed on the Mid-Autumn Festival on Friday and reopened Monday.
    service._schedule(datetime(2026, 9, 25, 23, 5, tzinfo=tz))
    assert [run["mode"] for run in service.list_runs()] == ["train"]
    plan = service.get_strategy("V3")["schedule"]
    assert service._next_daily_at("V3", plan, datetime(2026, 9, 25, 23, 5, tzinfo=tz)) == "2026-09-28T23:05:00+08:00"
    service._schedule(datetime(2026, 9, 28, 23, 5, tzinfo=tz))
    assert [run["request"]["schedule_period"]
            for run in service.list_runs() if run["mode"] == "infer"] == ["daily:2026-09-28"]
    assert service._next_daily_at("V3", plan, datetime(2026, 9, 28, 23, 5, tzinfo=tz)) == "2026-09-29T23:05:00+08:00"


def test_failed_refresh_halts_inference_without_starting_strategy_process(tmp_path):
    service = configure(tmp_path)
    config = json.loads(service.config_path.read_text())
    config["strategies"][0]["refresh_before_infer"] = True
    atomic_json(service.config_path, config)
    inference = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    with service._db() as db:
        db.execute(
            "UPDATE runs SET status='failed',error='fixture source failed' WHERE id=?",
            (inference["request"]["refresh_run_id"],),
        )
    finished = service.tick()
    assert finished["status"] == "succeeded"
    assert finished["result"]["health"] == "HALT"
    assert finished["result"]["paper"]["keep_existing_positions"] is True
    assert not (service.root / "runs" / inference["id"] / "process.log").exists()


def test_transient_failed_task_retries_with_bounded_backoff(tmp_path):
    service = configure(tmp_path)
    task = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    now = datetime.now(UTC)
    with service._db() as db:
        db.execute("UPDATE runs SET status='failed',attempts=1,finished_at=? WHERE id=?", (now.isoformat(), task["id"]))
    service._recover_failures(now + timedelta(seconds=30))
    assert service.get_run(task["id"])["status"] == "failed"
    service._recover_failures(now + timedelta(seconds=61))
    assert service.get_run(task["id"])["status"] == "queued"
    assert service.tick()["status"] == "succeeded"
    with service._db() as db:
        db.execute("UPDATE runs SET status='failed',attempts=3,finished_at=? WHERE id=?", (now.isoformat(), task["id"]))
    service._recover_failures(now + timedelta(hours=1))
    assert service.get_run(task["id"])["status"] == "failed"


@pytest.mark.parametrize("changed", ["input", "runner"])
def test_automatic_recovery_keeps_failed_receipt_for_changed_configuration(tmp_path, changed):
    service = configure(tmp_path)
    task = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    failed_at = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)
    with service._db() as db:
        db.execute(
            "UPDATE runs SET status='failed',attempts=1,error='保存的失败原因',finished_at=? WHERE id=?",
            (failed_at.isoformat(), task["id"]),
        )
    entry = service._entry("V3")
    if changed == "input":
        atomic_json(Path(entry["input_manifest"]), {"as_of": "2026-12-07"})
    else:
        runner = Path(entry["runner"])
        runner.write_text(runner.read_text() + "\n# updated private implementation\n")
    service._recover_failures(failed_at + timedelta(minutes=5))
    prior = service.get_run(task["id"])
    assert prior["status"] == "failed" and prior["error"] == "保存的失败原因"
    assert prior["attempts"] == 1


def test_unconfigured_archive_does_not_retry_or_log_missing_runner_errors(tmp_path, caplog):
    service = configure(tmp_path)
    task = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    failed_at = datetime.now(UTC) - timedelta(days=1)
    with service._db() as db:
        db.execute("UPDATE runs SET status='failed',attempts=1,finished_at=? WHERE id=?", (failed_at.isoformat(), task["id"]))
    config = json.loads(service.config_path.read_text())
    atomic_json(service.config_path, {"schema_version": 1, "strategies": []})
    service._recover_failures()
    assert service.get_run(task["id"])["status"] == "failed"
    assert not caplog.records

    atomic_json(service.config_path, config)
    service._recover_failures()
    assert service.get_run(task["id"])["status"] == "queued"


def configured_dpm(tmp_path):
    service = configure(tmp_path)
    config = json.loads(service.config_path.read_text())
    config["strategies"][0]["id"] = "DPM"
    atomic_json(service.config_path, config)
    task = service.submit({"strategy_id": "DPM", "date": "2026-12-04"})
    assert service.tick()["status"] == "succeeded"
    return service, task


def test_manual_acknowledgement_binds_real_signals_and_never_trades(tmp_path):
    service, task = configured_dpm(tmp_path)
    before = service.get_run(task["id"])
    receipt = service.acknowledge("DPM", {
        "run_id": task["id"], "decision": "confirm", "selected_symbols": ["600000.SH"],
        "note": "fixture decision", "test_only": True,
    })
    assert receipt["effect"] == "record_only_no_execution"
    assert receipt["model_version"] == "fixture-v1"
    assert receipt["signal_hash"] and receipt["input_version"]
    assert receipt["selected_signal_rows"][0]["score"] == 0.125
    assert service.get_run(task["id"]) == before
    assert len(service.list_runs()) == 1
    assert service.get_acknowledgement(receipt["id"]) == receipt
    assert service.list_acknowledgements("DPM")["latest_user_decision"] is None


def test_archived_manual_decisions_remain_readable_without_a_configured_runner(tmp_path):
    service, task = configured_dpm(tmp_path)
    request = {"run_id": task["id"], "decision": "defer", "test_only": True}
    receipt = service.acknowledge("DPM", request)
    service.config_path.rename(service.config_path.with_name("strategies.backup.json"))

    reopened = QuantService(tmp_path)
    assert reopened.get_strategy("DPM")["runner_configured"] is False
    listed = reopened.list_acknowledgements("DPM", task["id"])
    assert listed == {"acknowledgements": [receipt], "latest_user_decision": None}
    with pytest.raises(ValueError, match="尚未配置"):
        service.acknowledge("DPM", request)


def test_strategy_overview_keeps_health_and_model_but_loads_history_only_for_the_selected_strategy(tmp_path):
    service, task = configured_dpm(tmp_path)
    overview = {item['id']: item for item in service.list_strategies(summary=True)}
    detail = service.get_strategy('DPM')
    for field in ('id', 'name', 'status', 'runner_configured', 'health', 'input_as_of', 'model_version', 'reason'):
        assert overview['DPM'][field] == detail[field]
    assert not {'latest_run', 'latest_signals', 'paper', 'paper_accounts'} & overview['DPM'].keys()
    assert detail['latest_run']['id'] == task['id']
    assert detail['latest_signals']


def test_dashboard_returns_source_metrics_and_never_merges_account_curves(tmp_path):
    service, task = configured_dpm(tmp_path)
    account = {
        "id": "legacy-dpm-manual",
        "name": "原DPM四股手工头寸跟踪",
        "strategies": ["DPM"],
        "account_kind": "legacy_manual_positions",
        "execution_policy": "manual_mark_only",
        "paper": {
            "nav_basis": "fixture_source_curve",
            "nav_history": [
                {"date": "20261203", "nav": 100},
                {"date": "2026-12-04", "nav": 102},
                {"date": "2026-12-05", "nav": 99},
            ],
        },
    }
    atomic_json(service.root / "accounts" / "registry.json", {
        "schema_version": 1,
        "formal_enabled": True,
        "accounts": [{
            "id": account["id"], "name": account["name"], "strategies": account["strategies"],
            "account_kind": account["account_kind"], "execution_policy": account["execution_policy"],
        }],
    })
    atomic_json(service.root / "accounts" / account["id"] / "state.json", account)
    dashboard = service.dashboard()
    row = next(item for item in dashboard["strategies"] if item["id"] == "DPM")
    assert dashboard["formal_enabled"] is True
    assert row["latest_run"]["id"] == task["id"]
    assert row["signal_count"] == 1
    assert row["signal_change"]["available"] is False
    assert row["run_health"]["available"] is True
    assert row["model_iteration"]["available"] is False
    assert row["top_signals"][0]["symbol"] == "600000.SH"
    assert row["curve"]["return_pct"] == pytest.approx(-1.0)
    assert row["curve"]["max_drawdown_pct"] == pytest.approx(-(1 - 99 / 102) * 100)
    assert row["account"]["id"] == account["id"]
    assert dashboard["comparison"]["available"] is False
    assert "不合并资金" in dashboard["notes"][0]


def test_strategy_curve_comparison_uses_one_common_rebased_start():
    curves = [
        {"id": "a", "label": "A", "points": [
            {"date": "2026-12-01", "value": 80},
            {"date": "2026-12-02", "value": 90},
            {"date": "2026-12-03", "value": 99},
        ]},
        {"id": "b", "label": "B", "points": [
            {"date": "2026-12-02", "value": 200},
            {"date": "2026-12-03", "value": 210},
        ]},
    ]
    comparison = aligned_comparison(curves)
    assert comparison["available"] is True
    assert comparison["comparison_start"] == "2026-12-02"
    assert comparison["series"][0]["points"][0]["value"] == pytest.approx(100)
    assert comparison["series"][1]["points"][0]["value"] == pytest.approx(100)
    assert comparison["series"][0]["points"][-1]["value"] == pytest.approx(110)


def test_signal_change_reports_turnover_entrants_exits_and_retention():
    previous = {
        "input_as_of": "2026-12-04",
        "signals": [
            {"symbol": "600000.SH", "weight": 0.5},
            {"symbol": "000001.SZ", "weight": 0.5},
        ],
    }
    current = {
        "input_as_of": "2026-12-08",
        "signals": [
            {"symbol": "600000.SH", "weight": 0.4},
            {"symbol": "300750.SZ", "weight": 0.3},
            {"symbol": "688001.SH", "weight": 0.3},
        ],
    }
    change = signal_change(current, previous)
    assert change["available"] is True
    assert change["basis"] == "positive_target_weights"
    assert change["current_input_as_of"] == "2026-12-08"
    assert change["previous_input_as_of"] == "2026-12-04"
    assert change["retained_count"] == 1
    assert change["overlap_pct"] == pytest.approx(100 / 3)
    assert change["turnover_pct"] == pytest.approx(60)
    assert change["entrants_count"] == 2
    assert change["exits_count"] == 1
    assert {row["symbol"] for row in change["entrants"]} == {"300750.SZ", "688001.SH"}
    assert [row["symbol"] for row in change["exits"]] == ["000001.SZ"]


def test_signal_change_uses_top_scores_when_target_weights_are_absent():
    current = {"input_as_of": "2026-12-08", "signals": [
        {"code": "600000.SH", "score": 0.2},
        {"code": "000001.SZ", "score": 0.1},
    ]}
    previous = {"input_as_of": "2026-12-04", "signals": [
        {"code": "600000.SH", "score": 0.3},
        {"code": "300750.SZ", "score": 0.2},
    ]}
    change = signal_change(current, previous)
    assert change["available"] is True
    assert change["basis"] == "top_scores"
    assert change["retained_count"] == 1
    assert change["turnover_pct"] is None
    assert change["entrants_count"] == 1
    assert change["exits_count"] == 1


def test_run_reliability_counts_halts_and_measures_failure_streak():
    rows = [
        {"id": "f", "mode": "infer", "status": "failed", "health": "", "finished_at": "2026-12-08T12:04:00Z"},
        {"id": "h", "mode": "infer", "status": "succeeded", "health": "HALT", "finished_at": "2026-12-08T12:03:00Z"},
        {"id": "s", "mode": "infer", "status": "succeeded", "health": "HEALTHY", "finished_at": "2026-12-08T12:02:00Z"},
        {"id": "c", "mode": "refresh", "status": "cancelled", "health": "", "finished_at": "2026-12-08T12:01:00Z"},
    ]
    result = run_reliability(rows)
    assert result["available"] is True
    assert result["total"] == 4
    assert result["success_count"] == 1
    assert result["failed_count"] == 1
    assert result["halt_count"] == 1
    assert result["cancelled_count"] == 1
    assert result["success_rate_pct"] == pytest.approx(25)
    assert result["failure_streak"] == 2
    assert [row["id"] for row in result["states"]] == ["c", "s", "h", "f"]


def test_model_iteration_keeps_validation_separate_from_activation():
    result = {
        "input_as_of": "2026-12-04",
        "candidate": {"sha256": "b" * 64},
        "validation": {
            "status": "passed", "signal_date": "2026-12-04", "signal_count": 1800,
            "replay": {
                "status": "passed", "start_date": "2026-12-02", "end_date": "2026-12-04",
                "days": 3, "trades": 189, "cash_error": 1e-9, "simulation_return": 0.0123,
            },
        },
    }
    pending = model_iteration("a" * 64, result, run_id="c" * 24, trained_at="2026-12-06T00:00:00Z")
    assert pending["ready_for_activation"] is True
    assert pending["decision"] == "pending_activation"
    assert pending["active_matches_candidate"] is False
    assert pending["replay"]["simulation_return_pct"] == pytest.approx(1.23)
    active = model_iteration("b" * 64, result)
    assert active["ready_for_activation"] is False
    assert active["decision"] == "active"
    invalid = model_iteration("a" * 64, {**result, "validation": {"status": "failed"}})
    assert invalid["ready_for_activation"] is False
    assert invalid["decision"] == "review"


def test_nav_curve_metrics_reject_empty_sections_and_keep_explicit_drawdown():
    assert nav_points({"nav_history": [{"date": "not-a-date", "nav": 1}]}) == []
    points = nav_points({"nav_history": [
        {"date": "20261201", "equity": 100},
        {"date": "2026-12-02", "nav": "120"},
        {"date": "2026-12-03", "value": 90},
    ]})
    metrics = curve_metrics(points)
    assert metrics["return_pct"] == pytest.approx(-10)
    assert metrics["max_drawdown_pct"] == pytest.approx(-25)
    assert metrics["current_drawdown_pct"] == pytest.approx(-25)


def test_manual_acknowledgement_rejects_forged_symbols_and_halted_inputs(tmp_path):
    service, task = configured_dpm(tmp_path)
    with pytest.raises(ValueError, match="以外"):
        service.acknowledge("DPM", {"run_id": task["id"], "decision": "confirm", "selected_symbols": ["999999.SH"]})
    result = service.get_run(task["id"])["result"]
    result["health"] = "HALT"
    with service._db() as db:
        db.execute("UPDATE runs SET result=? WHERE id=?", (json.dumps(result), task["id"]))
    with pytest.raises(ValueError, match="真实推理"):
        service.acknowledge("DPM", {"run_id": task["id"], "decision": "defer"})


def test_manual_acknowledgement_idempotency_is_safe_under_concurrent_retry(tmp_path):
    service, task = configured_dpm(tmp_path)
    request = {"run_id": task["id"], "decision": "defer", "client_request_id": "fixture-request-1", "test_only": True}
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: service.acknowledge("DPM", request), range(2)))
    assert replies[0] == replies[1]
    assert len(service.list_acknowledgements("DPM")["acknowledgements"]) == 1
    with pytest.raises(ValueError, match="不同"):
        service.acknowledge("DPM", {**request, "decision": "reject"})


def test_manual_acknowledgement_and_its_notes_require_management(tmp_path):
    app = FastAPI()
    app.state.repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    app.include_router(build_router())
    with TestClient(app) as client:
        assert client.post("/api/custom/pbcio-quant/strategies/DPM/acknowledgements", json={
            "run_id": "a" * 24, "decision": "defer",
        }).status_code == 403
        assert client.get("/api/custom/pbcio-quant/strategies/DPM/acknowledgements").status_code == 403


def test_history_filters_and_counts_the_full_parquet_table(tmp_path):
    import polars as pl
    service = configure(tmp_path)
    task = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    assert service.tick()["status"] == "succeeded"
    rows = [{"date": "2026-12-03" if number < 1100 else "2026-12-04",
             "symbol": "600000.SH" if number % 2 == 0 else "000001.SZ", "score": number / 10000} for number in range(2200)]
    path = service.root / "runs" / task["id"] / "signals_history.parquet"
    pl.DataFrame(rows).write_parquet(path)
    result = service.get_run(task["id"])["result"]
    result.update(records=rows[:2], record_count=2200, records_truncated=True,
                  history_artifacts={"signals": {"file": path.name, "rows": 2200, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}})
    with service._db() as db:
        db.execute("UPDATE runs SET result=? WHERE id=?", (json.dumps(result), task["id"]))
    actual = service.history(task["id"], "signals", "2026-12-04", "2026-12-04", "000001.SZ", 5, 7)
    assert actual["total"] == 550 and len(actual["rows"]) == 7
    assert actual["rows"][0]["score"] == 1111 / 10000
    assert actual["has_more"] and actual["complete_source"]
    assert actual["run_status"] == "succeeded"


def test_history_rejects_path_escape_and_changed_artifacts(tmp_path):
    import polars as pl
    service = configure(tmp_path)
    task = service.submit({"strategy_id": "V3", "date": "2026-12-04"})
    service.tick()
    path = service.root / "runs" / task["id"] / "signals_history.parquet"
    pl.DataFrame([{"date": "2026-12-04", "symbol": "600000.SH"}]).write_parquet(path)
    result = service.get_run(task["id"])["result"]
    result["history_artifacts"] = {"signals": {"file": "../outside.parquet", "sha256": "a" * 64}}
    with service._db() as db:
        db.execute("UPDATE runs SET result=? WHERE id=?", (json.dumps(result), task["id"]))
    with pytest.raises(ValueError, match="位置"):
        service.history(task["id"])
    result["history_artifacts"]["signals"]["file"] = path.name
    with service._db() as db:
        db.execute("UPDATE runs SET result=? WHERE id=?", (json.dumps(result), task["id"]))
    with pytest.raises(ValueError, match="校验"):
        service.history(task["id"])
