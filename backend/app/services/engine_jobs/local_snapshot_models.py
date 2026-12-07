"""Inputs and catalog records for a workbench-owned daily snapshot."""

from datetime import date
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.snapshot_refs import DataDigest

from .record_format import FrozenRecord, record_fingerprint

LOCAL_DAILY_JOB = "local_daily_snapshot"
LOCAL_DAILY_NODE = "prices"
LOCAL_DAILY_STAGE = LOCAL_DAILY_NODE + ".snapshot"

StockSymbol = Annotated[str, Field(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$")]

class LocalDailyScheduleRequest(FrozenRecord):
    schedule_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    symbols: Annotated[tuple[StockSymbol, ...], Field(min_length=1)]
    window_days: Annotated[int, Field(strict=True, ge=1, le=3660)]

    @field_validator("symbols")
    @classmethod
    def validate_symbols(cls, symbols):
        if tuple(sorted(set(symbols))) != symbols:
            raise ValueError("证券代码必须升序且唯一")
        return symbols


class LocalDailyBudget(FrozenRecord):
    max_attempts: Literal[3] = 3


class LocalDailyRequest(FrozenRecord):
    idempotency_key: Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]
    symbols: Annotated[tuple[StockSymbol, ...], Field(min_length=1)]
    start: date
    end: date
    budget: LocalDailyBudget = Field(default_factory=LocalDailyBudget)

    @model_validator(mode="after")
    def validate_scope(self):
        if self.start > self.end:
            raise ValueError("开始日期不能晚于结束日期")
        if tuple(sorted(set(self.symbols))) != self.symbols:
            raise ValueError("证券代码必须升序且唯一")
        return self


class LocalDailyPlan(FrozenRecord):
    plan_version: Literal["1.6"] = "1.6"
    request: LocalDailyRequest
    source_revision: DataDigest

    @property
    def plan_id(self) -> str:
        return record_fingerprint(self)
