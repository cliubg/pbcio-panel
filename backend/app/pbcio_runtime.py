"""One persistent local backend shared by the desktop window and browsers."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from functools import lru_cache
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

import psutil

from app.custom.pbcio.store import read_json, write_json
from app.services.mining_process_lock import MiningProcessLock

PRODUCT_VERSION = "0.1.0-rc.1"


@lru_cache(maxsize=1)
def build_metadata() -> dict:
    resource = Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent))
    marker = resource / "app" / "pbcio-build.json"
    version_file = Path(__file__).resolve().parents[2] / "PBCIO_VERSION"
    source_version = version_file.read_text(encoding="utf-8").strip() if not getattr(sys, "frozen", False) and version_file.is_file() else PRODUCT_VERSION
    return {
        "product": "PBCIO", "product_version": source_version,
        "upstream_version": "0.4.3", "build_id": "source-development",
        **read_json(marker, {}),
    }


def persistent_build() -> bool:
    resource = Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent))
    return os.environ.get("PBCIO_PERSISTENT") == "1" or (resource / "app" / "pbcio-build.json").is_file()


def data_identity(data_dir: Path) -> str:
    return hashlib.sha256(str(Path(data_dir).resolve()).encode()).hexdigest()


def registry_path(data_dir: Path) -> Path:
    return Path(data_dir) / "user_data" / "pbcio" / "backend.json"


def runtime_identity(data_dir: Path) -> dict:
    record = read_json(registry_path(data_dir), {})
    if record.get("pid") == os.getpid() and record.get("status") == "starting":
        record["status"] = "running"
        write_json(registry_path(data_dir), record, private=True)
    return {
        **build_metadata(), "pid": os.getpid(), "data_root_id": data_identity(data_dir),
        "status": "running",
        "owner_id": record.get("owner_id") if record.get("pid") == os.getpid() else f"process-{os.getpid()}",
    }


def _matching_process(record: dict, data_dir: Path) -> psutil.Process | None:
    if record.get("data_root_id") != data_identity(data_dir):
        return None
    try:
        process = psutil.Process(int(record["pid"]))
        if abs(process.create_time() - float(record["process_created_at"])) > 0.01:
            return None
        if str(Path(process.exe()).resolve()) != str(Path(record["executable"]).resolve()):
            return None
        return process
    except (psutil.Error, ValueError, TypeError, KeyError):
        return None


def _probe(record: dict, data_dir: Path) -> bool:
    if _matching_process(record, data_dir) is None:
        return False
    try:
        port = int(record["port"])
        if not 1024 <= port <= 65535:
            return False
        opener = build_opener(ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/api/custom/pbcio/runtime", timeout=2) as response:
            actual = json.load(response)
        return (
            actual.get("owner_id") == record.get("owner_id")
            and actual.get("data_root_id") == data_identity(data_dir)
            and actual.get("pid") == record.get("pid")
        )
    except (OSError, URLError, ValueError, KeyError):
        return False


def ensure_backend(data_dir: Path, *, timeout: float = 90) -> dict:
    path = registry_path(data_dir)
    existing = read_json(path, {})
    if _probe(existing, data_dir):
        if existing.get("build_id") == build_metadata()["build_id"]:
            return existing
        process = _matching_process(existing, data_dir)
        if process is None:
            raise RuntimeError("无法核实上个后台进程，保留现有运行状态")
        process.terminate()
        try:
            process.wait(timeout=30)
        except psutil.TimeoutExpired as exc:
            raise RuntimeError("上个后台尚未正常退出，请查看运行状态") from exc
    logs = Path(data_dir) / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    environment = {**os.environ, "PBCIO_SERVER": "1", "DATA_DIR": str(data_dir)}
    command = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "app.desktop"]
    with (logs / "pbcio-backend.log").open("ab") as output:
        child = subprocess.Popen(
            command, env=environment, stdin=subprocess.DEVNULL, stdout=output, stderr=output,
            start_new_session=os.name != "nt",
        )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError("本地后台启动失败，请查看 logs/pbcio-backend.log")
        record = read_json(path, {})
        if record.get("pid") == child.pid and _probe(record, data_dir):
            return record
        time.sleep(0.2)
    child.terminate()
    raise RuntimeError("本地后台启动超时，已保留日志和原数据")


def serve_backend(data_dir: Path) -> int:
    import uvicorn

    from app.desktop_engines.workspace_paths import logical_root
    from app.services.data_dir_upgrade import recover_desktop_data

    if logical_root(data_dir) == Path(data_dir).resolve():
        recover_desktop_data(data_dir)

    owner = MiningProcessLock(Path(data_dir) / "pbcio" / "backend-owner")
    owner.acquire(role="pbcio-backend")
    listener = None
    path = registry_path(data_dir)
    try:
        launch = read_json(Path(data_dir) / "user_data" / "pbcio" / "launch.json", {})
        preferred = int(launch.get("port", 3018))
        if not 1024 <= preferred <= 65500:
            raise ValueError("本机监听端口无效")
        previous = read_json(path, {})
        if previous.get("data_root_id") == data_identity(data_dir) and previous.get("port"):
            preferred = int(previous["port"])
        listener = reserve_backend_listener(preferred)
        record = {
            **build_metadata(), "pid": os.getpid(), "process_created_at": psutil.Process().create_time(),
            "executable": str(Path(sys.executable).resolve()), "data_root_id": data_identity(data_dir),
            "owner_id": uuid.uuid4().hex, "port": listener.getsockname()[1], "status": "starting",
        }
        write_json(path, record, private=True)

        def mark_stopped() -> None:
            if record["status"] != "stopped":
                record["status"] = "stopped"
                write_json(path, record, private=True)

        class BackendServer(uvicorn.Server):
            async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
                await super().shutdown(sockets=sockets)
                # Uvicorn can re-raise the termination signal after graceful shutdown.
                mark_stopped()

        server = BackendServer(uvicorn.Config("app.main:app", host="127.0.0.1", log_config=None))
        server.run(sockets=[listener])
        mark_stopped()
        return 0
    finally:
        if listener is not None:
            listener.close()
        owner.release()


def reserve_backend_listener(port: int) -> socket.socket:
    """Reuse the same local URL after restart without sharing an active socket."""
    if port:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.2)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise OSError(errno.EADDRINUSE, "共享后台端口已被监听，保留现有进程")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(socket.SOMAXCONN)
        return listener
    except OSError:
        listener.close()
        raise


def launch_desktop() -> int:
    from app.config import settings
    from app.desktop import (
        _acquire_single_instance,
        _ensure_data_dir_writable,
        _open_window,
        _release_single_instance,
        _show_crash,
    )

    _ensure_data_dir_writable()
    if os.environ.get("PBCIO_SERVER") == "1":
        return serve_backend(settings.data_dir)
    if not _acquire_single_instance():
        return 0
    try:
        backend = ensure_backend(settings.data_dir)
        _open_window(f"http://127.0.0.1:{backend['port']}")
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        _show_crash("PBCIO 启动状态", str(exc))
        return 1
    finally:
        _release_single_instance()
