"""Fetch declared HTTP sources with bounded research reads and redacted failures."""

import json
import logging
import math
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from threading import get_ident
from typing import Any

import httpx
import polars as pl

from ..pacing import RequestPacer
from ..provider_base import ProviderRequestError
from .config import (
    CN_EX_FACTOR_PROFILE,
    CN_RAW_MINUTE_PROFILES,
    CustomSourceConfig,
    DatasetConfig,
)
from .mapper import apply_transforms, datetime_payload, extract_rows, map_rows

logger = logging.getLogger(__name__)
_PRICES = ("open", "high", "low", "close")
_NUMERIC_BAR_FIELDS = (*_PRICES, "volume", "amount")
DAILY_FIELDS = frozenset({"symbol", "date", *_NUMERIC_BAR_FIELDS})
_MAX_RESEARCH_BYTES = 16 * 1024 * 1024
_MAX_DAILY_ROWS = 10_000


class HTTPSourceError(ProviderRequestError):
    """A provider failure that can leave the transport without request details."""

    def __init__(self, code: str, message: str, *, retry_after: float | None = None):
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after
        self.retryable = code in {"SOURCE_UNAVAILABLE", "RATE_LIMITED"}


def retry_after(value: str) -> float | None:
    """An HTTP Retry-After value may be seconds or a UTC HTTP date."""
    try:
        seconds = float(value)
    except (ValueError, TypeError):
        try:
            timestamp = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
        if timestamp.tzinfo is None:
            return None
        seconds = max(0.0, (timestamp - datetime.now(UTC)).total_seconds())
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


@contextmanager
def checked_request_logging():
    # Query credentials may be part of the URL shown by HTTPX request logging.
    thread = get_ident()
    request_logger = logging.getLogger("httpx")

    def exclude_current_request(record):
        return record.thread != thread

    request_logger.addFilter(exclude_current_request)
    try:
        yield
    finally:
        request_logger.removeFilter(exclude_current_request)


class HTTPSourceClient:
    """Use one configured transport for connection tests and dated observations."""

    def __init__(
        self, config: CustomSourceConfig, resolve_token: Callable[[str], str | None]
    ):
        self.config = config
        self.name = config.name
        self.resolve_token = resolve_token
        self._client = httpx.Client(timeout=30)
        self._minute_pacer = RequestPacer()

    def close(self) -> None:
        self._client.close()

    def _error(
        self, code: str, message: str, *, retry_after: float | None = None
    ) -> Exception:
        return HTTPSourceError(code, message, retry_after=retry_after)

    def _dataset(self, name: str) -> DatasetConfig:
        if cfg := self.config.datasets.get(name):
            return cfg
        raise ValueError(
            f"Custom data source '{self.name}' does not configure dataset '{name}'"
        )

    def _auth_parts(
        self, *, required: bool = False
    ) -> tuple[dict[str, str], dict[str, str]]:
        auth = self.config.auth
        if auth.type == "none":
            return {}, {}
        token = self.resolve_token(auth.token_env) if auth.token_env else None
        if not token:
            if required:
                raise self._error(
                    "AUTHENTICATION_FAILED", "HTTP source credentials are unavailable"
                )
            logger.warning("custom data source %s auth token is not set", self.name)
        elif auth.type == "query":
            return {}, {auth.param: token}
        elif auth.type in {"header", "bearer"}:
            value = f"Bearer {token}" if auth.type == "bearer" else token
            return {auth.header: value}, {}
        elif required:
            raise self._error(
                "AUTHENTICATION_FAILED", "Unsupported source authentication"
            )
        return {}, {}

    def _request_rows(
        self,
        cfg: DatasetConfig,
        *,
        symbols: list[str] | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        override_params: dict[str, Any] | None = None,
        override_body: dict[str, Any] | None = None,
        strict: bool = False,
        checkpoint: Callable[[], None] | None = None,
    ) -> list[dict]:
        headers, auth = self._auth_parts(required=strict)
        query = {**cfg.params, **(override_params or {})}
        document = {**cfg.body, **(override_body or {})}
        selections = (
            (cfg.symbols_param, symbols, ",".join(symbols) if symbols else None),
            (
                cfg.start_param,
                datetime_payload(start_time),
                datetime_payload(start_time),
            ),
            (cfg.end_param, datetime_payload(end_time), datetime_payload(end_time)),
        )
        active_params = set(override_params or ())
        for name, body_value, query_value in selections:
            if body_value is not None:
                document[name] = body_value
                active_params.add(name)
            if strict:
                query[name] = query_value
            elif query_value is not None:
                query.setdefault(name, query_value)

        method = cfg.method.upper()
        options: dict[str, Any] = {"headers": headers, "timeout": cfg.timeout}
        if method == "GET":
            if active_params.intersection(auth):
                raise self._error(
                    "CONTRACT_INVALID",
                    "HTTP source authentication overlaps request scope",
                )
            options["params"] = {**query, **auth}
        else:
            options.update(params=auth, json=document)

        try:
            with checked_request_logging():
                if strict:
                    result = self._checked_payload(method, cfg, options, checkpoint)
                else:
                    response = self._client.request(method, cfg.url, **options)
                    response.raise_for_status()
                    result = response.json()
            return extract_rows(result, cfg.response_path, strict=strict)
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            if status == 429:
                delay = retry_after(error.response.headers.get("Retry-After", ""))
                raise self._error(
                    "RATE_LIMITED",
                    "HTTP source rate limited the request",
                    retry_after=delay,
                ) from None
            if status in {401, 403}:
                raise self._error(
                    "AUTHENTICATION_FAILED", "HTTP source denied access"
                ) from None
            raise self._error(
                "SOURCE_UNAVAILABLE", f"HTTP source request failed ({status})"
            ) from None
        except httpx.InvalidURL:
            raise self._error("CONTRACT_INVALID", "Invalid HTTP source URL") from None
        except httpx.RequestError:
            raise self._error(
                "SOURCE_UNAVAILABLE", "HTTP source transport failed"
            ) from None
        except (ValueError, TypeError, OverflowError, RecursionError):
            raise self._error(
                "CONTRACT_INVALID", "Invalid HTTP source response"
            ) from None

    def _checked_payload(self, method, cfg, options, checkpoint):
        content = bytearray()
        with self._client.stream(method, cfg.url, **options) as response:
            response.raise_for_status()
            for part in response.iter_bytes(chunk_size=64 * 1024):
                if checkpoint is not None:
                    checkpoint()
                if len(content) + len(part) > _MAX_RESEARCH_BYTES:
                    raise ValueError("Oversized source page")
                content.extend(part)
        preserve_decimal = (
            cfg.research_profile == CN_EX_FACTOR_PROFILE
            or cfg.research_profile in CN_RAW_MINUTE_PROFILES
        )
        return json.loads(content, parse_float=Decimal if preserve_decimal else float)

    def get_checked_rows(self, dataset, symbols, start_time, end_time, *, checkpoint):
        cfg = self._dataset(dataset)
        if not symbols or (cfg.batch and len(symbols) > cfg.batch):
            raise self._error("CONTRACT_INVALID", "Invalid source batch")
        if checkpoint is not None:
            checkpoint()
        self._minute_pacer.wait(dataset, cfg.rpm, checkpoint)
        scope = {}
        if dataset == "minute":
            if cfg.asset_type_param:
                scope[cfg.asset_type_param] = "stock"
            if cfg.freq_param:
                scope[cfg.freq_param] = "1m"
        return self._request_rows(
            cfg,
            symbols=symbols,
            start_time=start_time,
            end_time=end_time,
            override_params=scope,
            override_body=scope,
            strict=True,
            checkpoint=checkpoint,
        )

    def get_daily_checked(
        self, symbols, start_time, end_time, *, checkpoint=None
    ) -> pl.DataFrame:
        """Check the entire daily page before handing it to the observation store."""
        cfg = self._dataset("daily")
        rows = self.get_checked_rows(
            "daily", symbols, start_time, end_time, checkpoint=checkpoint
        )
        if not rows:
            return pl.DataFrame()
        try:
            return _daily_frame(cfg, rows)
        except (
            ValueError,
            TypeError,
            OverflowError,
            RecursionError,
            pl.exceptions.PolarsError,
        ):
            raise self._error(
                "CONTRACT_INVALID", "Invalid daily source response"
            ) from None


def _daily_frame(cfg: DatasetConfig, rows: list[dict]) -> pl.DataFrame:
    source_fields = [
        name for name, target in cfg.field_map.items() if target in DAILY_FIELDS
    ]
    if len(rows) > _MAX_DAILY_ROWS or any(
        isinstance(row.get(field), bool) for row in rows for field in source_fields
    ):
        raise ValueError("Invalid daily source page")
    frame = apply_transforms(map_rows(rows, cfg.field_map), cfg.transforms, strict=True)
    if not DAILY_FIELDS.issubset(frame.columns):
        raise ValueError("Missing daily columns")
    date = pl.col("date")
    if frame.schema["date"] == pl.String:
        date = date.str.to_date(strict=True)
    else:
        date = date.cast(pl.Date, strict=True)
    frame = frame.with_columns(
        date, *(pl.col(field).cast(pl.Float64) for field in _NUMERIC_BAR_FIELDS)
    )
    invalid_number = [
        ~pl.col(field).is_finite() | (pl.col(field) < 0)
        for field in _NUMERIC_BAR_FIELDS
    ]
    invalid_ohlc = [
        pl.col("high") < pl.max_horizontal("open", "close", "low"),
        pl.col("low") > pl.min_horizontal("open", "close", "high"),
    ]
    missing = [pl.col(field).is_null() for field in sorted(DAILY_FIELDS)]
    if frame.select(
        pl.any_horizontal(*missing, *invalid_number, *invalid_ohlc).any()
    ).item():
        raise ValueError("Invalid daily row")
    return frame
