from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.pbcio import routes
from app.data_providers.pbcio_demo.provider import BundledSampleProvider

ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = ROOT / "scripts" / "build_pbcio_demo_bundle.py"


def _provider(tmp_path):
    output = tmp_path / "pbcio-demo-2026-12-01-v1"
    subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--output", str(output)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return BundledSampleProvider(output.parent)


def test_samples_endpoint_lists_six_read_only_tasks(tmp_path):
    app = FastAPI()
    app.include_router(routes.router)
    app.state.pbcio_demo_provider = _provider(tmp_path)
    with TestClient(app) as client:
        response = client.get("/api/custom/pbcio/samples")

    assert response.status_code == 200
    payload = response.json()
    assert payload["active_bundle_id"] == "pbcio-demo-2026-12-01-v1"
    assert payload["provider_id"] == "pbcio.demo.bundle"
    assert payload["data_origin"] == "synthetic"
    assert payload["read_only"] is True
    assert payload["network_required"] is False
    assert payload["credential_required"] is False
    assert [item["task_id"] for item in payload["tasks"]] == [
        "stock",
        "bond",
        "index",
        "fund",
        "fx_commodity",
        "ai",
    ]
    assert payload["health"]["status"] == "ready"
    assert str(tmp_path) not in response.text


def test_sample_observation_rejects_an_unknown_bundle_before_reading_data(tmp_path):
    app = FastAPI()
    app.include_router(routes.router)
    app.state.pbcio_demo_provider = _provider(tmp_path)
    with TestClient(app) as client:
        response = client.get(
            "/api/custom/pbcio/observations/daily",
            params={
                "data_mode": "sample",
                "bundle_id": "pbcio-demo-unknown",
                "asset_type": "stock",
                "symbol": "600519.SH",
                "start_date": "2026-11-02",
                "end_date": "2026-12-01",
            },
        )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "sample_bundle_missing"


def test_sample_api_exposes_all_six_market_observation_types_and_health(tmp_path):
    app = FastAPI()
    app.include_router(routes.router)
    app.state.pbcio_demo_provider = _provider(tmp_path)
    requests = {
        "stock": ("daily", "stock", "600519.SH", 22),
        "bond": ("yield_curve", "bond", "UST.US", 60),
        "index": ("daily", "index", "000300.SH", 22),
        "fund": ("fund_nav", "fund", "110022.OF", 22),
        "fx": ("series", "fx", "DEXCHUS", 22),
        "commodity": ("series", "commodity", "DCOILWTICO", 22),
    }
    with TestClient(app) as client:
        health = client.get("/api/custom/pbcio/samples/pbcio-demo-2026-12-01-v1/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ready"
        assert sum(item["rows"] for item in health.json()["datasets"]) > 300
        for task_id, (dataset, asset_type, symbol, expected_rows) in requests.items():
            response = client.get(
                f"/api/custom/pbcio/observations/{dataset}",
                params={
                    "data_mode": "sample",
                    "bundle_id": "pbcio-demo-2026-12-01-v1",
                    "asset_type": asset_type,
                    "symbol": symbol,
                    "start_date": "2026-11-02",
                    "end_date": "2026-12-01",
                },
            )
            assert response.status_code == 200, (task_id, response.text)
            payload = response.json()
            assert payload["data_mode"] == "sample"
            assert payload["source"] == "pbcio.demo.bundle"
            assert payload["generation"] is None
            assert payload["snapshot_id"] == "pbcio-demo-2026-12-01-v1"
            assert len(payload["rows"]) == expected_rows


def test_default_observation_mode_keeps_the_published_service_path(monkeypatch):
    calls = []

    def observations(dataset, symbol, **kwargs):
        calls.append((dataset, symbol, kwargs))
        return {"data_mode": "published", "generation": 17, "rows": [{"symbol": symbol}]}

    monkeypatch.setattr(routes, "_service", lambda _request: SimpleNamespace(observations=observations))
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as client:
        response = client.get(
            "/api/custom/pbcio/observations/daily",
            params={"symbol": "600519.SH", "start_date": "2026-11-02", "end_date": "2026-12-01"},
        )

    assert response.status_code == 200
    assert response.json()["generation"] == 17
    assert calls[0][0:2] == ("daily", "600519.SH")


def test_sample_observation_rejects_a_real_source_override(tmp_path):
    app = FastAPI()
    app.include_router(routes.router)
    app.state.pbcio_demo_provider = _provider(tmp_path)
    with TestClient(app) as client:
        response = client.get(
            "/api/custom/pbcio/observations/daily",
            params={
                "data_mode": "sample",
                "bundle_id": "pbcio-demo-2026-12-01-v1",
                "source": "treasury",
                "asset_type": "stock",
                "symbol": "600519.SH",
                "start_date": "2026-11-02",
                "end_date": "2026-12-01",
            },
        )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "sample_source_invalid"


def test_samples_endpoint_reports_a_missing_bundle_without_starting_real_research(tmp_path):
    app = FastAPI()
    app.include_router(routes.router)
    app.state.pbcio_demo_provider = BundledSampleProvider(tmp_path / "missing")
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/custom/pbcio/samples")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "sample_bundle_missing"


def test_default_provider_uses_the_checked_in_bundle_and_exposes_ai_context():
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as client:
        samples = client.get("/api/custom/pbcio/samples")
        manifest = client.get("/api/custom/pbcio/samples/pbcio-demo-2026-12-01-v1")
        assistant = client.get(
            "/api/custom/pbcio/observations/assistant_context",
            params={
                "data_mode": "sample",
                "bundle_id": "pbcio-demo-2026-12-01-v1",
                "asset_type": "assistant",
                "start_date": "2026-12-01",
                "end_date": "2026-12-01",
            },
        )

    assert samples.status_code == 200
    assert manifest.status_code == 200
    assert all(not Path(item["path"]).is_absolute() for item in manifest.json()["datasets"])
    assert assistant.status_code == 200
    assert len(assistant.json()["rows"]) == 6
    assert {
        ref["snapshot_id"]
        for row in assistant.json()["rows"]
        for ref in row["data_refs"]
    } == {"pbcio-demo-2026-12-01-v1"}


def test_catalog_http_request_filters_to_requested_asset_type(tmp_path):
    app = FastAPI()
    app.include_router(routes.router)
    app.state.pbcio_demo_provider = _provider(tmp_path)
    with TestClient(app) as client:
        response = client.get(
            "/api/custom/pbcio/observations/catalog",
            params={
                "data_mode": "sample",
                "bundle_id": "pbcio-demo-2026-12-01-v1",
                "asset_type": "stock",
            },
        )

    assert response.status_code == 200
    assert len(response.json()["rows"]) == 1
    assert response.json()["object"] == {
        "kind": "stock",
        "id": "600519.SH",
        "market": "CN",
        "currency": "CNY",
    }


def test_fixed_object_dataset_rejects_mismatched_asset_type_over_http(tmp_path):
    app = FastAPI()
    app.include_router(routes.router)
    app.state.pbcio_demo_provider = _provider(tmp_path)
    with TestClient(app) as client:
        response = client.get(
            "/api/custom/pbcio/observations/yield_curve",
            params={
                "data_mode": "sample",
                "bundle_id": "pbcio-demo-2026-12-01-v1",
                "asset_type": "stock",
                "symbol": "UST.US",
            },
        )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "sample_asset_type_mismatch"


def test_sample_health_and_observation_expose_redacted_integrity_failure(tmp_path):
    provider = _provider(tmp_path)
    path = tmp_path / "pbcio-demo-2026-12-01-v1" / "stock" / "daily.jsonl"
    path.write_bytes(path.read_bytes().replace(b'"close":', b'"close":0', 1))

    app = FastAPI()
    app.include_router(routes.router)
    app.state.pbcio_demo_provider = provider
    with TestClient(app) as client:
        health = client.get("/api/custom/pbcio/samples/pbcio-demo-2026-12-01-v1/health")
        observation = client.get(
            "/api/custom/pbcio/observations/daily",
            params={
                "data_mode": "sample",
                "bundle_id": "pbcio-demo-2026-12-01-v1",
                "asset_type": "stock",
                "symbol": "600519.SH",
            },
        )

    assert health.status_code == 200
    assert health.json()["status"] == "failed"
    assert health.json()["issues"] == [
        {
            "relative_path": "stock/daily.jsonl",
            "rule": "sha256",
            "dataset": "daily",
            "message": "Dataset 文件哈希不一致",
        }
    ]
    assert observation.status_code == 503
    assert observation.json()["detail"]["code"] == "sample_data_integrity_failed"
    assert observation.json()["detail"]["relative_path"] == "stock/daily.jsonl"
    assert observation.json()["detail"]["rule"] == "sha256"
    assert str(tmp_path) not in health.text
    assert str(tmp_path) not in observation.text
