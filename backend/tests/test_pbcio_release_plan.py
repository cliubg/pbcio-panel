import hashlib
import json
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RELEASE = runpy.run_path(str(ROOT / "scripts" / "pbcio_release_plan.py"))


def release_plan(root: Path, version: str, platforms: str, *, publish: bool = False) -> dict:
    (root / "PBCIO_VERSION").write_text(version, encoding="utf-8")
    return RELEASE["plan"](
        root, f"v{version}", platforms, publish=publish,
        repo="cliubg/pbcio-panel", ref="refs/heads/main",
    )


def test_mac_release_uses_the_verified_workbench_even_with_legacy_source_present(tmp_path):
    package = tmp_path / "packages" / "tivelo-backtest"
    package.mkdir(parents=True)
    (package / "LICENSE").write_text("PolyForm Noncommercial", encoding="utf-8")
    spec = tmp_path / "packaging" / "tsp.spec"
    spec.parent.mkdir()
    spec.write_text("tivelo_backtest", encoding="utf-8")

    result = release_plan(tmp_path, "1.0.0", "macos", publish=True)

    assert result["matrix"]["include"][0]["artifact"] == "PBCIO-workbench-macos-arm64-1.0.0.dmg"
    assert result["matrix"]["include"][0]["evidence"] == "PBCIO-workbench-macos-arm64-1.0.0.json"
    assert result["legacy_engines"] is False


def test_legacy_build_verification_does_not_make_it_publishable(tmp_path):
    result = release_plan(tmp_path, "0.1.0-rc.84", "macos,windows,linux")
    assert result["legacy_engines"] is True
    assert [row["platform"] for row in result["matrix"]["include"]] == ["macos", "windows", "linux"]

    with pytest.raises(ValueError, match="许可"):
        release_plan(tmp_path, "1.0.0", "macos,windows", publish=True)
    with pytest.raises(ValueError, match="正式产品版本"):
        release_plan(tmp_path, "0.1.0-rc.84", "macos", publish=True)


@pytest.fixture
def verified_image(tmp_path):
    image = tmp_path / "PBCIO-workbench-macos-arm64-1.0.0.dmg"
    image.write_bytes(b"fixture of the exact verified disk image")
    receipt = {
        "artifact": image.name,
        "version": "1.0.0",
        "commit": "a" * 40,
        "build_id": "b" * 64,
        "profile": "workbench",
        "dmg_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
        "engine_entries": [],
        "tickflow_sdk_entries": [],
        "runtime_smoke": {
            "commit": "a" * 40,
            "build_id": "b" * 64,
            "product_version": "1.0.0",
            "fresh_data_root": True,
            "browser_entry": True,
            "source_catalog_size": 3,
        },
    }
    return image, receipt


def test_public_artifact_needs_its_own_build_and_startup_evidence(verified_image):
    image, receipt = verified_image
    proof = image.with_suffix(".json")
    proof.write_text(json.dumps(receipt), encoding="utf-8")
    verify = RELEASE["verify_macos_artifact"]
    assert verify(image, "1.0.0", "a" * 40) == receipt["dmg_sha256"]

    image.write_bytes(b"uncertified replacement image")
    with pytest.raises(ValueError, match="校验"):
        verify(image, "1.0.0", "a" * 40)


@pytest.mark.parametrize("change", [
    {"commit": "c" * 40},
    {"engine_entries": ["tivelo_data"]},
    {"tickflow_sdk_entries": ["tickflow"]},
    {"profile": "engine-inclusive"},
    {"runtime_smoke": {}},
])
def test_public_artifact_rejects_stale_or_incomplete_evidence(verified_image, change):
    image, receipt = verified_image
    image.with_suffix(".json").write_text(json.dumps({**receipt, **change}), encoding="utf-8")
    with pytest.raises(ValueError, match="验收"):
        RELEASE["verify_macos_artifact"](image, "1.0.0", "a" * 40)
