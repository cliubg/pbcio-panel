"""Build the macOS workbench candidate and a signed-bundle verification record."""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def build(output: Path) -> tuple[Path, Path]:
    if sys.platform != "darwin":
        raise ValueError("macOS 安装镜像需在 macOS 构建")
    output.mkdir(parents=True, exist_ok=True)
    version_path = ROOT / "PBCIO_VERSION"
    version = version_path.read_text(encoding="utf-8").strip()
    artifact = output / f"PBCIO-workbench-macos-{platform.machine()}-{version}.dmg"
    evidence = artifact.with_suffix(".json")
    if artifact.exists() or evidence.exists():
        raise FileExistsError(f"目标目录已有当前版本产物：{artifact.name}")

    front = ROOT / "frontend"
    subprocess.run(["pnpm", "install", "--frozen-lockfile"], cwd=front, check=True)
    subprocess.run(["pnpm", "build"], cwd=front, check=True)
    backend = ROOT / "backend"
    with TemporaryDirectory(prefix=".pbcio-build-", dir=output) as scratch:
        stage = Path(scratch)
        env_dir = stage / "python"
        build_env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(env_dir), "PBCIO_BUILD_PROFILE": "workbench"}
        subprocess.run(
            ["uv", "sync", "--frozen", "--python", "3.12", "--no-default-groups", "--extra", "desktop",
             "--extra", "packager"],
            cwd=backend, env=build_env, check=True,
        )
        python = str(env_dir / "bin" / "python")
        dist = stage / "dist"
        subprocess.run(
            [python, "-m", "PyInstaller", str(ROOT / "packaging" / "tsp.spec"),
             "--distpath", str(dist), "--workpath", str(stage / "work"), "--noconfirm"],
            cwd=backend, env=build_env, check=True,
        )
        payload = stage / "payload"
        payload.mkdir()
        bundle = payload / "TSP.app"
        (dist / bundle.name).rename(bundle)
        (payload / "Applications").symlink_to("/Applications")
        resources = bundle / "Contents" / "Resources"
        subprocess.run(
            [python, str(ROOT / "scripts" / "generate_manifest.py"), "--root", str(resources),
             "--output", str(resources / "app" / "upgrade_manifest.json"), "--version-file", str(version_path)],
            check=True,
        )
        subprocess.run(["codesign", "--force", "--sign", "-", str(bundle)], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)
        observed = subprocess.check_output(
            [python, str(ROOT / "scripts" / "audit_pbcio_workbench_bundle.py"), str(bundle)], text=True,
        )
        report = json.loads(observed)
        candidate = stage / artifact.name
        subprocess.run(
            ["hdiutil", "create", "-fs", "HFS+", "-format", "UDZO", "-volname", "PBCIO",
             "-srcfolder", str(payload), str(candidate)],
            check=True,
        )
        subprocess.run(["hdiutil", "verify", str(candidate)], check=True)
        with candidate.open("rb") as stream:
            report.update(artifact=artifact.name, dmg_sha256=file_digest(stream, "sha256").hexdigest())
        stage_report = stage / evidence.name
        stage_report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.link(candidate, artifact)
        os.link(stage_report, evidence)
    return artifact, evidence


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        artifact, evidence = build(args.output.expanduser().resolve())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"构建未完成：{exc}\n")
    print(artifact)
    print(evidence)


if __name__ == "__main__":
    main()
