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


def test_two_fund_nav_syncs_incrementally_keep_share_codes_independent(tmp_path, monkeypatch):
    service = service_module.ResearchService(tmp_path)
    service.configure_source("tushare", {}, True)
    provider = SequenceProvider([
        FetchResult([{"symbol": "028240.OF", "date": "2026-12-09", "value": 1.0}], "tushare"),
        FetchResult([{"symbol": "028241.OF", "date": "2026-12-10", "value": 1.0}], "tushare"),
    ])
    monkeypatch.setattr(service_module, "resolve_credentials", lambda *args, **kwargs: {})
    monkeypatch.setattr("app.data_providers.pbcio.create_provider", lambda *args, **kwargs: provider)

    first = service.collect({"source": "tushare", "dataset": "fund_nav", "params": {}})
    second = service.collect({"source": "tushare", "dataset": "fund_nav", "params": {}})

    assert first["rows_received"] == 1
    assert second["rows_received"] == 1
    symbols = {row["symbol"] for row in service.store.rows("fund_nav")}
    assert symbols == {"028240.OF", "028241.OF"}
    receipt = json.loads((service.store.root / "source_health" / "tushare.json").read_text())["fund_nav"]
    assert receipt["status"] == "succeeded"
    assert receipt["coverage"]["rows"] == 2
    assert receipt["coverage"]["last_date"] == "2026-12-10"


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
