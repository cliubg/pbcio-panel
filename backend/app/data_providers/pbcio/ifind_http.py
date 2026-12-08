"""iFinD's official token and bulk historical quotation HTTP endpoints."""

from __future__ import annotations

import re
import threading
import time
from contextlib import nullcontext
from datetime import date, timedelta
from hashlib import sha256

import httpx
from pbcio_host_core.pacing import RequestPacer

from app.market_time import cn_today

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric, resolve_secret

_API = "https://quantapi.51ifind.com/api/v1/"
_OHLC = ("open", "high", "low", "close")
_PACER = RequestPacer()
_TOKEN_LOCK = threading.Lock()
_SESSION: tuple[str, str, float] | None = None


def _response(response: httpx.Response, *, token_request: bool) -> dict:
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    code = str(payload.get("errorcode"))
    message = str(payload.get("errmsg") or "").casefold()
    status = response.status_code
    if 200 <= status < 300 and code == "0":
        return payload
    if token_request and (code == "-1301" or status == 401):
        raise SourceError("ifind", "credential", "同花顺 HTTP Refresh Token 已过期或无效")
    if not token_request and ("access_token" in message or "access token" in message) and any(
        word in message for word in ("expired", "illegal", "过期", "无效")
    ):
        raise SourceError("ifind", "token_expired", "同花顺 HTTP Access Token 已失效")
    if status == 429 or any(word in message for word in ("qps", "频率", "并发")):
        raise SourceError("ifind", "rate_limit", "同花顺 HTTP API 请求频率受限",
                          retry_after=numeric(response.headers.get("Retry-After")))
    if any(word in message for word in ("用量", "超量", "额度", "quota")):
        raise SourceError("ifind", "quota", "同花顺 HTTP API 当前账户用量不足")
    if status in (401, 403) or any(word in message for word in ("权限", "未订阅", "entitlement")):
        raise SourceError("ifind", "permission", "同花顺 HTTP API 未开放所选接口或数据范围")
    if not 200 <= status < 300:
        raise SourceError("ifind", "http", f"同花顺 HTTP API 返回状态 {status}")
    if code == "None":
        raise SourceError("ifind", "invalid_data", "同花顺 HTTP 没有返回正式业务回执")
    raise SourceError("ifind", "upstream", "同花顺 HTTP API 未返回可用数据")


def _symbol_map(params: dict) -> dict[str, str]:
    symbols = params.get("symbols") if "symbols" in params else [params.get("symbol")]
    if (
        not isinstance(symbols, list) or not 1 <= len(symbols) <= 25
        or any(not isinstance(symbol, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{1,23}", symbol.strip().upper())
               for symbol in symbols)
    ):
        raise SourceError("ifind", "input", "请输入一至二十五个同花顺证券代码")
    native = str(params.get("native_symbol") or "").strip().upper()
    if native and len(symbols) != 1:
        raise SourceError("ifind", "input", "填写同花顺原始代码时请只查询一个标的")
    result = {}
    for symbol in dict.fromkeys(symbol.strip().upper() for symbol in symbols):
        if symbol.endswith(".US"):
            stem, exchange = native.rsplit(".", 1) if "." in native else ("", "")
            if stem != symbol.removesuffix(".US") or exchange not in {"O", "N", "A", "Q"}:
                raise SourceError("ifind", "input", "美股需填写匹配的同花顺原始代码，例如 AAPL.O")
        elif native and native != symbol:
            raise SourceError("ifind", "identity", "同花顺原始代码与所选证券不一致")
        if not (native or symbol).endswith((".SH", ".SZ", ".BJ", ".HK", ".O", ".N", ".A", ".Q")):
            raise SourceError("ifind", "input", "当前同花顺 HTTP 日线需使用交易所后缀")
        canonical = symbol.rsplit(".", 1)[0] + ".US" if symbol.endswith((".O", ".N", ".A", ".Q")) else symbol
        result[native or symbol] = canonical
    if len(set(result.values())) != len(result):
        raise SourceError("ifind", "identity", "多个同花顺原始代码指向同一个工作台标的")
    return result


def _daily_rows(payload: dict, symbols: dict[str, str], start: str, end: str, *, index: bool) -> list[dict]:
    tables = payload.get("tables")
    if not isinstance(tables, list) or any(not isinstance(table, dict) for table in tables):
        raise SourceError("ifind", "invalid_data", "同花顺 HTTP 历史行情缺少数据表")
    seen, rows = set(), []
    for table in tables:
        native = str(table.get("thscode") or "").upper()
        if native not in symbols:
            raise SourceError("ifind", "identity", "同花顺 HTTP 返回了请求范围外的证券")
        times, fields = table.get("time"), table.get("table")
        if not isinstance(times, list) or not isinstance(fields, dict) or any(
            not isinstance(fields.get(field), list) or len(fields[field]) != len(times) for field in _OHLC
        ):
            raise SourceError("ifind", "invalid_data", "同花顺 HTTP 行情日期与价格字段不对应")
        market = "HK" if native.endswith(".HK") else "US" if native.endswith((".O", ".N", ".A", ".Q")) else "CN"
        currency = None
        if not index and market == "US":
            currency = "USD"
        elif not index and re.fullmatch(r"\d{6}\.(?:SH|SZ|BJ)", native):
            currency = ("USD" if native.startswith("900") and native.endswith(".SH")
                        else "HKD" if native.startswith("200") and native.endswith(".SZ") else "CNY")
        for offset, value in enumerate(times):
            day = iso_date(value)
            if not day or not start <= day <= end or (native, day) in seen:
                raise SourceError("ifind", "date_contract", "同花顺 HTTP 返回日期重复或超出请求范围")
            seen.add((native, day))
            original = {field: fields[field][offset] for field in _OHLC}
            prices = {field: numeric(value) for field, value in original.items()}
            if all(price is None for price in prices.values()):
                continue
            if any(price is None or price <= 0 for price in prices.values()):
                raise SourceError("ifind", "invalid_data", "同花顺 HTTP 日线缺少有效的开高低收")
            symbol = symbols[native]
            rows.append({"symbol": symbol, "native_symbol": native, "date": day, "market": market,
                         "currency": currency, "price_basis": "raw", "frequency": "daily",
                         "unit": "index_points" if index else None, **prices,
                         "record_id": f"{symbol}|{day}", "original_fields": original,
                         "source_url": _API + "cmd_history_quotation"})
    return rows


class IfindHttpProvider(ResearchProvider):
    name = "ifind"
    datasets = ("daily",)

    def _post(self, client: httpx.Client, endpoint: str, headers: dict, **kwargs) -> dict:
        _PACER.wait("ifind_http", 120)
        try:
            reply = client.post(_API + endpoint, headers={"Content-Type": "application/json", "ifindlang": "cn", **headers},
                                follow_redirects=False, **kwargs)
        except httpx.HTTPError:
            raise SourceError(self.name, "network", "同花顺 HTTP 接口网络请求失败") from None
        return _response(reply, token_request=endpoint == "get_access_token")

    def _access_token(self, client: httpx.Client, refresh: str, *, expired: str = "") -> str:
        global _SESSION
        fingerprint = sha256(refresh.encode()).hexdigest()
        with _TOKEN_LOCK:
            if (self._client is None and _SESSION and _SESSION[0] == fingerprint
                    and _SESSION[2] > time.monotonic() and _SESSION[1] != expired):
                return _SESSION[1]
            payload = self._post(client, "get_access_token", {"refresh_token": refresh})
            data = payload.get("data")
            token = data.get("access_token") if isinstance(data, dict) else None
            if not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token):
                raise SourceError(self.name, "invalid_data", "同花顺 HTTP 未返回有效的 Access Token")
            if self._client is None:
                _SESSION = (fingerprint, token, time.monotonic() + 3600)
            return token

    def fetch(self, dataset: str, params=None) -> FetchResult:
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", "当前同花顺 HTTP 配置支持日线行情")
        params = params or {}
        refresh = resolve_secret(self.config, "refresh_token")
        if not re.fullmatch(r"[!-~]+", refresh):
            raise SourceError(self.name, "credential", "请配置已有同花顺 HTTP Refresh Token")
        symbols = _symbol_map(params)
        end = iso_date(params.get("end_date") or params.get("date") or cn_today())
        if not end:
            raise SourceError(self.name, "input", "请填写日线查询的结束日期")
        start = iso_date(params.get("start_date") or params.get("date") or (date.fromisoformat(end) - timedelta(days=14)))
        if not start or start > end:
            raise SourceError(self.name, "input", "请填写日线查询的开始日期和结束日期")
        if params.get("price_basis") not in (None, "", "raw"):
            raise SourceError(self.name, "input", "同花顺 HTTP 日线当前使用不复权口径")
        timeout = min(45.0, max(1.0, float(self.config.get("timeout", 20))))
        # The vendor's free historical endpoint allows 50,000 cells per call.
        calendar_days = 50_000 // (len(symbols) * len(_OHLC))
        chunk = timedelta(days=calendar_days - 1)
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        rows = []
        with (nullcontext(self._client) if self._client else httpx.Client(timeout=timeout)) as client:
            token = self._access_token(client, refresh)
            while first <= last:
                stop = min(first + chunk, last)
                body = {"codes": ",".join(symbols), "indicators": ",".join(_OHLC),
                        "startdate": first.isoformat(), "enddate": stop.isoformat(),
                        "functionpara": {"Interval": "D", "CPS": "1", "Currency": "YSHB", "Fill": "Omit"}}
                try:
                    payload = self._post(client, "cmd_history_quotation", {"access_token": token}, json=body)
                except SourceError as error:
                    if error.category != "token_expired":
                        raise
                    token = self._access_token(client, refresh, expired=token)
                    payload = self._post(client, "cmd_history_quotation", {"access_token": token}, json=body)
                rows.extend(_daily_rows(payload, symbols, body["startdate"], body["enddate"],
                                        index=params.get("asset_type") == "index"))
                first = stop + timedelta(days=1)
        delivered = {row["symbol"] for row in rows}
        missing = [{"symbol": symbol, "category": "empty"} for symbol in symbols.values() if symbol not in delivered]
        return self.result(rows, failed_symbols=missing, partial=bool(rows and missing), transport="http", price_basis="raw")
