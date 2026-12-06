import os
import socket
from pathlib import Path

import psutil

from app import pbcio_runtime as runtime


def test_registry_cannot_identify_an_unrelated_or_reused_process(tmp_path):
    current = psutil.Process()
    valid = {"pid": os.getpid(), "process_created_at": current.create_time(), "executable": current.exe(), "data_root_id": runtime.data_identity(tmp_path)}
    assert runtime._matching_process(valid, tmp_path).pid == os.getpid()
    assert runtime._matching_process({**valid, "process_created_at": current.create_time() - 1}, tmp_path) is None
    assert runtime._matching_process({**valid, "executable": "/different/program"}, tmp_path) is None
    assert runtime._matching_process(valid, tmp_path / "other-data") is None


def test_reopening_same_build_reuses_verified_backend_without_spawn(tmp_path, monkeypatch):
    record = {"pid": 10, "build_id": runtime.build_metadata()["build_id"], "port": 3018}
    runtime.write_json(runtime.registry_path(tmp_path), record)
    monkeypatch.setattr(runtime, "_probe", lambda *_: True)
    monkeypatch.setattr(runtime.subprocess, "Popen", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("不应启动第二后台")))
    assert runtime.ensure_backend(tmp_path) == record


def test_runtime_readiness_records_product_and_ownership(tmp_path):
    path = runtime.registry_path(tmp_path)
    runtime.write_json(path, {"pid": os.getpid(), "status": "starting", "owner_id": "private-owner"}, private=True)
    info = runtime.runtime_identity(tmp_path)
    assert info["owner_id"] == "private-owner"
    assert info["upstream_version"] == "0.4.3"
    assert runtime.read_json(path, {})["status"] == "running"
    assert Path(path).stat().st_mode & 0o777 == 0o600


def test_backend_port_is_stable_after_close_and_cannot_share_a_live_listener():
    import pytest

    with runtime.reserve_backend_listener(0) as first:
        port = first.getsockname()[1]
        with pytest.raises(OSError):
            runtime.reserve_backend_listener(port)
    with runtime.reserve_backend_listener(port) as restarted:
        assert restarted.getsockname()[1] == port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as wildcard:
        wildcard.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        wildcard.bind(("0.0.0.0", 0))
        wildcard.listen(1)
        with pytest.raises(OSError):
            runtime.reserve_backend_listener(wildcard.getsockname()[1])
