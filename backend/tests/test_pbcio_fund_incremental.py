import json

import pytest

from app.custom.pbcio import service as service_module
from app.data_providers.pbcio import FetchResult, SourceError


class SequenceProvider:
    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    def fetch(self, dataset, params):
        result = self.results[min(self.calls, len(self.results) - 1)]
        self.calls += 1
        return result


def continuous_nav_plan(service):
    return next(
        plan["request"]["params"]
        for plan in service.effective_schedules()
        if plan["request"]["source"] == "tushare"
        and plan["request"]["dataset"] == "fund_nav"
    )


def seed_watermark(service, params, last_date):
    from app.custom.pbcio.incremental import scope_watermark_key
    from app.custom.pbcio.store import write_json

    scope = scope_watermark_key("tushare", "fund_nav", params)
    path = service.store.root / "watermarks" / (scope.replace(":", "-") + ".json")
    write_json(path, {"last_successful_date": last_date, "backfill_cursor": None}, private=True)


def read_watermark(service, params):
    from app.custom.pbcio.incremental import scope_watermark_key

    scope = scope_watermark_key("tushare", "fund_nav", params)
    path = service.store.root / "watermarks" / (scope.replace(":", "-") + ".json")
    return json.loads(path.read_text(encoding="utf-8"))


def test_real_nav_plan_uses_watermark_and_absorbs_the_next_disclosure(tmp_path, monkeypatch):
    service = service_module.ResearchService(tmp_path)
    service.configure_source("tushare", {}, True)
    params = continuous_nav_plan(service)
    assert params == {"latest_business_days": 7, "overlap_business_days": 1}
    seed_watermark(service, params, "2026-12-10")

    provider = SequenceProvider([
        FetchResult([{"symbol": "028240.OF", "date": request_date, "value": 1.0}], "tushare")
        for request_date in ("2026-12-10", "2026-12-11")
    ])
    monkeypatch.setattr(service_module, "resolve_credentials", lambda *args, **kwargs: {})
    monkeypatch.setattr("app.data_providers.pbcio.create_provider", lambda *args, **kwargs: provider)

    first = service.collect({"source": "tushare", "dataset": "fund_nav", "params": dict(params)})

    assert first["queued_jobs"] == 2
    assert first["dates"] == ["2026-12-10", "2026-12-11"]
    for job_id in first["child_job_ids"]:
        child = service.jobs.get(job_id)
        assert "date" in child["request"]["params"]
        assert "latest_business_days" not in child["request"]["params"]
        assert "overlap_business_days" not in child["request"]["params"]
        service.jobs.run_one(job_id)

    assert read_watermark(service, params)["last_successful_date"] == "2026-12-11"
    receipt = json.loads((service.store.root / "source_health" / "tushare.json").read_text())["fund_nav"]
    assert receipt["coverage"]["last_date"] == "2026-12-11"

    second = service.collect({"source": "tushare", "dataset": "fund_nav", "params": dict(params)})

    assert second["queued_jobs"] == 1
    assert second["dates"] == ["2026-12-11"]
    assert read_watermark(service, params)["last_successful_date"] == "2026-12-11"


def test_failed_incremental_run_preserves_previous_real_coverage(tmp_path, monkeypatch):
    service = service_module.ResearchService(tmp_path)
    service.configure_source("tushare", {}, True)
    provider = SequenceProvider([
        FetchResult([{"symbol": "028240.OF", "date": "2026-12-09", "value": 1.0}], "tushare"),
        FetchResult([], "tushare", {
            "partial": True,
            "failed_symbols": [{"symbol": "028240.OF", "category": "permission"}],
        }),
    ])
    monkeypatch.setattr(service_module, "resolve_credentials", lambda *args, **kwargs: {})
    monkeypatch.setattr("app.data_providers.pbcio.create_provider", lambda *args, **kwargs: provider)

    service.collect({"source": "tushare", "dataset": "fund_nav", "params": {}})
    with pytest.raises(SourceError):
        service.collect({"source": "tushare", "dataset": "fund_nav", "params": {}})

    receipt = json.loads((service.store.root / "source_health" / "tushare.json").read_text())["fund_nav"]
    assert receipt["status"] == "failed"
    assert receipt["error_category"] == "permission"
    assert receipt["coverage"]["rows"] == 1
    assert receipt["coverage"]["last_date"] == "2026-12-09"


def test_failed_profile_run_preserves_previous_real_coverage(tmp_path, monkeypatch):
    service = service_module.ResearchService(tmp_path)
    service.configure_source("tushare", {}, True)
    provider = SequenceProvider([
        FetchResult([{"symbol": "028240.OF", "date": "2026-12-09", "name": "样例基金"}], "tushare"),
        FetchResult([], "tushare", {
            "partial": True,
            "failed_symbols": [{"symbol": "028240.OF", "category": "permission"}],
        }),
    ])
    monkeypatch.setattr(service_module, "resolve_credentials", lambda *args, **kwargs: {})
    monkeypatch.setattr("app.data_providers.pbcio.create_provider", lambda *args, **kwargs: provider)

    service.collect({"source": "tushare", "dataset": "fund_profiles", "params": {"status": "L"}})
    with pytest.raises(SourceError):
        service.collect({"source": "tushare", "dataset": "fund_profiles", "params": {"status": "L"}})

    receipt = json.loads((service.store.root / "source_health" / "tushare.json").read_text())["fund_profiles"]
    assert receipt["status"] == "failed"
    assert receipt["coverage"]["rows"] == 1
    assert receipt["coverage"]["record_last_date"] == "2026-12-09"


def read_health(service, dataset):
    return json.loads((service.store.root / "source_health" / "tushare.json").read_text())[dataset]


def test_fund_receipts_align_rows_carry_job_id_and_profile_dates(tmp_path, monkeypatch):
    service = service_module.ResearchService(tmp_path)
    service.configure_source("tushare", {}, True)
    provider = SequenceProvider([
        FetchResult([{"symbol": "028240.OF", "date": "2026-12-09", "value": 1.0}], "tushare"),
        FetchResult([{"symbol": "028241.OF", "date": "2026-12-09", "value": 1.0}], "tushare"),
        FetchResult([
            {"symbol": "028240.OF", "date": "2026-12-09", "name": "样例基金A"},
            {"symbol": "028241.OF", "date": "2026-12-09", "name": "样例基金C"},
        ], "tushare"),
    ])
    monkeypatch.setattr(service_module, "resolve_credentials", lambda *args, **kwargs: {})
    monkeypatch.setattr("app.data_providers.pbcio.create_provider", lambda *args, **kwargs: provider)

    # 分两批发布两个份额：第二批回执的 rows_received 不再停在本批条数。
    for _ in range(2):
        job = service.jobs.submit({"source": "tushare", "dataset": "fund_nav", "params": {}})
        service.jobs.run_one(job["id"])

    nav = read_health(service, "fund_nav")
    assert nav["status"] == "succeeded"
    assert nav["job_id"]
    assert nav["rows_received"] == nav["coverage"]["rows"] == 2
    assert nav["first_date"] == nav["coverage"]["first_date"] == "2026-12-09"
    assert nav["last_date"] == nav["coverage"]["last_date"] == "2026-12-09"

    # 非任务路径（直接 collect）不得把 null job_id 写进回执。
    service.collect({"source": "tushare", "dataset": "fund_profiles", "params": {"status": "L"}})
    profiles = read_health(service, "fund_profiles")
    assert profiles["status"] == "succeeded"
    assert profiles.get("job_id") is not None or "job_id" not in profiles
    assert profiles["rows_received"] == profiles["coverage"]["rows"] == 2
    assert profiles["first_date"] == "2026-12-09"
    assert profiles["last_date"] == "2026-12-09"
