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


def _json_bytes(value, *, pretty: bool = False) -> bytes:
    kwargs = {
        "ensure_ascii": False,
        "sort_keys": True,
        "allow_nan": False,
    }
    if pretty:
        kwargs["indent"] = 2
        text = json.dumps(value, **kwargs) + "\n"
    else:
        kwargs["separators"] = (",", ":")
        text = json.dumps(value, **kwargs) + "\n"
    return text.encode("utf-8")


def _refresh_bundle_hashes(bundle: Path, *, refresh_sizes: bool = True) -> None:
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for dataset in manifest["datasets"]:
        path = bundle / dataset["path"]
        data = path.read_bytes()
        dataset["sha256"] = hashlib.sha256(data).hexdigest()
        if refresh_sizes:
            dataset["size"] = len(data)
    for asset in manifest["assets"]:
        path = bundle / asset["path"]
        data = path.read_bytes()
        asset["sha256"] = hashlib.sha256(data).hexdigest()
        if refresh_sizes:
            asset["size"] = len(data)
    manifest_bytes = _json_bytes(manifest, pretty=True)
    manifest_path.write_bytes(manifest_bytes)
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    (bundle / "manifest.sha256").write_text(f"{manifest_sha}\n", encoding="ascii")
    lines = []
    for path in sorted(bundle.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(bundle).as_posix()
        if relative == "manifest.sha256":
            continue
        lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}\t{relative}")
    bundle_sha = hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()
    index_path = bundle.parent / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["bundles"][0]["manifest_sha256"] = manifest_sha
    index["bundles"][0]["bundle_sha256"] = bundle_sha
    index_path.write_bytes(_json_bytes(index, pretty=True))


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
        provider.manifest()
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


def test_bundle_hash_sorts_complete_hash_tab_path_lines(tmp_path):
    from app.data_providers.pbcio_demo.schema import bundle_sha256

    (tmp_path / "a.txt").write_bytes(b"a")
    (tmp_path / "z.txt").write_bytes(b"z")
    (tmp_path / "manifest.sha256").write_text("ignored\n", encoding="ascii")
    assert bundle_sha256(tmp_path) == "ce0e4d25fbd35298a304e42c584010676ff8bedb44f2e1e456d5265e87b044ff"


def test_committed_bundle_hash_matches_the_regenerated_bundle():
    from app.data_providers.pbcio_demo.schema import bundle_sha256

    bundle = ROOT / "packaging" / "pbcio_demo_bundles" / "pbcio-demo-2026-12-01-v1"
    assert bundle_sha256(bundle) == "d7db7cd7891412834c4a366ef3b9666acd90688faafd100b2050378c78c0a2c7"


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda row: row.__setitem__("close", "not-a-number"), id="wrong-type"),
        pytest.param(lambda row: row.__setitem__("unexpected_field", True), id="unknown-field"),
    ],
)
def test_provider_rejects_rows_that_violate_the_dataset_schema_after_hashes_are_repaired(tmp_path, mutate):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    path = output / "stock" / "daily.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    mutate(rows[0])
    path.write_bytes(b"".join(_json_bytes(row) for row in rows))
    _refresh_bundle_hashes(output)

    provider = BundledSampleProvider(output.parent)
    with pytest.raises(DemoSampleError) as error:
        provider.manifest()
    assert error.value.code == "sample_data_integrity_failed"


def test_provider_health_exposes_a_redacted_failed_receipt_for_schema_errors(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider

    output = _build_bundle(tmp_path)
    path = output / "stock" / "daily.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    rows[0]["close"] = "not-a-number"
    path.write_bytes(b"".join(_json_bytes(row) for row in rows))
    _refresh_bundle_hashes(output)

    provider = BundledSampleProvider(output.parent)
    health = provider.health()

    assert health["status"] == "failed"
    assert health["bundle_id"] == "pbcio-demo-2026-12-01-v1"
    assert health["network_used"] is False
    assert health["credential_used"] is False
    assert health["issues"] == [
        {
            "relative_path": "stock/daily.jsonl",
            "rule": "schema.type",
            "field": "close",
            "dataset": "daily",
            "message": "stock/daily.jsonl 未通过 schema.type",
        }
    ]
    assert str(tmp_path) not in json.dumps(health, ensure_ascii=False)


@pytest.mark.parametrize(
    ("relative_path", "field"),
    [
        pytest.param("fund/fund_managers.jsonl", "end_date", id="manager-end-date"),
        pytest.param("index/index_constituents.jsonl", "effective_date", id="constituent-effective-date"),
    ],
)
def test_provider_rejects_invalid_nullable_dates_after_hashes_are_repaired(
    tmp_path,
    relative_path,
    field,
):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    path = output / relative_path
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    rows[0][field] = "not-a-date"
    path.write_bytes(b"".join(_json_bytes(row) for row in rows))
    _refresh_bundle_hashes(output)

    provider = BundledSampleProvider(output.parent)
    with pytest.raises(DemoSampleError) as error:
        provider.manifest()
    assert error.value.code == "sample_data_integrity_failed"
    assert error.value.details["relative_path"] == relative_path
    assert error.value.details["rule"] == "schema.pattern"
    assert error.value.details["field"] == field


@pytest.mark.parametrize(
    "invalid_date",
    [
        pytest.param("2026-02-30", id="invalid-day"),
        pytest.param("2026-13-99", id="invalid-month-day"),
    ],
)
def test_provider_rejects_nonexistent_calendar_dates_after_hashes_are_repaired(
    tmp_path,
    invalid_date,
):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    path = output / "fund" / "fund_managers.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    rows[0]["announcement_date"] = invalid_date
    path.write_bytes(b"".join(_json_bytes(row) for row in rows))
    _refresh_bundle_hashes(output)

    provider = BundledSampleProvider(output.parent)
    with pytest.raises(DemoSampleError) as error:
        provider.manifest()
    assert error.value.code == "sample_data_integrity_failed"
    assert error.value.details["relative_path"] == "fund/fund_managers.jsonl"
    assert error.value.details["rule"] == "schema.format"
    assert error.value.details["field"] == "announcement_date"


def test_provider_rejects_non_positive_index_pe_after_hashes_are_repaired(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    path = output / "index" / "index_valuation.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    rows[0]["pe"] = -1
    path.write_bytes(b"".join(_json_bytes(row) for row in rows))
    _refresh_bundle_hashes(output)

    provider = BundledSampleProvider(output.parent)
    with pytest.raises(DemoSampleError) as error:
        provider.manifest()
    assert error.value.code == "sample_data_integrity_failed"
    assert error.value.details["relative_path"] == "index/index_valuation.jsonl"
    assert error.value.details["rule"] == "schema.exclusive_minimum"
    assert error.value.details["field"] == "pe"


def test_provider_rejects_non_demo_constituent_symbol_after_hashes_are_repaired(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    path = output / "index" / "index_constituents.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    rows[0]["constituent_symbol"] = "600519.SH"
    path.write_bytes(b"".join(_json_bytes(row) for row in rows))
    _refresh_bundle_hashes(output)

    provider = BundledSampleProvider(output.parent)
    with pytest.raises(DemoSampleError) as error:
        provider.manifest()
    assert error.value.code == "sample_data_integrity_failed"
    assert error.value.details["relative_path"] == "index/index_constituents.jsonl"
    assert error.value.details["rule"] == "schema.pattern"
    assert error.value.details["field"] == "constituent_symbol"


def test_provider_rejects_schema_and_data_tampering_after_all_hashes_are_repaired(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    schema_path = output / "schemas" / "datasets.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    daily_schema = schema["$defs"]["daily_stock"]
    daily_schema["properties"]["close"] = {"type": "string"}
    daily_schema["properties"]["unexpected_field"] = {"type": "boolean"}
    schema_path.write_bytes(_json_bytes(schema, pretty=True))

    data_path = output / "stock" / "daily.jsonl"
    rows = [json.loads(line) for line in data_path.read_text(encoding="utf-8").splitlines()]
    rows[0]["close"] = "not-a-number"
    rows[0]["unexpected_field"] = True
    data_path.write_bytes(b"".join(_json_bytes(row) for row in rows))
    _refresh_bundle_hashes(output)

    provider = BundledSampleProvider(output.parent)
    with pytest.raises(DemoSampleError) as error:
        provider.manifest()
    assert error.value.code == "sample_data_integrity_failed"
    assert error.value.details == {
        "relative_path": "schemas/datasets.schema.json",
        "rule": "schema.frozen",
    }


def test_provider_rejects_dataset_file_size_mismatch_after_other_hashes_are_repaired(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    manifest_path = output / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    daily = next(item for item in manifest["datasets"] if item["key"] == "daily:stock:600519.SH")
    daily["size"] += 1
    manifest_path.write_bytes(_json_bytes(manifest, pretty=True))
    _refresh_bundle_hashes(output, refresh_sizes=False)

    provider = BundledSampleProvider(output.parent)
    with pytest.raises(DemoSampleError) as error:
        provider.manifest()
    assert error.value.code == "sample_data_integrity_failed"
    assert error.value.details == {
        "relative_path": "stock/daily.jsonl",
        "rule": "file.size",
        "dataset": "daily",
    }


def test_provider_filters_catalog_by_asset_type(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider

    output = _build_bundle(tmp_path)
    provider = BundledSampleProvider(output.parent)

    result = provider.fetch("catalog", {"asset_type": "stock"})

    assert len(result["rows"]) == 1
    assert result["rows"][0]["asset_type"] == "stock"
    assert result["object"]["kind"] == "stock"
    assert result["object"]["id"] == "600519.SH"


def test_provider_rejects_asset_type_mismatch_for_fixed_object_dataset(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    provider = BundledSampleProvider(output.parent)

    with pytest.raises(DemoSampleError) as error:
        provider.fetch("yield_curve", {"asset_type": "stock", "symbol": "UST.US"})
    assert error.value.code == "sample_asset_type_mismatch"


def test_provider_rejects_active_bundle_directory_symlink(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    outside = tmp_path / "outside-bundle"
    output.rename(outside)
    output.symlink_to(outside, target_is_directory=True)

    provider = BundledSampleProvider(tmp_path)
    with pytest.raises(DemoSampleError) as error:
        provider.manifest()
    assert error.value.code == "sample_data_integrity_failed"
    assert error.value.details == {
        "relative_path": "pbcio-demo-2026-12-01-v1",
        "rule": "symlink",
    }


def test_provider_rejects_internal_resource_symlink(tmp_path):
    from app.data_providers.pbcio_demo.provider import BundledSampleProvider
    from app.data_providers.pbcio_demo.schema import DemoSampleError

    output = _build_bundle(tmp_path)
    outside = tmp_path / "outside-daily.jsonl"
    original = output / "stock" / "daily.jsonl"
    original.rename(outside)
    original.symlink_to(outside)

    provider = BundledSampleProvider(tmp_path)
    with pytest.raises(DemoSampleError) as error:
        provider.manifest()
    assert error.value.code == "sample_data_integrity_failed"
    assert error.value.details == {
        "relative_path": "stock/daily.jsonl",
        "rule": "symlink",
    }
