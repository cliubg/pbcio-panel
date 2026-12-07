"""Validate the published result and study manifests used for ZIP exports."""

import re
from pathlib import PurePosixPath
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from app.snapshot_refs import DataDigest

from .record_format import FrozenRecord, JobRelativePath, record_fingerprint

_DEVICE = re.compile(r"con|prn|aux|nul|(?:com|lpt)[1-9]")
_NONPORTABLE = re.compile(r'[<>"|?*\x00-\x1f]')
_RESULT_TABLES = {"orders.parquet", "equity.parquet", "ledger.parquet", "diagnostic-events.parquet"}


class ArchiveMember(FrozenRecord):
    path: JobRelativePath
    sha256: DataDigest
    size_bytes: int = Field(strict=True, ge=0)
    row_count: Annotated[int, Field(strict=True, ge=0)] | None = None

    @field_validator("path")
    @classmethod
    def portable_member(cls, value):
        path = PurePosixPath(value.casefold())
        if path.as_posix() == "definition.json" or path.name.endswith((".pyc", ".pyo")):
            raise ValueError("结果归档包含无效的文件名")
        for part in path.parts:
            stem = part.partition(".")[0]
            if part[-1] in ". " or _DEVICE.fullmatch(stem) or part == "__pycache__" or _NONPORTABLE.search(part):
                raise ValueError("结果归档包含不可移植的文件路径")
        return value


class _OutputIndex(FrozenRecord):
    lock_id: DataDigest
    files: tuple[ArchiveMember, ...] = Field(min_length=1, max_length=8192)

    @model_validator(mode="after")
    def check_names(self) -> Self:
        names = [member.path for member in self.files]
        portable = {PurePosixPath(name.casefold()) for name in names}
        if len(portable) != len(names) or sorted(names) != names:
            raise ValueError("归档文件须排序且路径唯一")
        if PurePosixPath("manifest.json") in portable or "run-lock.json" not in names:
            raise ValueError("执行文件与归档清单冲突或缺少任务锁")
        if any(portable.intersection(path.parents) for path in portable):
            raise ValueError("归档文件和目录的路径冲突")
        return self


class _StudyOutputIndex(_OutputIndex):
    study_id: DataDigest


class ResultManifest(FrozenRecord):
    format: Literal["tivelo-result-archive"] = "tivelo-result-archive"
    format_version: Literal["1.0", "1.1"] = "1.0"
    encoding: Literal["parquet-v1", "parquet-v2"] = "parquet-v1"
    archive_id: DataDigest
    contents: _OutputIndex

    @model_validator(mode="after")
    def check_output(self) -> Self:
        encoding = {"1.0": "parquet-v1", "1.1": "parquet-v2"}[self.format_version]
        if self.encoding != encoding or self.archive_id != record_fingerprint(self.contents):
            raise ValueError("结果归档的版本或内容指纹不一致")
        required = _RESULT_TABLES | {"summary.json", "metrics.json"}
        if not required.issubset(file.path for file in self.contents.files):
            raise ValueError("结果归档缺少必要文件")
        counted = {file.path for file in self.contents.files if file.row_count is not None}
        if counted != _RESULT_TABLES:
            raise ValueError("结果明细文件的行数声明不完整")
        return self


class StudyManifest(FrozenRecord):
    format: Literal["tivelo-study-archive"] = "tivelo-study-archive"
    format_version: Literal["1.0"] = "1.0"
    archive_id: DataDigest
    contents: _StudyOutputIndex

    @model_validator(mode="after")
    def check_output(self) -> Self:
        if self.archive_id != record_fingerprint(self.contents):
            raise ValueError("研究归档内容指纹不一致")
        if not {"study-plan.json", "study-report.json"}.issubset(file.path for file in self.contents.files):
            raise ValueError("研究归档缺少计划或报告")
        return self
