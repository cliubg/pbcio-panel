import json

import pytest

from app.custom.pbcio import service as service_module
from app.data_providers.pbcio import FetchResult, SourceError


class FundProvider:
    def __init__(self, result):
        self.result = result

    def fetch(self, dataset, params):
        return self.result


@pytest.mark.parametrize(
    ("dataset", "row"),
    [
        ("fund_profiles", {"symbol": "028240.OF", "date": "2026-12-09", "name": "样例基金-A"}),
        ("fund_nav", {"symbol": "028240.OF", "date": "2026-12-09", "value": 1.0}),
    ],
)
def test_fund_receipt_records_only_published_coverage(tmp_path, monkeypatch, dataset, row):
    service = service_module.ResearchService(tmp_path)
    service.configure_source("tushare", {}, True)
    provider = FundProvider(FetchResult([row], "tushare"))
    monkeypatch.setattr(service_module, "resolve_credentials", lambda *args, **kwargs: {})
    monkeypatch.setattr("app.data_providers.pbcio.create_provider", lambda *args, **kwargs: provider)

    result = service.collect({"source": "tushare", "dataset": dataset, "params": {}})

    assert result["rows_received"] == 1
    health = service.store.root / "source_health" / "tushare.json"
    receipt = json.loads(health.read_text())[dataset]
    coverage = next(
        item for item in service.store.coverage()
        if item["dataset"] == dataset and item["source"] == "tushare"
    )
    assert receipt["status"] == "succeeded"
    assert receipt["rows_received"] == 1
    assert receipt["coverage"] == {
        key: coverage[key]
        for key in ("symbols", "rows", "first_date", "last_date", "record_first_date", "record_last_date", "updated_at")
        if key in coverage
    }


def test_fund_failure_never_publishes_or_reports_coverage(tmp_path, monkeypatch):
    service = service_module.ResearchService(tmp_path)
    service.configure_source("tushare", {}, True)
    failure = FetchResult([], "tushare", {
        "partial": True,
        "failed_symbols": [{"symbol": "028240.OF", "category": "permission"}],
    })
    monkeypatch.setattr(service_module, "resolve_credentials", lambda *args, **kwargs: {})
    monkeypatch.setattr("app.data_providers.pbcio.create_provider", lambda *args, **kwargs: FundProvider(failure))

    with pytest.raises(SourceError):
        service.collect({"source": "tushare", "dataset": "fund_nav", "params": {}})

    health = service.store.root / "source_health" / "tushare.json"
    receipt = json.loads(health.read_text())["fund_nav"]
    assert receipt["status"] == "failed"
    assert "rows_received" not in receipt
    assert "coverage" not in receipt
    assert service.store.manifest()["datasets"].get("fund_nav", {}) == {}
