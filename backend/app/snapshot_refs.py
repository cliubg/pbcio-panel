"""Identifiers shared by saved research data and the workbench API."""

from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

DataDigest = Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{64}$")]
NodeId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,39}$")]
SnapshotPriceBasis = Literal["qfq", "hfq"]
SNAPSHOT_PRICE_BASES = ("qfq", "hfq")


class DailySnapshotRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, validate_default=True)

    job_id: DataDigest
    node_id: NodeId
    snapshot_id: DataDigest


@dataclass(frozen=True)
class PinnedBacktestInput:
    snapshot: DailySnapshotRef
    symbols: tuple[str, ...]
    start: date
    end: date
    price_basis: SnapshotPriceBasis = "qfq"
