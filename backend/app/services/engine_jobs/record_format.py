"""Host wire format for the immutable plans saved in the research job index."""

import hashlib
import json
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

PlanVersion = Literal["1.0", "1.1", "1.2", "1.3", "1.4", "1.5", "1.6"]


class FrozenRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, validate_default=True)


def record_bytes(record: BaseModel) -> bytes:
    return json.dumps(
        record.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"),
        sort_keys=True, allow_nan=False,
    ).encode("utf-8")


def record_fingerprint(record: BaseModel) -> str:
    return hashlib.sha256(record_bytes(record)).hexdigest()


def _portable_path(value: str) -> str:
    if set(value).intersection("\\:\x00"):
        raise ValueError("任务文件路径只能使用相对 POSIX 路径")
    if any(part in {"", ".", ".."} for part in value.split("/")):
        raise ValueError("任务文件路径包含无效片段")
    return value


JobRelativePath = Annotated[
    str, Field(strict=True, min_length=1, max_length=256, pattern=r"^\S(?:.*\S)?$"),
    AfterValidator(_portable_path),
]
