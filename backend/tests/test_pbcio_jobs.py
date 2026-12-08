from app.custom.pbcio.jobs import ResearchJobs


def test_unchanged_job_directory_reuses_view_and_atomic_updates_refresh_it(tmp_path, monkeypatch):
    from app.custom.pbcio import jobs

    worker = ResearchJobs(tmp_path, lambda _: {'rows_received': 1}, lambda: [])
    job = worker.submit({'source': 'sample', 'dataset': 'daily', 'params': {'symbol': 'ONE.US'}})
    original_reader = jobs.read_json
    reads = []

    def read(path, default):
        reads.append(path)
        return original_reader(path, default)

    monkeypatch.setattr(jobs, 'read_json', read)
    view = worker.list()
    assert len(reads) == 1
    view[0]['request']['params']['symbol'] = 'MUTATED.US'
    assert worker.list()[0]['request']['params']['symbol'] == 'ONE.US'
    assert len(reads) == 1

    # A different worker instance atomically replaces the receipt.
    other = ResearchJobs(tmp_path, lambda _: {'rows_received': 1}, lambda: [])
    other.run_one(job['id'])
    assert worker.list_summaries()[0]['status'] == 'succeeded'
    assert worker.list()[0]['result']['rows_received'] == 1


def test_list_summaries_keep_scope_and_status_while_full_receipts_remain_available(tmp_path):
    worker = ResearchJobs(tmp_path, lambda _: {'rows_received': 3, 'metadata': {'partial': True, 'raw_details': 'x' * 50000}}, lambda: [])
    job = worker.submit({'source': 'sample', 'dataset': 'daily', 'params': {'symbols': ['ONE.US', 'TWO.US'], 'start_date': '2026-01-01'}})
    finished = worker.run_one(job['id'])
    summary = worker.list_summaries(10)[0]
    assert summary['id'] == job['id']
    assert summary['status'] == finished['status']
    assert summary['request']['params']['symbols_count'] == 2
    assert summary['request']['params']['start_date'] == '2026-01-01'
    assert summary['result']['rows_received'] == 3
    assert 'raw_details' not in summary['result'].get('metadata', {})
    assert worker.get(job['id'])['result']['metadata']['raw_details'] == 'x' * 50000


def test_partial_annual_history_receipt_distinguishes_unavailable_files(tmp_path):
    outcome = {"rows_received": 4, "metadata": {"partial": True, "unavailable_years": [2025]}}
    worker = ResearchJobs(tmp_path, lambda _: outcome, lambda: [])
    job = worker.submit({"source": "chinabond", "dataset": "yield_curve", "params": {"symbol": "CHINABOND_CDB.CN"}})
    finished = worker.run_one(job["id"])
    assert finished["status"] == "partial"
    assert finished["error"] == "当前公开目录缺少部分年度文件，已同步可用年份。"


def test_cached_request_and_summary_values_are_independent_of_callers(tmp_path):
    worker = ResearchJobs(tmp_path, lambda _: {'rows_received': 1}, lambda: [])
    request = {'source': 'sample', 'dataset': 'daily', 'params': {'window': {'kind': 'trading-days'}}}
    initial = worker.submit(request)
    summary = worker.list_summaries()[0]
    summary['request']['params']['window']['kind'] = 'changed-in-response'
    duplicate = worker.submit(request)
    duplicate['request']['params']['window']['kind'] = 'changed-in-duplicate'
    assert worker.list()[0]['request'] == request
    assert worker.get(initial['id'])['request'] == request
    assert len(worker.list()) == 1


def test_duplicate_pending_request_reuses_job_and_success_is_persisted(tmp_path):
    executed = []

    def collect(request):
        executed.append(request)
        return {"rows_received": 2}

    worker = ResearchJobs(tmp_path, collect, lambda: [])
    first = worker.submit({"source": "test", "dataset": "daily", "params": {"symbol": "X"}})
    same = worker.submit({"source": "test", "dataset": "daily", "params": {"symbol": "X"}})
    assert first["id"] == same["id"]
    worker.run_one(first["id"])
    worker.run_one(first["id"])
    assert len(executed) == 1
    assert ResearchJobs(tmp_path, collect, lambda: []).get(first["id"])["result"]["rows_received"] == 2


def test_failure_is_visible_and_retry_is_a_new_attempt(tmp_path):
    def unavailable(_request):
        raise ValueError("缺少授权")

    worker = ResearchJobs(tmp_path, unavailable, lambda: [])
    original = worker.submit({"dataset": "financials"})
    failed = worker.run_one(original["id"])
    assert failed["status"] == "failed"
    assert failed["error"] == "缺少授权"
    retried = worker.retry(original["id"])
    assert retried["id"] != original["id"]
    assert retried["status"] == "queued"


def test_transient_failure_is_delayed_and_quota_is_not_retried(tmp_path):
    from app.data_providers.pbcio import SourceError

    def collect(request):
        raise SourceError("test", request["category"], "可复核失败")

    worker = ResearchJobs(tmp_path, collect, lambda: [])
    transient = worker.run_one(worker.submit({"category": "network"})["id"])
    assert transient["status"] == "queued"
    assert transient["retry_at"] > transient["finished_at"]
    assert worker.run_one(transient["id"])["attempts"] == 1
    permanent = worker.run_one(worker.submit({"category": "quota"})["id"])
    assert permanent["status"] == "failed"
    assert permanent["error_category"] == "quota"


def test_second_process_owner_does_not_start_a_competing_worker(tmp_path):
    from app.services.mining_process_lock import MiningProcessLock

    owner = MiningProcessLock(tmp_path / "worker")
    owner.acquire()
    try:
        assert ResearchJobs(tmp_path, lambda _: {}, lambda: []).start() is False
    finally:
        owner.release()


def test_a_dispatched_batch_is_not_duplicated_while_its_children_are_running(tmp_path):
    from app.custom.pbcio.store import write_json

    request = {"source": "sample", "dataset": "daily", "params": {"all_symbols": True}}
    worker = None

    def execute(task):
        if task.get("params", {}).get("all_symbols"):
            child = worker.submit({"source": "sample", "dataset": "daily", "params": {"symbol": "ONE"}})
            return {"queued_jobs": 1, "child_job_ids": [child["id"]]}
        return {"rows_received": 1}

    worker = ResearchJobs(tmp_path, execute, lambda: [{"enabled": True, "interval_minutes": 5, "request": request}])
    parent = worker.submit(request)
    result = worker.run_one(parent["id"])
    result["created_at"] = "2020-01-01T00:00:00+00:00"
    write_json(worker.root / (parent["id"] + ".json"), result)
    assert worker.get(parent["id"])["child_progress"]["active"] == 1
    assert worker.submit(request)["id"] == parent["id"]
    worker._schedule_due()
    assert len(worker.list()) == 2
    worker.run_one(result["result"]["child_job_ids"][0])
    assert worker.get(parent["id"])["child_progress"]["active"] == 0
    worker._schedule_due()
    assert len(worker.list()) == 3


def test_low_disk_defers_low_priority_data_without_executing_or_losing_job(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import app.custom.pbcio.jobs as module

    monkeypatch.setattr(module.shutil, "disk_usage", lambda _: SimpleNamespace(free=5 * 1024 ** 3))
    calls = []
    worker = ResearchJobs(tmp_path, lambda request: calls.append(request) or {}, lambda: [])
    foreign = worker.submit({"source": "yahoo", "dataset": "daily"}, priority=2)
    assert worker.run_one(foreign["id"])["error_category"] == "capacity"
    assert calls == []
    domestic = worker.submit({"source": "tushare", "dataset": "daily"}, priority=0)
    assert worker.run_one(domestic["id"])["status"] == "succeeded"
    assert len(calls) == 1
