"""Shared desktop release identity and current distribution boundary."""
from __future__ import annotations

import argparse
import json
import os
import re
from hashlib import file_digest
from pathlib import Path

PRODUCT_REPO = "cliubg/pbcio-panel"
PLATFORMS = {
    "macos": ("macos-26", "PBCIO-workbench-macos-arm64-{version}.dmg", "macos-arm64"),
    "windows": ("windows-latest", "PBCIO-Setup-x64-{version}.exe", "windows"),
    "linux": ("ubuntu-24.04", "PBCIO-linux-x64-{version}.tar.gz", "linux-x64"),
}
VERSION_PATTERN = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-[A-Za-z0-9.-]+)?")


def plan(root: Path, tag: str, platforms: str, *, publish: bool, repo: str, ref: str) -> dict:
    version = (root / "PBCIO_VERSION").read_text(encoding="utf-8").strip()
    if not VERSION_PATTERN.fullmatch(version) or tag != "v" + version:
        raise ValueError(f"版本须与 PBCIO_VERSION 一致，当前应使用 v{version}")
    selected = [name.strip() for name in platforms.split(",") if name.strip()]
    if not selected or len(set(selected)) != len(selected) or any(name not in PLATFORMS for name in selected):
        raise ValueError("请选择一个或多个不同的平台：macos、windows、linux")
    legacy_engines = any(name != "macos" for name in selected)
    if publish:
        if repo != PRODUCT_REPO or ref != "refs/heads/main" or "-" in version:
            raise ValueError("只在 PBCIO 仓库的 main 分支发布正式产品版本")
        if legacy_engines:
            raise ValueError("Windows 和 Linux 的现有兼容构建仍须完成随包引擎的银行用途许可核验")
    matrix = []
    for name in selected:
        runner, pattern, channel = PLATFORMS[name]
        artifact = pattern.format(version=version)
        matrix.append({
            "os": runner, "platform": name, "artifact": artifact, "channel": channel,
            "evidence": Path(artifact).with_suffix(".json").name if name == "macos" else "",
        })
    return {"version": version, "matrix": {"include": matrix}, "legacy_engines": legacy_engines}


def verify_macos_artifact(image: Path, version: str, commit: str) -> str:
    """Bind the signed-image audit and its fresh launch to the uploaded bytes."""
    try:
        receipt = json.loads(image.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"缺少有效的 macOS 验收记录：{image.name}") from exc
    expected = {
        "artifact": image.name, "version": version, "commit": commit, "profile": "workbench",
        "engine_entries": [], "tickflow_sdk_entries": [],
    }
    if not isinstance(receipt, dict) or any(receipt.get(key) != value for key, value in expected.items()):
        raise ValueError(f"macOS 验收记录与正式制品身份或组件范围不一致：{image.name}")

    build_id = receipt.get("build_id")
    smoke = receipt.get("runtime_smoke")
    if (not isinstance(smoke, dict) or not isinstance(build_id, str) or not re.fullmatch(r"[a-f0-9]{64}", build_id)
            or smoke.get("build_id") != build_id or smoke.get("commit") != commit
            or smoke.get("product_version") != version or smoke.get("fresh_data_root") is not True
            or smoke.get("browser_entry") is not True or type(smoke.get("source_catalog_size")) is not int
            or smoke["source_catalog_size"] < 1):
        raise ValueError(f"macOS 验收记录缺少同一构建的首次启动结果：{image.name}")

    with image.open("rb") as stream:
        actual = file_digest(stream, "sha256").hexdigest()
    if actual != receipt.get("dmg_sha256"):
        raise ValueError(f"macOS 安装镜像校验失败：{image.name}")
    return actual


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--platforms", required=True)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    try:
        result = plan(Path(__file__).resolve().parents[1], args.version, args.platforms, publish=args.publish,
                      repo=os.environ.get("GITHUB_REPOSITORY", ""), ref=os.environ.get("GITHUB_REF", ""))
    except ValueError as exc:
        parser.error(str(exc))
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with Path(output).open("a", encoding="utf-8") as target:
            print("ver=" + result["version"], file=target)
            print("matrix=" + json.dumps(result["matrix"], separators=(",", ":")), file=target)
            print("legacy_engines=" + json.dumps(result["legacy_engines"]), file=target)
    else:
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
