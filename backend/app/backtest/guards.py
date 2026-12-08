"""Keep the workstation interface for parameter validation."""

from pbcio_host_core.optimizer import (
    PRIMARY_OBJECTIVES,
    DEGENERATE_OBJECTIVES,
    validate_primary_objective,
    trades_ok,
)

__all__ = [
    "PRIMARY_OBJECTIVES",
    "DEGENERATE_OBJECTIVES",
    "validate_primary_objective",
    "trades_ok",
]
