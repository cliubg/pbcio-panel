"""Build the macOS workbench candidate and a signed-bundle verification record."""

from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import subprocess
import sys
import time
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]


def verify_fresh_launch(executable: Path, scratch: Path, report: dict) -> dict:
    """Start the assembled backend with its own empty settings and data."""
    data_dir = scratch / "first-launch"
    launch = data_dir / "user_data" / "pbcio" / "launch.json"
    launch.parent.mkdir(parents=True)
    env_file = scratch / "empty.env"
    env_file.touch()
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    launch.write_text(json.dumps({"port": port}), encoding="utf-8")
    environment = {
        key: value for key, value in os.environ.items()
        if key in {"PATH", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE"}
    }
    environment.update(DATA_DIR=str(data_dir), TICKFLOW_ENV_FILE=str(env_file), PBCIO_SERVER="1")
    base_url = f"http://127.0.0.1:{port}"
    opener = build_opener(ProxyHandler({}))
    with (scratch / "first-launch.log").open("wb") as log:
        backend = subprocess.Popen(
            [str(executable)], env=environment, cwd=scratch,
            stdin=subprocess.DEVNULL, stdout=log, stderr=log,
        )
        try:
            deadline = time.monotonic() + 75
            while backend.poll() is None and time.monotonic() < deadline:
                try:
                    with opener.open(base_url + "/api/custom/pbcio/runtime", timeout=2) as response:
                        runtime = json.load(response)
                    break
                except OSError:
                    time.sleep(0.25)
            else:
                raise ValueError("签名镜像的空目录后台启动失败")
            identity = {
                "pid": backend.pid, "product": "PBCIO", "profile": "workbench",
                "product_version": report["version"], "commit": report["commit"], "build_id": report["build_id"],
                "data_root_id": sha256(str(data_dir.resolve()).encode()).hexdigest(),
            }
            if any(runtime.get(key) != value for key, value in identity.items()):
                raise ValueError("签名镜像的运行身份与构建记录不一致")

            with opener.open(base_url + "/", timeout=3) as response:
                if b"<title>PBCIO" not in response.read():
                    raise ValueError("签名镜像未提供 PBCIO 浏览器入口")
            with opener.open(base_url + "/api/settings/data-sources", timeout=3) as response:
                catalog = json.load(response)
            sources = catalog.get("managed", [])
            if not sources or catalog.get("errors"):
                raise ValueError("签名镜像未能从空目录注册原设置入口的数据源")
        finally:
            if backend.poll() is None:
                backend.terminate()
            try:
                backend.wait(timeout=20)
            except subprocess.TimeoutExpired:
                backend.kill()
                backend.wait(timeout=5)
                raise ValueError("首次启动检查的隔离后台未正常停止") from None
    return {
        "product_version": runtime["product_version"], "commit": runtime["commit"], "build_id": runtime["build_id"],
        "fresh_data_root": True, "browser_entry": True, "source_catalog_size": len(sources),
    }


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
        bundle = payload / "PBCIO.app"
        (dist / bundle.name).rename(bundle)
        (payload / "Applications").symlink_to("/Applications")
        resources = bundle / "Contents" / "Resources"
        subprocess.run(
            [python, str(ROOT / "scripts" / "generate_manifest.py"), "--root", str(resources),
             "--output", str(resources / "app" / "upgrade_manifest.json"), "--version-file", str(version_path)],
            check=True,
        )
        subprocess.run(["codesign", "--force", "--sign", "-", str(bundle)], check=True)
        candidate = stage / artifact.name
        subprocess.run(
            ["hdiutil", "create", "-fs", "HFS+", "-format", "UDZO", "-volname", "PBCIO",
             "-srcfolder", str(payload), str(candidate)],
            check=True,
        )
        subprocess.run(["hdiutil", "verify", str(candidate)], check=True)
        mount = stage / "installed-image"
        mount.mkdir()
        subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mount), str(candidate)], check=True)
        try:
            installed = mount / bundle.name
            if not (mount / "Applications").is_symlink():
                raise ValueError("安装镜像缺少 Applications 入口")
            manifest_path = installed / "Contents" / "Resources" / "app" / "upgrade_manifest.json"
            if json.loads(manifest_path.read_text(encoding="utf-8")).get("version") != version:
                raise ValueError("安装镜像的升级清单版本不一致")
            subprocess.run(["codesign", "--verify", "--deep", "--strict", str(installed)], check=True)
            observed = subprocess.check_output(
                [python, str(ROOT / "scripts" / "audit_pbcio_workbench_bundle.py"), str(installed)], text=True,
            )
            report = json.loads(observed)
            report["runtime_smoke"] = verify_fresh_launch(installed / "Contents" / "MacOS" / "PBCIO", stage, report)
        finally:
            subprocess.run(["hdiutil", "detach", str(mount)], check=True)
        with candidate.open("rb") as stream:
            report.update(artifact=artifact.name, dmg_sha256=file_digest(stream, "sha256").hexdigest())
        stage_report = stage / evidence.name
        stage_report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.link(candidate, artifact)
        try:
            os.link(stage_report, evidence)
        except OSError:
            artifact.unlink()
            raise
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
