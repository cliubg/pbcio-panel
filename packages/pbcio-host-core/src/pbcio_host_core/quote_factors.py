"""Polars factors based on the observed quote and original volume units."""

from collections.abc import Collection

import polars as pl


def vwap_bias(columns: Collection[str]) -> pl.Expr:
    shares = pl.col("volume") * 100.0
    vwap = pl.when(shares.is_not_null() & (shares != 0)).then(pl.col("amount") / shares)
    quote = pl.col("raw_close" if "raw_close" in columns else "close")
    return pl.when(vwap.is_not_null() & (vwap != 0)).then(quote / vwap - 1.0)


def log_float_mv(columns: Collection[str]) -> pl.Expr:
    volume = pl.col("volume")
    turnover = pl.col("turnover_rate")
    quote = pl.col("raw_close" if "raw_close" in columns else "close")
    return pl.when((turnover > 0) & (volume > 0)).then((quote * volume / turnover).log())
