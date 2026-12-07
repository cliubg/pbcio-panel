"""Extra evidence a provider may return with its standard sparse event rows."""

from dataclasses import dataclass
from datetime import date

import polars as pl


@dataclass(frozen=True)
class AdjustmentWindow:
    start: date
    end: date
    release: date
    observed_symbols: frozenset[str]
    covered_symbols: frozenset[str]


@dataclass(frozen=True)
class AdjustmentBatch:
    events: pl.DataFrame
    window: AdjustmentWindow | None = None
