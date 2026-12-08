"""Standalone entry point for the shared TSP matcher."""

from __future__ import annotations

from collections.abc import Callable

from pbcio_host_core.legacy_execution import LegacySimulator as PreparedExecution
from pbcio_host_core.legacy_execution import _matrix_entry_score as _matrix_entry_score
from pbcio_host_core.simulation import (
    MatcherConfig as MatcherConfig,
)
from pbcio_host_core.simulation import (
    SimResult as SimResult,
)
from pbcio_host_core.simulation import (
    SimulationOptions as SimulationOptions,
)
from pbcio_host_core.simulation import (
    TradeRecord as TradeRecord,
)
from pbcio_host_core.simulation import (
    _apply_position_policy as _apply_position_policy,
)
from pbcio_host_core.simulation import (
    _resolve_signal_id as _resolve_signal_id,
)

from ..research.matrix import MarketMatrix as MarketMatrix
from ..research.matrix import build_market_matrix


class LegacySimulator(PreparedExecution):
    """Keep the standalone API and use its existing market-matrix builder."""

    def __init__(self, *, minute_loader: Callable | None = None) -> None:
        super().__init__(matrix_builder=build_market_matrix, minute_loader=minute_loader)
