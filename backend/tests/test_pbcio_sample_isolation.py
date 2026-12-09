from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.custom.pbcio import routes
from app.data_providers.pbcio_demo.provider import BundledSampleProvider

ROOT = Path(__file__).resolve().parents[2]
BUILD_SCRIPT = ROOT / "scripts" / "build_pbcio_demo_bundle.py"


def _fingerprint(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_sample_requests_do_not_modify_real_data_or_credentials(tmp_path):
    bundle_parent = tmp_path / "bundle-root"
    bundle_parent.mkdir()
    output = bundle_parent / "pbcio-demo-2026-12-01-v1"
    subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--output", str(output)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    data_dir = tmp_path / "data"
    (data_dir / "pbcio" / "source_health").mkdir(parents=True)
    (data_dir / "pbcio" / "source_health" / "treasury.json").write_text('{"kept":true}\n', encoding="utf-8")
    (data_dir / "user_data" / "pbcio").mkdir(parents=True)
    (data_dir / "user_data" / "pbcio" / "research.json").write_text('{"kept":"route"}\n', encoding="utf-8")
    (data_dir / "user_data").mkdir(exist_ok=True)
    (data_dir / "user_data" / "secrets.json").write_text('{"kept":"credential"}\n', encoding="utf-8")
    before = _fingerprint(data_dir)

    app = FastAPI()
    app.include_router(routes.router)
    app.state.pbcio_demo_provider = BundledSampleProvider(bundle_parent)
    app.state.repo = type("Repo", (), {"store": type("Store", (), {"data_dir": data_dir})()})()
    with TestClient(app) as client:
        response = client.get(
            "/api/custom/pbcio/observations/fund_nav",
            params={
                "data_mode": "sample",
                "bundle_id": "pbcio-demo-2026-12-01-v1",
                "asset_type": "fund",
                "symbol": "110022.OF",
                "start_date": "2026-11-02",
                "end_date": "2026-12-01",
            },
        )

    assert response.status_code == 200
    assert _fingerprint(data_dir) == before
