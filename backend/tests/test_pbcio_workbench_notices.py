"""Check that runtime notice collection follows the frozen files and preserves bytes."""

import json
import runpy
import shutil
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
COLLECT = runpy.run_path(str(ROOT / "packaging/pbcio_workbench_notices.py"))["collect_runtime_notices"]
AUDIT_FUNCTIONS = runpy.run_path(str(ROOT / "scripts/audit_pbcio_workbench_bundle.py"))
AUDIT_RUNTIME = AUDIT_FUNCTIONS["_audit_runtime_notices"]
AUDIT_FRONTEND = AUDIT_FUNCTIONS["_audit_frontend_notices"]


@pytest.fixture
def notice_fixture(tmp_path, monkeypatch):
    package = tmp_path / "site" / "sample"
    package.mkdir(parents=True)
    (package / "client.py").write_text("value = 42\n", encoding="utf-8")
    dist = package.parent / "sample-1.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text("Name: sample\nVersion: 1.0\n", encoding="utf-8")
    records = dist / "RECORD"
    records.write_text("sample/client.py,,\n", encoding="utf-8")
    metadata = COLLECT.__globals__["metadata"]
    installed = list(metadata.distributions(path=[str(package.parent)]))
    assert len(installed) == 1
    monkeypatch.setattr(metadata, "distributions", lambda: iter(installed))
    stdlib = tmp_path / "stdlib"
    stdlib.mkdir()
    (stdlib / "LICENSE.txt").write_bytes(b"Python license\n")
    sysconfig = SimpleNamespace(get_path=lambda _: str(stdlib), get_config_var=lambda _: None)
    monkeypatch.setitem(COLLECT.__globals__, "sysconfig", sysconfig)
    workpath = tmp_path / "work"
    workpath.mkdir()
    supplemental = tmp_path / "checkout" / "packaging" / "third-party-notices"
    supplemental.mkdir(parents=True)
    (supplemental / "sources.json").write_text("{}", encoding="utf-8")
    tables = [[("sample.client", str(package / "client.py"), "PYMODULE")]]
    return supplemental.parents[1], workpath, tables, records


def test_collect_uses_wheel_notice_and_audit_rejects_tampering(notice_fixture):
    root, workpath, tables, records = notice_fixture
    original = records.parent / "licenses" / "LICENSE.txt"
    original.parent.mkdir()
    original.write_bytes(b"Original\r\ncopyright\n")
    with records.open("a", encoding="utf-8") as stream:
        stream.write("sample-1.0.dist-info/licenses/LICENSE.txt,,\n")

    bundle = workpath / "test.app"
    for destination, source, kind in COLLECT(tables, root, workpath):
        assert kind == "DATA"
        copied = bundle / destination
        copied.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, copied)
    licenses = bundle / "licenses"
    index = json.loads((licenses / "python-notices.json").read_text(encoding="utf-8"))
    item = index["distributions"]["sample"]["notices"][0]
    copied = licenses / item["path"]
    assert copied.read_bytes() == original.read_bytes()
    assert AUDIT_RUNTIME(bundle, licenses, {"sample.client"})["notice_count"] == 2

    with pytest.raises(ValueError, match="冻结模块"):
        AUDIT_RUNTIME(bundle, licenses, {"sample.client", "another_module"})
    copied.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="许可原文校验失败"):
        AUDIT_RUNTIME(bundle, licenses, {"sample.client"})


def test_collect_reports_wheel_without_notice_or_matching_source(notice_fixture):
    root, workpath, tables, _ = notice_fixture
    with pytest.raises(ValueError, match=r"缺许可原文：sample 1\.0"):
        COLLECT(tables, root, workpath)

    fallback = root / "packaging" / "third-party-notices" / "sources.json"
    fallback.write_text(json.dumps({"sample": {"version": "0.9"}}), encoding="utf-8")
    with pytest.raises(ValueError, match=r"缺许可原文：sample 1\.0"):
        COLLECT(tables, root, workpath)

    text = fallback.with_name("sample-LICENSE.txt")
    text.write_bytes(b"Matching upstream notice")
    fallback.write_text(json.dumps({
        "sample": {
            "version": "1.0",
            "file": text.name,
            "source": "https://example.test/v1.0/LICENSE.txt",
            "sha256": sha256(text.read_bytes()).hexdigest(),
        },
    }), encoding="utf-8")
    assert any(source == str(text) for _, source, _ in COLLECT(tables, root, workpath))
    text.write_bytes(b"Replaced notice")
    with pytest.raises(ValueError, match="锁定的许可原文校验失败"):
        COLLECT(tables, root, workpath)


def test_collect_reports_file_without_an_owner(notice_fixture):
    root, workpath, _, _ = notice_fixture
    unowned = workpath.parent / "external" / "library.dylib"
    with pytest.raises(ValueError, match=r"缺来源记录：library\.dylib"):
        COLLECT([[("library.dylib", str(unowned), "BINARY")]], root, workpath)


def test_frontend_audit_checks_scoped_distribution_originals(tmp_path):
    directory = tmp_path / "static" / "third-party"
    relative = "distributions/@example/library/3.4.5/LICENSE"
    notice = directory / relative
    notice.parent.mkdir(parents=True)
    notice.write_bytes(b"Original frontend license")
    (directory / "frontend-notices.json").write_text(json.dumps({
        "schema_version": 1,
        "distributions": [{"name": "@example/library", "version": "3.4.5", "notices": [{
            "path": relative, "sha256": sha256(notice.read_bytes()).hexdigest(), "source": "LICENSE",
        }]}],
    }), encoding="utf-8")

    assert AUDIT_FRONTEND(tmp_path, directory)["distribution_count"] == 1
    notice.write_bytes(b"Replaced notice")
    with pytest.raises(ValueError, match="许可原文校验失败"):
        AUDIT_FRONTEND(tmp_path, directory)


def test_macos_payload_checks_tdx_library_and_rejects_other_platforms(tmp_path):
    audit = AUDIT_FUNCTIONS["_audit_tdx_payload"]
    directory = tmp_path / "tdxaidata" / "lib"
    directory.mkdir(parents=True)
    library = directory / "libTdxAiData.dylib"
    template = directory / "TdxAiData.ini"
    library.write_bytes(b"macOS native library")
    template.write_bytes(b"[Token]\ntoken=\n")
    packaged = ["tdxaidata/lib/libTdxAiData.dylib", "tdxaidata/lib/TdxAiData.ini", "example.so"]
    assert audit(tmp_path, packaged) == {
        library.name: sha256(library.read_bytes()).hexdigest(),
        template.name: sha256(template.read_bytes()).hexdigest(),
    }
    for foreign in ("libTdxAiData.so", "TdxAiData.dll", "msvcr100.dll"):
        with pytest.raises(ValueError, match="其他平台"):
            audit(tmp_path, [*packaged, "Contents/Resources/tdxaidata/lib/" + foreign])
