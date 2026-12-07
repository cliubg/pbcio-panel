"""Use TickFlow's documented REST API for the workbench data source."""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import quote

import httpx
from pbcio_host_core.custom_http.transport import retry_after

from .rate_limits import chunked

FREE_ENDPOINT = "https://free-api.tickflow.org"
PAID_ENDPOINT = "https://api.tickflow.org"
REQUEST_TIMEOUT = 30.0
REQUEST_RETRIES = 3
_MAX_INLINE_RETRY_DELAY = 30.0
_Transform = Callable[[Any], Any]


class TickFlowRequestError(RuntimeError):
    """A classified upstream error without request headers or credentials."""

    def __init__(
        self,
        status_code: int | None,
        code: str,
        message: str,
        *,
        retry_after_seconds: float | None = None,
    ) -> None:
        status = f"HTTP {status_code} " if status_code is not None else ""
        super().__init__(f"TickFlow {status}{code}: {message}")
        self.status_code = status_code
        self.code = code
        self.retry_after = retry_after_seconds
        self.retryable = status_code is None or status_code == 429 or status_code >= 500


def _response_data(response: httpx.Response, api_key: str) -> dict | list:
    try:
        body = response.json()
    except ValueError:
        body = None
    if not response.is_success:
        code = str(body.get("code") or response.reason_phrase) if isinstance(body, dict) else response.reason_phrase
        message = str(body.get("message") or response.reason_phrase) if isinstance(body, dict) else response.reason_phrase
        if api_key:
            code = code.replace(api_key, "[redacted]")
            message = message.replace(api_key, "[redacted]")
        raise TickFlowRequestError(response.status_code, code[:80], message[:240],
                                   retry_after_seconds=retry_after(response.headers.get("Retry-After")))
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, (dict, list)):
        raise TickFlowRequestError(200, "INVALID_RESPONSE", "响应缺少预期的数据结构")
    return data


def _delay(error: TickFlowRequestError, attempt: int, retries: int) -> float | None:
    if not error.retryable or attempt >= retries:
        return None
    if error.retry_after is not None:
        return error.retry_after if error.retry_after <= _MAX_INLINE_RETRY_DELAY else None
    return min(0.5 * 2 ** attempt, 8.0)


def _merge_batches(results: Sequence[dict | list]) -> dict:
    merged: dict = {}
    for result in results:
        if not isinstance(result, dict):
            raise TickFlowRequestError(200, "INVALID_RESPONSE", "批量结果缺少标的代码索引")
        merged.update(result)
    return merged


def _headers(api_key: str) -> dict[str, str]:
    return {"x-api-key": api_key} if api_key else {}


def _params(params: dict | None) -> dict:
    return {key: value for key, value in (params or {}).items() if value is not None}


class _SyncTransport:
    def __init__(self, api_key: str, base_url: str, timeout: float, retries: int, transport) -> None:
        self._api_key = api_key
        self._retries = retries
        self.client = httpx.Client(base_url=base_url, timeout=timeout, headers=_headers(api_key), transport=transport)

    def request(self, method: str, path: str, *, params: dict | None = None,
                body: dict | None = None, convert: _Transform | None = None) -> Any:
        for attempt in range(self._retries + 1):
            try:
                response = self.client.request(method, path, params=_params(params), json=body)
                data = _response_data(response, self._api_key)
                return convert(data) if convert else data
            except httpx.TransportError as exc:
                error = TickFlowRequestError(None, "TRANSPORT_ERROR", type(exc).__name__)
            except TickFlowRequestError as exc:
                error = exc
            delay = _delay(error, attempt, self._retries)
            if delay is None:
                raise error from None
            time.sleep(delay)
        raise AssertionError("unreachable TickFlow retry state")

    def batch(self, path: str, batches: list[list[str]], params: dict,
              convert: _Transform | None, workers: int) -> Any:
        def fetch(symbols: list[str]) -> dict | list:
            return self.request("GET", path, params={**params, "symbols": _csv(symbols)})

        if len(batches) > 1 and workers > 1:
            with ThreadPoolExecutor(max_workers=min(workers, len(batches))) as pool:
                result = _merge_batches(list(pool.map(fetch, batches)))
        else:
            result = _merge_batches([fetch(batch) for batch in batches])
        return convert(result) if convert else result


class _AsyncTransport:
    def __init__(self, api_key: str, base_url: str, timeout: float, retries: int, transport) -> None:
        self._api_key = api_key
        self._retries = retries
        self.client = httpx.AsyncClient(base_url=base_url, timeout=timeout, headers=_headers(api_key), transport=transport)

    async def request(self, method: str, path: str, *, params: dict | None = None,
                      body: dict | None = None, convert: _Transform | None = None) -> Any:
        for attempt in range(self._retries + 1):
            try:
                response = await self.client.request(method, path, params=_params(params), json=body)
                data = _response_data(response, self._api_key)
                return convert(data) if convert else data
            except httpx.TransportError as exc:
                error = TickFlowRequestError(None, "TRANSPORT_ERROR", type(exc).__name__)
            except TickFlowRequestError as exc:
                error = exc
            delay = _delay(error, attempt, self._retries)
            if delay is None:
                raise error from None
            await asyncio.sleep(delay)
        raise AssertionError("unreachable TickFlow retry state")

    async def batch(self, path: str, batches: list[list[str]], params: dict,
                    convert: _Transform | None, workers: int) -> Any:
        limit = asyncio.Semaphore(max(1, workers))

        async def fetch(symbols: list[str]) -> dict | list:
            async with limit:
                return await self.request("GET", path, params={**params, "symbols": _csv(symbols)})

        result = _merge_batches(await asyncio.gather(*(fetch(batch) for batch in batches)))
        return convert(result) if convert else result


def _csv(values: str | Sequence[str] | None) -> str | None:
    if isinstance(values, str):
        return values or None
    return ",".join(values) if values else None


def _attach_trade_dates(frame):
    import pandas as pd

    if "timestamp" in frame:
        wallclock = pd.to_datetime(frame["timestamp"], unit="ms", utc=True, errors="coerce").dt.tz_convert("Asia/Shanghai")
        frame["trade_date"] = wallclock.dt.strftime("%Y-%m-%d")
        frame["trade_time"] = wallclock.dt.strftime("%Y-%m-%d %H:%M:%S")
    return frame


def _quotes_frame(data: list[dict]):
    import pandas as pd

    frame = _attach_trade_dates(pd.DataFrame([{k: v for k, v in row.items() if k != "ext"} for row in data]))
    extension = pd.json_normalize([row.get("ext") or {} for row in data]).add_prefix("ext.")
    return frame.join(extension)


def _bar_frame(data: dict, symbol: str):
    import pandas as pd

    return _attach_trade_dates(pd.DataFrame(data).assign(symbol=symbol))


def _bars_frame(data: dict[str, dict]):
    import pandas as pd

    frames = [_bar_frame(bars, symbol) for symbol, bars in data.items()]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _symbol_records_frame(data: dict[str, list[dict]]):
    import pandas as pd

    return pd.DataFrame([{"symbol": symbol, **row} for symbol, rows in data.items() for row in rows])


class _Resource:
    def __init__(self, transport: _SyncTransport | _AsyncTransport) -> None:
        self._transport = transport

    def _get(self, path: str, convert: _Transform | None = None, **params):
        return self._transport.request("GET", path, params=params, convert=convert)

    def _post(self, path: str, body: dict, convert: _Transform | None = None):
        return self._transport.request("POST", path, body=body, convert=convert)

    def _batch(self, path: str, symbols: list[str], *, batch_size: int, max_workers: int,
               convert: _Transform | None = None, **params):
        return self._transport.batch(path, chunked(symbols, batch_size), params, convert, max_workers)


class _Klines(_Resource):
    def get(self, symbol, *, period=None, count=None, start_time=None, end_time=None, adjust=None, as_dataframe=False):
        convert = (lambda data: _bar_frame(data, symbol)) if as_dataframe else None
        return self._get("/v1/klines", convert, symbol=symbol, period=period, count=count,
                         start_time=start_time, end_time=end_time, adjust=adjust)

    def batch(self, symbols, *, period=None, count=None, start_time=None, end_time=None, adjust=None,
              as_dataframe=False, show_progress=False, max_workers=5, batch_size=100):
        return self._batch("/v1/klines/batch", symbols, batch_size=batch_size, max_workers=max_workers,
                           convert=_bars_frame if as_dataframe else None, period=period, count=count,
                           start_time=start_time, end_time=end_time, adjust=adjust)

    def intraday(self, symbol, *, period=None, count=None, as_dataframe=False):
        convert = (lambda data: _bar_frame(data, symbol)) if as_dataframe else None
        return self._get("/v1/klines/intraday", convert, symbol=symbol, period=period, count=count)

    def intraday_batch(self, symbols, *, period=None, count=None, as_dataframe=False,
                       show_progress=False, max_workers=5, batch_size=100):
        return self._batch("/v1/klines/intraday/batch", symbols, batch_size=batch_size, max_workers=max_workers,
                           convert=_bars_frame if as_dataframe else None, period=period, count=count)

    def intraday_universe(self, universes, *, period=None, count=None, start_time=None, end_time=None, as_dataframe=False):
        convert = (lambda data: {symbol: _bar_frame(bars, symbol) for symbol, bars in data.items()}) if as_dataframe else None
        return self._get("/v1/klines/intraday/universe", convert, universes=_csv(universes), period=period,
                         count=count, start_time=start_time, end_time=end_time)

    def ex_factors(self, symbols, *, start_time=None, end_time=None, as_dataframe=False,
                   batch_size=100, show_progress=False, max_workers=5):
        return self._batch("/v1/klines/ex-factors", symbols, batch_size=batch_size, max_workers=max_workers,
                           convert=_symbol_records_frame if as_dataframe else None, start_time=start_time, end_time=end_time)


class _Quotes(_Resource):
    def get(self, *, symbols=None, universes=None, as_dataframe=False):
        if bool(symbols) == bool(universes):
            raise ValueError("TickFlow 行情查询须指定标的或标的池")
        return self._get("/v1/quotes", _quotes_frame if as_dataframe else None,
                         symbols=_csv(symbols), universes=_csv(universes))

    def get_by_symbols(self, symbols, *, as_dataframe=False):
        return self._post("/v1/quotes", {"symbols": list(symbols)}, _quotes_frame if as_dataframe else None)

    def get_by_universes(self, universes, *, as_dataframe=False):
        return self._post("/v1/quotes", {"universes": list(universes)}, _quotes_frame if as_dataframe else None)


class _Depth(_Resource):
    def get(self, symbol):
        return self._get("/v1/depth", symbol=symbol)

    def batch(self, symbols, *, batch_size=100, max_workers=5, show_progress=False):
        return self._batch("/v1/depth/batch", symbols, batch_size=batch_size, max_workers=max_workers)


class _Instruments(_Resource):
    def get(self, symbol):
        convert = (lambda data: data[0] if data else None) if isinstance(symbol, str) else None
        return self._get("/v1/instruments", convert, symbols=_csv(symbol))

    def batch(self, symbols):
        return self._post("/v1/instruments", {"symbols": list(symbols)})


class _Exchanges(_Resource):
    def list(self):
        return self._get("/v1/exchanges")

    def get_instruments(self, exchange, instrument_type=None):
        return self._get(f"/v1/exchanges/{quote(exchange, safe='')}/instruments", type=instrument_type)


class _Universes(_Resource):
    def list(self):
        return self._get("/v1/universes")

    def get(self, universe_id):
        return self._get(f"/v1/universes/{quote(universe_id, safe='')}")

    def batch(self, ids):
        return self._post("/v1/universes/batch", {"ids": list(ids)})


class _Financials(_Resource):
    def _table(self, name, symbols, *, start_date=None, end_date=None, latest=None, as_dataframe=False,
               batch_size=100, show_progress=False, max_workers=5):
        return self._batch(f"/v1/financials/{name}", symbols, batch_size=batch_size, max_workers=max_workers,
                           start_date=start_date, end_date=end_date, latest=latest,
                           convert=_symbol_records_frame if as_dataframe else None)

    def income(self, symbols, **params):
        return self._table("income", symbols, **params)

    def balance_sheet(self, symbols, **params):
        return self._table("balance-sheet", symbols, **params)

    def cash_flow(self, symbols, **params):
        return self._table("cash-flow", symbols, **params)

    def metrics(self, symbols, **params):
        return self._table("metrics", symbols, **params)

    def shares(self, symbols, **params):
        return self._table("shares", symbols, **params)


class _Resources:
    def __init__(self, transport: _SyncTransport | _AsyncTransport) -> None:
        self.klines = _Klines(transport)
        self.quotes = _Quotes(transport)
        self.depth = _Depth(transport)
        self.instruments = _Instruments(transport)
        self.exchanges = _Exchanges(transport)
        self.universes = _Universes(transport)
        self.financials = _Financials(transport)

    @classmethod
    def free(cls, **params):
        return cls(base_url=FREE_ENDPOINT, **params)


class TickFlowHTTPClient(_Resources):
    def __init__(self, *, api_key: str = "", base_url: str | None = None, timeout: float = REQUEST_TIMEOUT,
                 max_retries: int = REQUEST_RETRIES, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = _SyncTransport(api_key, base_url or PAID_ENDPOINT, timeout, max(0, max_retries), transport)
        super().__init__(self._transport)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        self._transport.client.close()


class AsyncTickFlowHTTPClient(_Resources):
    def __init__(self, *, api_key: str = "", base_url: str | None = None, timeout: float = REQUEST_TIMEOUT,
                 max_retries: int = REQUEST_RETRIES, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = _AsyncTransport(api_key, base_url or PAID_ENDPOINT, timeout, max(0, max_retries), transport)
        super().__init__(self._transport)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close()

    async def close(self) -> None:
        await self._transport.client.aclose()
