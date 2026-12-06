"""Shared desktop release identity and current distribution boundary."""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

PRODUCT_REPO = "cliubg/pbcio-panel"
PLATFORMS = {
    "macos": ("macos-26", "PBCIO-macos-arm64-{version}.dmg", "macos-arm64"),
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
    if publish:
        if repo != PRODUCT_REPO or ref != "refs/heads/main" or "-" in version:
            raise ValueError("只在 PBCIO 仓库的 main 分支发布正式产品版本")
        spec = (root / "packaging/tsp.spec").read_text(encoding="utf-8")
        bundled = []
        for package in sorted((root / "packages").glob("tivelo-*")):
            license_file = package / "LICENSE"
            versioned_module = package.name.replace("-", "_")
            if versioned_module in spec and license_file.is_file() and "PolyForm Noncommercial" in license_file.read_text(encoding="utf-8"):
                bundled.append(package.name)
        if bundled:
            raise ValueError(f"正式银行用途构建仍打包待完成许可核验的组件：{', '.join(bundled)}")
    matrix = []
    for name in selected:
        runner, artifact, channel = PLATFORMS[name]
        matrix.append({"os": runner, "platform": name, "artifact": artifact.format(version=version), "channel": channel})
    return {"version": version, "matrix": {"include": matrix}}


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
    else:
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
