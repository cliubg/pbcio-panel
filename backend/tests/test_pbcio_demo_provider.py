from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = ROOT / "scripts" / "build_pbcio_demo_bundle.py"
VALIDATE_SCRIPT = ROOT / "scripts" / "validate_pbcio_demo_bundle.py"


def _build_bundle(tmp_path: Path) -> Path:
    output = tmp_path / "pbcio-demo-2026-12-01-v1"
    subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--output", str(output)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return output


def test_bundle_builder_is_deterministic_and_matches_the_fixed_contract(tmp_path):
    output = _build_bundle(tmp_path)
    subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--output", str(output), "--check"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [sys.executable, str(VALIDATE_SCRIPT), str(output)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )

    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    datasets = {item["key"]: item for item in manifest["datasets"]}
    assert manifest["bundle_id"] == "pbcio-demo-2026-12-01-v1"
    assert manifest["as_of"] == "2026-12-01"
    assert manifest["requested_window"] == {"start": "2026-11-02", "end": "2026-12-01"}
    assert manifest["read_only"] is True
    assert manifest["network_required"] is False
    assert manifest["credential_required"] is False
    assert {item["row_count"] for item in datasets.values()} == {
        1,
        2,
        6,
        10,
        22,
        60,
        300,
    }
    assert {key: item["row_count"] for key, item in datasets.items()} == {
        "catalog": 6,
        "daily:stock:600519.SH": 22,
        "company_profiles:stock:600519.SH": 1,
        "financials:stock:600519.SH": 6,
        "filings:stock:600519.SH": 1,
        "yield_curve:bond:UST.US": 60,
        "daily:index:000300.SH": 22,
        "index_valuation:index:000300.SH": 22,
        "index_constituents:index:000300.SH": 300,
        "fund_classifications:fund:110022.OF": 1,
        "fund_profiles:fund:110022.OF": 1,
        "fund_managers:fund:110022.OF": 2,
        "fund_nav:fund:110022.OF": 22,
        "fund_holdings:fund:110022.OF": 10,
        "fund_assets:fund:110022.OF": 1,
        "series:fx:DEXCHUS": 22,
        "series:commodity:DCOILWTICO": 22,
        "assistant_context": 6,
    }


def test_provider_reads_a_validated_bundle_and_returns_copied_rows(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider

    output = _build_bundle(tmp_path)
    provider = BundledSampleProvider(output.parent)

    assert provider.manifest()["bundle_id"] == "pbcio-demo-2026-12-01-v1"
    assert [item["task_id"] for item in provider.tasks()] == [
        "stock",
        "bond",
        "index",
        "fund",
        "fx_commodity",
        "ai",
    ]
    assert provider.health()["status"] == "ready"

    first = provider.fetch("daily", {
        "asset_type": "stock",
        "symbol": "600519.SH",
        "start_date": "2026-11-02",
        "end_date": "2026-12-01",
    })
    assert first["data_mode"] == "sample"
    assert first["snapshot_id"] == "pbcio-demo-2026-12-01-v1"
    assert first["generation"] is None
    assert len(first["rows"]) == 22

    first["rows"][0]["close"] = 0
    second = provider.fetch("daily", {
        "asset_type": "stock",
        "symbol": "600519.SH",
        "start_date": "2026-11-02",
        "end_date": "2026-12-01",
    })
    assert second["rows"][0]["close"] > 0


def test_provider_rejects_a_tampered_dataset_file(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    path = output / "stock" / "daily.jsonl"
    path.write_bytes(path.read_bytes().replace(b'"close":', b'"close":0', 1))
    provider = BundledSampleProvider(output.parent)

    with pytest.raises(DemoSampleError) as error:
        provider.health()
    assert error.value.code == "sample_data_integrity_failed"


def test_provider_rejects_an_index_path_outside_the_bundle_root(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    index_path = output.parent / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["bundles"][0]["path"] = "../pbcio-demo-2026-12-01-v1"
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    provider = BundledSampleProvider(output.parent)

    with pytest.raises(DemoSampleError) as error:
        provider.manifest()
    assert error.value.code == "sample_data_integrity_failed"


def test_provider_rejects_an_incompatible_fixture_schema(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    manifest_path = output / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["provider_api_version"] = 2
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    manifest_path.write_bytes(manifest_bytes)
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    (output / "manifest.sha256").write_text(f"{manifest_sha}\n", encoding="ascii")
    index_path = output.parent / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["bundles"][0]["manifest_sha256"] = manifest_sha
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    provider = BundledSampleProvider(output.parent)

    with pytest.raises(DemoSampleError) as error:
        provider.manifest()
    assert error.value.code == "unsupported_sample_schema"


def test_provider_window_and_object_errors_are_structured(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    provider = BundledSampleProvider(output.parent)

    with pytest.raises(DemoSampleError) as window_error:
        provider.fetch("daily", {
            "asset_type": "stock",
            "symbol": "600519.SH",
            "start_date": "2026-10-01",
            "end_date": "2026-12-01",
        })
    assert window_error.value.code == "sample_window_outside_bundle"

    with pytest.raises(DemoSampleError) as object_error:
        provider.fetch("daily", {
            "asset_type": "stock",
            "symbol": "UNKNOWN.SH",
            "start_date": "2026-11-02",
            "end_date": "2026-12-01",
        })
    assert object_error.value.code == "sample_object_not_found"


def test_provider_fetch_never_opens_a_network_connection(tmp_path, monkeypatch):
    import socket

    from app.data_providers.pbcio_demo.provider import BundledSampleProvider

    output = _build_bundle(tmp_path)
    provider = BundledSampleProvider(output.parent)

    def fail_connect(*_args, **_kwargs):
        raise AssertionError("sample provider attempted network access")

    monkeypatch.setattr(socket.socket, "connect", fail_connect)
    result = provider.fetch("series", {
        "asset_type": "fx",
        "symbol": "DEXCHUS",
        "start_date": "2026-11-02",
        "end_date": "2026-12-01",
    })
    assert len(result["rows"]) == 22


def test_provider_serves_undated_profiles_when_page_filters_are_present(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider

    output = _build_bundle(tmp_path)
    provider = BundledSampleProvider(output.parent)

    result = provider.fetch("company_profiles", {
        "asset_type": "stock",
        "symbol": "600519.SH",
        "start_date": "2026-11-02",
        "end_date": "2026-12-01",
    })

    assert len(result["rows"]) == 1


def test_provider_deep_copies_nested_assistant_context_rows(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider

    output = _build_bundle(tmp_path)
    provider = BundledSampleProvider(output.parent)

    first = provider.fetch("assistant_context", {"asset_type": "assistant"})
    first["rows"][0]["data_refs"].clear()
    second = provider.fetch("assistant_context", {"asset_type": "assistant"})

    assert second["rows"][0]["data_refs"]
