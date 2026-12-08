"""Read SEC's published JSON archive layout without extracting it to disk."""

from __future__ import annotations

import json
import re
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from .base import SourceError

_ZIP_NAMES = ("submissions.zip", "companyfacts.zip")
_ISSUER_FILE = re.compile(r"CIK([0-9]{10})\.json")
_SUBMISSION_FILE = re.compile(r"CIK[0-9]{10}(?:-submissions-[0-9]+)?\.json")
_MEMBER_LIMIT = 128 * 1024**2
_TICKERS = "company_tickers_exchange.json"


class SecBulkArchive:
    def __init__(self, directory: str) -> None:
        self.directory = Path(directory).expanduser()
        self._images: dict[str, ZipFile] = {}
        self._duplicates: dict[str, set[str]] = {}
        self._snapshots: dict[str, tuple[int, int, int, int]] = {}
        self._stack: ExitStack | None = None
        self.digests: dict[str, str] = {}

    @property
    def active(self) -> bool:
        return self._stack is not None

    @staticmethod
    def _stamp(path: Path) -> tuple[int, int, int, int]:
        state = path.stat()
        return state.st_dev, state.st_ino, state.st_size, state.st_mtime_ns

    def __enter__(self) -> SecBulkArchive:
        if not self.directory.is_absolute() or not self.directory.is_dir():
            raise SourceError("sec", "archive_configuration", "请在 SEC 卡片填写本地归档文件夹的完整路径")
        with ExitStack() as stack:
            for name in _ZIP_NAMES:
                path = self.directory / name
                if not path.is_file():
                    raise SourceError("sec", "archive_configuration", f"SEC 归档文件夹需包含 {name}")
                try:
                    self._snapshots[name] = self._stamp(path)
                    image = stack.enter_context(ZipFile(path))
                except (OSError, BadZipFile) as exc:
                    raise SourceError("sec", "archive_invalid", f"SEC 归档 {name} 不能读取") from exc
                self._images[name] = image
                seen, repeats = set(), set()
                for item in image.infolist():
                    if item.filename in seen:
                        repeats.add(item.filename)
                    seen.add(item.filename)
                self._duplicates[name] = repeats
            self._stack = stack.pop_all()
        return self

    def __exit__(self, *_exc_info) -> None:
        if self._stack:
            self._stack.close()
        self._stack = None
        self._images.clear()
        self._duplicates.clear()
        self._snapshots.clear()
        self.digests.clear()

    def verify_unchanged(self) -> None:
        try:
            changed = any(self._stamp(self.directory / name) != stamp for name, stamp in self._snapshots.items())
        except OSError:
            changed = True
        if changed:
            raise SourceError("sec", "configuration_changed", "取数期间 SEC 归档已替换，请用新归档重试")

    def _decode(self, payload: bytes, label: str) -> dict:
        try:
            data = json.loads(payload)
        except (UnicodeDecodeError, ValueError) as exc:
            raise SourceError("sec", "archive_invalid", f"SEC 归档记录 {label} 不是有效 JSON") from exc
        if not isinstance(data, dict):
            raise SourceError("sec", "archive_invalid", f"SEC 归档记录 {label} 格式无效")
        self.digests[label] = sha256(payload).hexdigest()
        return data

    def ticker_directory(self) -> dict:
        path = self.directory / _TICKERS
        if not path.is_file():
            raise SourceError("sec", "archive_configuration", f"新证券映射需要本地 SEC 文件 {_TICKERS}")
        try:
            self._snapshots[_TICKERS] = self._stamp(path)
            with path.open("rb") as source:
                data = source.read(_MEMBER_LIMIT + 1)
        except OSError as exc:
            raise SourceError("sec", "archive_invalid", "无法读取本地 SEC 证券映射") from exc
        if len(data) > _MEMBER_LIMIT:
            raise SourceError("sec", "archive_invalid", "本地 SEC 证券映射大小异常")
        return self._decode(data, _TICKERS)

    def document(self, path: str) -> dict:
        if path.startswith("submissions/"):
            zip_name, member = "submissions.zip", path.removeprefix("submissions/")
            accepted = _SUBMISSION_FILE.fullmatch(member)
        else:
            zip_name, member = "companyfacts.zip", path.removeprefix("api/xbrl/companyfacts/")
            accepted = _ISSUER_FILE.fullmatch(member) if path.startswith("api/xbrl/companyfacts/") else None
        if not accepted:
            raise SourceError("sec", "archive_invalid", "SEC 归档成员名无效")
        if member in self._duplicates[zip_name]:
            raise SourceError("sec", "archive_invalid", f"SEC 归档中有重复记录 {member}")
        archive = self._images[zip_name]
        try:
            info = archive.getinfo(member)
        except KeyError as exc:
            raise SourceError("sec", "archive_missing_issuer", f"本机 SEC 归档未包含 {member}") from exc
        if info.file_size > _MEMBER_LIMIT:
            raise SourceError("sec", "archive_invalid", f"SEC 归档记录 {member} 大小异常")
        try:
            payload = archive.read(info)
        except (OSError, RuntimeError, BadZipFile, NotImplementedError) as exc:
            raise SourceError("sec", "archive_invalid", f"SEC 归档无法解码 {member}") from exc
        result = self._decode(payload, path)
        match = _ISSUER_FILE.fullmatch(member)
        if match and str(result.get("cik") or "").lstrip("0") != match[1].lstrip("0"):
            raise SourceError("sec", "identity", f"SEC 归档记录 {member} 的发行人身份不一致")
        return result
