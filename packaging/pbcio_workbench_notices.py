"""Collect the original notices for distributions selected by PyInstaller."""

from __future__ import annotations

import json
import re
import sys
import sysconfig
from collections.abc import Iterable
from hashlib import sha256
from importlib import metadata
from pathlib import Path, PurePosixPath


_NOTICE_NAME = re.compile(r"^(?:licen[cs]e|copying|copyright|notice|third[-_. ]?party)(?:$|[-_. ])", re.I)
_NOTICE_SUFFIXES = {"", ".txt", ".md", ".rst", ".html", ".bsd", ".mit", ".apache", ".apache2"}
_GENERATED_DATA = {"app/pbcio-build.json", "base_library.zip"}


def _is_notice(path: metadata.PackagePath) -> bool:
    parts = path.parts
    if not parts or ".." in parts or path.is_absolute():
        return False
    if parts[0].endswith(".dist-info") and parts[1:2] == ("licenses",):
        return True
    return path.suffix.lower() in _NOTICE_SUFFIXES and _NOTICE_NAME.match(path.name) is not None


def collect_runtime_notices(
    tables: Iterable[Iterable[tuple[str, str | None, str]]],
    root: Path,
    workpath: Path,
) -> list[tuple[str, str, str]]:
    """Use source file ownership from installed RECORDs, including native libraries and data."""
    wanted: dict[Path, set[str]] = {}
    modules: set[str] = set()
    for table in tables:
        for target, source, kind in table:
            if kind == "PYMODULE":
                modules.add(target)
            if source and source != "-" and kind not in {"OPTION", "SYMLINK"}:
                wanted.setdefault(Path(source).resolve(), set()).add(target)

    supplemental = root / "packaging" / "third-party-notices"
    sources = json.loads((supplemental / "sources.json").read_text(encoding="utf-8"))
    data: list[tuple[str, str, str]] = []

    def add_notice(path: Path, target: PurePosixPath, origin: str) -> dict[str, str]:
        digest = sha256(path.read_bytes()).hexdigest()
        data.append((str(PurePosixPath("licenses") / target), str(path), "DATA"))
        return {"path": str(target), "sha256": digest, "source": origin}

    distributions: dict[str, dict] = {}
    accounted: set[Path] = set()
    for distribution in metadata.distributions():
        records = {file: file.locate().resolve() for file in distribution.files or ()}
        selected = wanted.keys() & records.values()
        if not selected:
            continue
        accounted.update(selected)
        key = re.sub(r"[-_.]+", "-", distribution.name).lower()
        if key in distributions:
            raise ValueError(f"冻结环境含重复发行包：{distribution.name}")
        destination = PurePosixPath("distributions") / key
        notices = [
            add_notice(path, destination / str(file), str(file))
            for file, path in sorted(records.items())
            if _is_notice(file)
        ]
        if not notices:
            fallback = sources.get(key)
            if not fallback or fallback["version"] != distribution.version:
                raise ValueError(f"冻结发行包缺许可原文：{distribution.name} {distribution.version}")
            path = supplemental / fallback["file"]
            notice = add_notice(path, destination / path.name, fallback["source"])
            if notice["sha256"] != fallback["sha256"]:
                raise ValueError(f"锁定的许可原文校验失败：{distribution.name}")
            notices.append(notice)
        distributions[key] = {
            "name": distribution.name,
            "version": distribution.version,
            "entries": len({target for path in selected for target in wanted[path]}),
            "notices": notices,
        }

    stdlib = Path(sysconfig.get_path("stdlib")).resolve()
    python_library = (Path(sys.base_prefix) / "lib" / (sysconfig.get_config_var("LDLIBRARY") or "")).resolve()
    project_paths = tuple(
        (root / item).resolve()
        for item in (
            "backend/app",
            "frontend/dist",
            "packages/pbcio-host-core/src",
            "packaging/pbcio_demo_bundles",
        )
    )
    project_files = {
        root / "LICENSE", root / "tiers.yaml", root / "frontend" / "package.json",
        root / "packages" / "pbcio-host-core" / "LICENSE", root / "packages" / "pbcio-host-core" / "NOTICE",
    }
    unmatched = []
    for path in wanted.keys() - accounted:
        standard = path.is_relative_to(stdlib) and "site-packages" not in path.relative_to(stdlib).parts
        project = path in project_files or any(path.is_relative_to(base) for base in project_paths)
        generated = path.is_relative_to(workpath) and wanted[path] <= _GENERATED_DATA
        if not (standard or path == python_library or project or generated):
            unmatched.extend(wanted[path])
    if unmatched:
        raise ValueError("冻结文件缺来源记录：" + "、".join(sorted(unmatched)[:10]))

    python_notice = add_notice(stdlib / "LICENSE.txt", PurePosixPath("python/LICENSE.txt"), "CPython 标准库")
    manifest = workpath / "python-notices.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "python": {"version": sys.version.split()[0], "notice": python_notice},
        "distributions": dict(sorted(distributions.items())),
        "frozen_modules": {
            "count": len(modules),
            "sha256": sha256("\n".join(sorted(modules)).encode()).hexdigest(),
        },
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    data.append(("licenses/python-notices.json", str(manifest), "DATA"))
    return data
