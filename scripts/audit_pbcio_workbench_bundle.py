"""Check the assembled macOS workbench's runtime dependency boundary."""

from __future__ import annotations

import argparse
import json
import re
from hashlib import file_digest, sha256
from pathlib import Path, PurePosixPath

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


def _audit_tdx_payload(resources: Path, packaged: list[str]) -> dict:
    foreign = sorted({
        name for name in packaged
        if re.search(r"(?:^|/)tdxaidata/lib/[^/]+\.(?:dll|so(?:\.\d+)*)$", name.replace("\\", "/"), re.I)
    })
    if foreign:
        raise ValueError("Mac 工作台含其他平台的通达信原生库：" + "、".join(foreign[:8]))
    return {
        name: _sha256(resources / "tdxaidata" / "lib" / name)
        for name in ("libTdxAiData.dylib", "TdxAiData.ini")
    }


def _verify_notice(bundle: Path, directory: Path, entry: dict[str, str], folder: PurePosixPath) -> None:
    relative = PurePosixPath(entry["path"])
    if not relative.is_relative_to(folder) or ".." in relative.parts:
        raise ValueError("许可路径超出指定目录")
    path = (directory / relative).resolve()
    if not path.is_relative_to(bundle) or _sha256(path) != entry["sha256"]:
        raise ValueError(f"包内许可原文校验失败：{relative}")


def _audit_runtime_notices(bundle: Path, licenses: Path, modules: set[str]) -> dict:
    index_path = licenses / "python-notices.json"
    manifest = json.loads(index_path.read_text(encoding="utf-8"))
    if manifest["schema_version"] != 1 or not manifest["distributions"]:
        raise ValueError("冻结发行包许可清单不完整")

    observed_modules = {
        "count": len(modules),
        "sha256": sha256("\n".join(sorted(modules)).encode()).hexdigest(),
    }
    if observed_modules != manifest["frozen_modules"]:
        raise ValueError("冻结模块与许可清单中的构建记录不一致")

    _verify_notice(bundle, licenses, manifest["python"]["notice"], PurePosixPath("python"))
    count = 1
    for key, component in manifest["distributions"].items():
        if not component["notices"] or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key):
            raise ValueError(f"冻结发行包缺许可原文：{key}")
        for entry in component["notices"]:
            _verify_notice(bundle, licenses, entry, PurePosixPath("distributions") / key)
            count += 1
    return {
        "python_version": manifest["python"]["version"],
        "distribution_count": len(manifest["distributions"]),
        "notice_count": count,
        "frozen_module_count": observed_modules["count"],
        "inventory_sha256": _sha256(index_path),
    }


def _audit_frontend_notices(bundle: Path, directory: Path) -> dict:
    index_path = directory / "frontend-notices.json"
    manifest = json.loads(index_path.read_text(encoding="utf-8"))
    packages = manifest["distributions"]
    if manifest["schema_version"] != 1 or not packages:
        raise ValueError("前端发行包许可清单不完整")
    checked = set()
    count = 0
    for item in packages:
        name, version = item["name"], item["version"]
        if (name, version) in checked or not item["notices"]:
            raise ValueError(f"前端发行包许可清单不完整：{name}@{version}")
        checked.add((name, version))
        for entry in item["notices"]:
            _verify_notice(bundle, directory, entry, PurePosixPath("distributions") / name / version)
            count += 1
    return {
        "distribution_count": len(checked),
        "notice_count": count,
        "inventory_sha256": _sha256(index_path),
    }


def audit(bundle: Path) -> dict:
    from PyInstaller.archive.readers import CArchiveReader

    bundle = bundle.resolve()
    resources = bundle / "Contents" / "Resources"
    binary = bundle / "Contents" / "MacOS" / "PBCIO"
    if not binary.is_file():
        binary = bundle / "Contents" / "MacOS" / "TSP"
    marker = json.loads((resources / "app" / "pbcio-build.json").read_text(encoding="utf-8"))
    if marker.get("product") != "PBCIO" or marker.get("profile") != "workbench":
        raise ValueError("该应用的构建记录与 PBCIO 工作台候选不符")
    compiled = CArchiveReader(str(binary))
    modules = set(compiled.open_embedded_archive("PYZ.pyz").toc)
    names = [*compiled.toc, *modules]
    packaged = [*names, *(path.relative_to(bundle).as_posix() for path in bundle.rglob("*"))]
    unexpected = sorted({name for name in packaged if _is_engine_entry(name)})
    if unexpected:
        raise ValueError("工作台候选含独立引擎文件：" + "、".join(unexpected[:8]))
    sdk = sorted({name for name in packaged if _is_tickflow_sdk_entry(name)})
    if sdk:
        raise ValueError("工作台候选含 TickFlow SDK 文件：" + "、".join(sdk[:8]))
    notices = ("tsp/LICENSE", "pbcio-host-core/LICENSE", "pbcio-host-core/NOTICE")
    notice_hashes = {name: _sha256(resources / "licenses" / name) for name in notices}
    # PyInstaller's own bootstrap helpers are inserted by EXE after Analysis.
    modules.update(name for name, member in compiled.toc.items()
                   if member[-1] in {"m", "M"} and not re.match(r"^pyimod\d+_", name))
    return {
        "version": marker["product_version"], "profile": marker["profile"],
        "commit": marker["commit"], "build_id": marker["build_id"], "binary_sha256": _sha256(binary),
        "engine_entries": [], "tickflow_sdk_entries": [], "notice_sha256": notice_hashes,
        "runtime_notices": _audit_runtime_notices(bundle, resources / "licenses", modules),
        "frontend_notices": _audit_frontend_notices(bundle, resources / "static" / "third-party"),
        "tdx_macos_payload_sha256": _audit_tdx_payload(resources, packaged),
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
