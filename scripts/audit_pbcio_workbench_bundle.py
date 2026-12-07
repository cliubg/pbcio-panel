"""Check the assembled macOS workbench's runtime dependency boundary."""

from __future__ import annotations

import argparse
import json
import re
from hashlib import file_digest
from pathlib import Path

_ENGINE_MODULES = (
    "tivelo_backtest", "tivelo_contracts", "tivelo_data", "tivelo_extensions", "tivelo_market_cn",
)


def _is_engine_entry(name: str) -> bool:
    for part in re.split(r"[./\\]", name.lower().replace("-", "_")):
        if part == "tivelo_release" or any(part == engine or part.startswith(engine + "_") for engine in _ENGINE_MODULES):
            return True
    return False


def _is_tickflow_sdk_entry(name: str) -> bool:
    parts = re.split(r"[/\\]", name.lower())
    if parts[0] == "tickflow" or parts[0].startswith("tickflow."):
        return True
    return any(
        re.fullmatch(r"tickflow-[0-9].*\.(dist-info|whl)", part)
        or (part == "tickflow" and index > 0 and parts[index - 1] != "app")
        for index, part in enumerate(parts)
    )


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def audit(bundle: Path) -> dict:
    from PyInstaller.archive.readers import CArchiveReader

    resources = bundle / "Contents" / "Resources"
    binary = bundle / "Contents" / "MacOS" / "TSP"
    marker = json.loads((resources / "app" / "pbcio-build.json").read_text(encoding="utf-8"))
    if marker.get("product") != "PBCIO" or marker.get("profile") != "workbench":
        raise ValueError("该应用的构建记录与 PBCIO 工作台候选不符")
    compiled = CArchiveReader(str(binary))
    names = [*compiled.toc, *compiled.open_embedded_archive("PYZ.pyz").toc]
    packaged = [*names, *(path.relative_to(bundle).as_posix() for path in bundle.rglob("*"))]
    unexpected = sorted({name for name in packaged if _is_engine_entry(name)})
    if unexpected:
        raise ValueError("工作台候选含独立引擎文件：" + "、".join(unexpected[:8]))
    sdk = sorted({name for name in packaged if _is_tickflow_sdk_entry(name)})
    if sdk:
        raise ValueError("工作台候选含 TickFlow SDK 文件：" + "、".join(sdk[:8]))
    notices = ("tsp/LICENSE", "pbcio-host-core/LICENSE", "pbcio-host-core/NOTICE")
    notice_hashes = {name: _sha256(resources / "licenses" / name) for name in notices}
    return {
        "version": marker["product_version"], "profile": marker["profile"],
        "commit": marker["commit"], "build_id": marker["build_id"], "binary_sha256": _sha256(binary),
        "engine_entries": [], "tickflow_sdk_entries": [], "notice_sha256": notice_hashes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    try:
        report = audit(args.bundle)
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
