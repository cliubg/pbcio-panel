"""Standalone exports of the shared TSP matrix interface."""

from __future__ import annotations

from collections.abc import Callable

import polars as pl
from pbcio_host_core.market_matrix import (
    LEGACY_PRICE_SCALE as LEGACY_PRICE_SCALE,
)
from pbcio_host_core.market_matrix import (
    MarketDataMatrix as MarketDataMatrix,
)
from pbcio_host_core.market_matrix import (
    MarketMatrix as MarketMatrix,
)
from pbcio_host_core.market_matrix import (
    MissingPriceLimitProviderError,
)
from pbcio_host_core.market_matrix import (
    PanelMatrixEncoding as PanelMatrixEncoding,
)
from pbcio_host_core.market_matrix import (
    SignalMatrix as SignalMatrix,
)
from pbcio_host_core.market_matrix import (
    ValidBarIndex as ValidBarIndex,
)
from pbcio_host_core.market_matrix import (
    _bool_matrix as _bool_matrix,
)
from pbcio_host_core.market_matrix import (
    _build_valid_bar_index as _build_valid_bar_index,
)
from pbcio_host_core.market_matrix import (
    _coerce_array as _coerce_array,
)
from pbcio_host_core.market_matrix import (
    _delay_signal_matrix as _delay_signal_matrix,
)
from pbcio_host_core.market_matrix import (
    _encode_axes as _encode_axes,
)
from pbcio_host_core.market_matrix import (
    _finalize_signal_matrix as _finalize_signal_matrix,
)
from pbcio_host_core.market_matrix import (
    _float_matrix as _float_matrix,
)
from pbcio_host_core.market_matrix import (
    _make_read_only as _make_read_only,
)
from pbcio_host_core.market_matrix import (
    _normalize_signal as _normalize_signal,
)
from pbcio_host_core.market_matrix import (
    _present_matrix as _present_matrix,
)
from pbcio_host_core.market_matrix import (
    _scatter_bool_series as _scatter_bool_series,
)
from pbcio_host_core.market_matrix import (
    _signal_code_matrix as _signal_code_matrix,
)
from pbcio_host_core.market_matrix import (
    _timestamp_int64 as _timestamp_int64,
)
from pbcio_host_core.market_matrix import (
    _tradable_matrix as _tradable_matrix,
)
from pbcio_host_core.market_matrix import (
    build_market_data_matrix as _build_data,
)
from pbcio_host_core.market_matrix import (
    build_market_matrix as build_market_matrix,
)
from pbcio_host_core.market_matrix import (
    build_market_matrix_from_encoding as build_market_matrix_from_encoding,
)
from pbcio_host_core.market_matrix import (
    build_market_matrix_from_signals as build_market_matrix_from_signals,
)
from pbcio_host_core.market_matrix import (
    encode_panel_matrix as encode_panel_matrix,
)
from pbcio_host_core.market_matrix import (
    make_signal_matrix as make_signal_matrix,
)
from pbcio_host_core.market_matrix import (
    slice_market_data_matrix as slice_market_data_matrix,
)
from pbcio_host_core.market_matrix import (
    slice_signal_matrix as slice_signal_matrix,
)
from pbcio_host_core.market_matrix import (
    validate_signal_matrix as validate_signal_matrix,
)
from pbcio_host_core.minute_exit import build_minute_exit_reference as build_minute_exit_reference
from tivelo_contracts.errors import ErrorCode, TiveloError


def build_market_data_matrix(
    panel: pl.DataFrame,
    *,
    field_columns: set[str] | frozenset[str] | None = None,
    price_limit_provider: Callable | None = None,
) -> MarketDataMatrix:
    """Preserve the standalone request error contract at the host boundary."""
    try:
        return _build_data(
            panel, field_columns=field_columns,
            price_limit_provider=price_limit_provider,
        )
    except MissingPriceLimitProviderError as exc:
        raise TiveloError(ErrorCode.UNSUPPORTED_CAPABILITY, str(exc)) from exc
