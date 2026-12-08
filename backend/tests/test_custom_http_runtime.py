"""The original source registry can use HTTP without the separate data engine."""

import logging
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from textwrap import dedent

import httpx
import pytest

from app.data_providers.base import ProviderRequestError
from app.data_providers.custom import provider
from app.data_providers.custom.config import AuthConfig, CustomSourceConfig, DatasetConfig

FIELDS = {
    field: field for field in ("symbol", "date", "open", "high", "low", "close", "volume", "amount")
}
DAY = datetime(2026, 12, 4)


def test_an_existing_yaml_source_works_without_external_engine_packages(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    script = dedent(
        """
        import importlib.abc
        import sys
        from datetime import datetime

        import httpx

        class NoExternalEngine(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if fullname.startswith("tivelo_"):
                    raise ModuleNotFoundError(fullname, name=fullname)

        assert not any(name.startswith("tivelo_") for name in sys.modules)
        sys.meta_path.insert(0, NoExternalEngine())
        from app.data_providers.custom import data_sources_dir, get_provider, load_all

        folder = data_sources_dir()
        folder.mkdir()
        (folder / "existing.yaml").write_text(
            "name: existing\\ndatasets:\\n  daily:\\n"
            "    url: https://example.test/history\\n"
            "    research_profile: cn.equity.regular.raw.lot100.v1\\n"
            "    response_path: data.rows\\n"
            "    field_map: { ticker: symbol, day: date, Open: open, High: high, Low: low,"
            " Close: close, Volume: volume, Amount: amount }\\n"
        )
        requested = []

        def request(req):
            requested.append(req)
            assert req.url.path == "/history" and req.url.params["symbols"] == "000001.SZ"
            return httpx.Response(200, json={"data": {"rows": [{
                "ticker": "000001.SZ", "day": "2026-12-04", "Open": 12.0, "High": 12.5,
                "Low": 12.0, "Close": 12.34, "Volume": 5, "Amount": 6100,
            }]}})

        ordinary = httpx.Client
        httpx.Client = lambda **options: ordinary(**options, transport=httpx.MockTransport(request))
        try:
            load_all(include_plugins=False)
            source = get_provider("existing")
            assert source.test_dataset("daily", ["000001.SZ"])["preview"][0]["close"] == 12.34
            day = datetime(2026, 12, 4)
            row, = source.get_daily_checked(["000001.SZ"], day, day).to_dicts()
            assert row["date"].isoformat() == "2026-12-04"
            assert row["volume"] == 5 and row["amount"] == 6100
            assert len(requested) == 2
        finally:
            httpx.Client = ordinary
        assert not any(name.startswith("tivelo_") for name in sys.modules)
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=backend,
        env={**os.environ, "DATA_DIR": str(tmp_path), "PYTHONPATH": os.pathsep.join(sys.path)},
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def build_source(monkeypatch, handler):
    monkeypatch.setenv("EXAMPLE_HTTP_SOURCE_KEY", "redaction-example-key")
    settings = CustomSourceConfig(
        "example",
        "Example",
        AuthConfig(type="query", token_env="EXAMPLE_HTTP_SOURCE_KEY", param="access_token"),
        {
            "daily": DatasetConfig(
                "https://example.test/history", batch=1, response_path="data.rows", field_map=FIELDS
            )
        },
    )
    source = provider.GenericHTTPProvider(settings)
    source._client.close()
    source._client = httpx.Client(transport=httpx.MockTransport(handler))
    return source


def test_settings_trial_never_prints_the_token_when_the_supplier_denies_access(monkeypatch, caplog):
    def denied(req):
        assert req.url.params["access_token"] == "redaction-example-key"
        return httpx.Response(403, json={"detail": "redaction-example-key"})

    source = build_source(monkeypatch, denied)
    caplog.set_level(logging.INFO, logger="httpx")
    try:
        with pytest.raises(ProviderRequestError) as failure:
            source.test_dataset("daily", ["000001.SZ"])
    finally:
        source.close()

    assert "redaction-example-key" not in str(failure.value)
    assert "redaction-example-key" not in caplog.text


def test_rate_limit_reaches_the_sync_job_without_trying_other_batches(monkeypatch):
    attempts = []

    def limit(req):
        attempts.append(req.url.params["symbols"])
        return httpx.Response(429, headers={"Retry-After": "17"}, json={})

    source = build_source(monkeypatch, limit)
    monkeypatch.setattr(provider.time, "sleep", lambda delay: None)
    try:
        with pytest.raises(ProviderRequestError) as failure:
            source.get_daily(["000001.SZ", "000002.SZ"], DAY, DAY)
    finally:
        source.close()

    assert failure.value.code == "RATE_LIMITED"
    assert failure.value.retry_after == 17
    assert attempts == ["000001.SZ"]


def test_rate_limit_after_a_successful_batch_retains_only_the_received_rows(monkeypatch):
    attempts = []

    def receive(req):
        symbol = req.url.params["symbols"]
        attempts.append(symbol)
        if symbol != "000001.SZ":
            return httpx.Response(429, headers={"Retry-After": "6"})
        return httpx.Response(
            200,
            json={
                "data": {
                    "rows": [
                        {
                            "symbol": symbol,
                            "date": "2026-12-04",
                            "open": 10.0,
                            "high": 11.0,
                            "low": 9.5,
                            "close": 10.4,
                            "volume": 8,
                            "amount": 8100.0,
                        }
                    ]
                }
            },
        )

    source = build_source(monkeypatch, receive)
    try:
        rows = source.get_daily(["000001.SZ", "000002.SZ", "000003.SZ"], DAY, DAY)
    finally:
        source.close()
    assert attempts == ["000001.SZ", "000002.SZ"]
    assert rows["symbol"].to_list() == ["000001.SZ"]
    assert rows["close"].to_list() == [10.4]


def test_exhausted_http_server_retries_are_reported_as_failure(monkeypatch):
    calls = []

    def unavailable(req):
        calls.append(req.url.path)
        return httpx.Response(503, json={"detail": "unavailable"})

    source = build_source(monkeypatch, unavailable)
    monkeypatch.setattr(provider.time, "sleep", lambda delay: None)
    try:
        with pytest.raises(ProviderRequestError) as failure:
            source.get_daily(["000001.SZ"], DAY, DAY)
    finally:
        source.close()

    assert failure.value.code == "SOURCE_UNAVAILABLE"
    assert calls == ["/history", "/history"]
