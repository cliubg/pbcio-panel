"""Normalized source contracts for the PBCIO research datasets."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import httpx

# Third-party HTTP INFO logs include full query URLs (FRED/EIA API keys).
# Source status and retries are reported through credential-safe receipts instead.
for _logger_name in ("httpx", "httpcore"):
    _logger = logging.getLogger(_logger_name)
    if _logger.level < logging.WARNING:
        _logger.setLevel(logging.WARNING)


class SourceError(RuntimeError):
    """Safe, structured source failure. Credentials and response bodies stay private."""

    def __init__(
        self,
        source: str,
        category: str,
        message: str,
        *,
        retry_after: float | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.source = source
        self.category = category
        self.retry_after = retry_after
        self.details = details


def fund_operation_type(value: Any) -> str | None:
    """Accept explicit operation labels, independently of asset class or style."""
    text = str(value or "").strip()
    if text.upper() in {"ETF", "LOF"}:
        return text.upper()
    return text if text in {"开放式", "封闭式", "契约型开放式", "契约型封闭式"} else None


@dataclass
class FetchResult:
    rows: list[dict[str, Any]]
    source: str
    metadata: dict[str, Any] = field(default_factory=dict)
    entity_metadata: dict[str, dict[str, Any]] = field(default_factory=dict)


def iso_date(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (datetime, date)):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    if len(text) == 8 and text.isdigit():
        return datetime.strptime(text, "%Y%m%d").date().isoformat()
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError as exc:
        raise ValueError("Invalid source observation date") from exc


def numeric(value: Any) -> float | None:
    if value is None or value in ("", ".", "-", "--"):
        return None
    import math

    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def resolve_secret(config: dict[str, Any], field_name: str) -> str:
    """Resolve a literal, environment name or explicit existing Keychain reference."""
    configured = config.get(field_name)
    if configured:
        return str(configured).strip()
    env_name = config.get(f"{field_name}_env")
    if env_name:
        configured = os.environ.get(str(env_name))
        if configured:
            return configured.strip()
    service = config.get(f"{field_name}_keychain_service")
    account = config.get(f"{field_name}_keychain_account")
    if service and account:
        try:
            result = subprocess.run(
                [
                    "/usr/bin/security", "find-generic-password",
                    "-s", str(service), "-a", str(account), "-w",
                ],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        if result.returncode == 0:
            return result.stdout.strip()
    return ""


class ResearchProvider:
    """Common HTTP behavior only; dataset meaning is defined by each provider."""

    name = "research"
    datasets: tuple[str, ...] = ()
    valuation_markets: tuple[str, ...] = ()
    valuation_categories: tuple[str, ...] = ()
    minimum_interval = 0.15
    http_backend = "httpx"

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self.config = dict(config or {})
        self._client = client
        self._lock = threading.Lock()
        self._last_request = 0.0

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", f"{self.name} 不提供该数据集")
        raise NotImplementedError

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        interval = max(0.0, float(self.config.get("min_interval", self.minimum_interval)))
        timeout = min(45.0, max(1.0, float(self.config.get("timeout", 20))))
        retries = min(2, max(0, int(self.config.get("retries", 1))))
        headers = {
            "User-Agent": str(self.config.get("user_agent") or "PBCIO research data client"),
            "Accept": "application/json,text/csv,application/xml,text/html;q=0.9,*/*;q=0.5",
            **kwargs.pop("headers", {}),
        }
        for attempt in range(retries + 1):
            with self._lock:
                delay = interval - (time.monotonic() - self._last_request)
                if delay > 0:
                    time.sleep(min(delay, 30.0))
                self._last_request = time.monotonic()
            try:
                if self._client is not None:
                    response = self._client.request(
                        method, url, headers=headers, timeout=timeout, **kwargs,
                    )
                elif self.http_backend == "urllib":
                    response = self._urllib_request(method, url, headers, timeout, kwargs)
                elif self.http_backend == "curl":
                    response = self._curl_request(method, url, headers, timeout, kwargs)
                else:
                    with httpx.Client(timeout=timeout, follow_redirects=True) as session:
                        response = session.request(method, url, headers=headers, **kwargs)
            except httpx.HTTPError:
                if attempt < retries:
                    time.sleep(min(2.0 ** attempt, 8))
                    continue
                raise SourceError(self.name, "network", f"{self.name} 网络请求失败") from None
            status = response.status_code
            if 200 <= status < 300:
                return response
            retry_after = numeric(response.headers.get("Retry-After"))
            if status in (429, 500, 502, 503, 504) and attempt < retries:
                if retry_after is not None and retry_after > 30:
                    raise SourceError(
                        self.name, "rate_limit", f"{self.name} 请求限流，稍后重试",
                        retry_after=retry_after,
                    )
                time.sleep(max(0.0, retry_after if retry_after is not None else 2.0 ** attempt))
                continue
            category = "permission" if status in (401, 403) else "http"
            if status == 429:
                category = "rate_limit"
            raise SourceError(
                self.name, category, f"{self.name} 返回 HTTP {status}",
                retry_after=retry_after,
            )
        raise SourceError(self.name, "network", f"{self.name} 请求未完成")

    def get_json(self, url: str, **kwargs: Any) -> Any:
        response = self.request("GET", url, **kwargs)
        try:
            return response.json()
        except ValueError:
            raise SourceError(self.name, "invalid_data", f"{self.name} 返回格式不正确") from None

    @staticmethod
    def _urllib_request(
        method: str, url: str, headers: dict[str, str], timeout: float,
        kwargs: dict[str, Any],
    ) -> httpx.Response:
        """Some official EDGAR endpoints require the standard HTTP negotiation."""
        if kwargs.get("params"):
            url += ("&" if "?" in url else "?") + urlencode(kwargs["params"], doseq=True)
        body = None
        if "json" in kwargs:
            body = json.dumps(kwargs["json"]).encode("utf-8")
            headers = {"Content-Type": "application/json", **headers}
        request = Request(url, data=body, headers=headers, method=method)
        try:
            with urlopen(request, timeout=timeout) as response:
                return httpx.Response(
                    response.status, content=response.read(), headers=dict(response.headers),
                )
        except HTTPError as exc:
            return httpx.Response(exc.code, content=b"", headers=dict(exc.headers))
        except (URLError, OSError):
            raise httpx.TransportError("Official source connection failed") from None

    @staticmethod
    def _curl_request(
        method: str, url: str, headers: dict[str, str], timeout: float,
        kwargs: dict[str, Any],
    ) -> httpx.Response:
        """Use the native verified transport for sites with incomplete issuer chains."""
        if kwargs.get("params"):
            url += ("&" if "?" in url else "?") + urlencode(kwargs["params"], doseq=True)
        # curl's config input keeps any header values out of the process arguments.
        def quoted(value: str) -> str:
            if "\n" in value or "\r" in value:
                raise ValueError("Invalid HTTP configuration value")
            return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

        config = [f"url = {quoted(url)}"]
        config.extend(f"header = {quoted(key + ': ' + value)}" for key, value in headers.items())
        if "json" in kwargs:
            config.append(f"data = {quoted(json.dumps(kwargs['json']))}")
        with tempfile.NamedTemporaryFile(prefix="pbcio-source-headers-") as temporary:
            try:
                result = subprocess.run(
                    [
                        "/usr/bin/curl", "--disable", "--silent", "--show-error",
                        "--location", "--max-time", str(timeout),
                        "--connect-timeout", str(min(timeout, 10)),
                        "--request", method, "--config", "-",
                        "--dump-header", temporary.name,
                        "--write-out", "\nPBCIO_HTTP_STATUS:%{http_code}",
                    ],
                    input="\n".join(config), capture_output=True, text=True,
                    timeout=timeout + 2, check=False,
                )
            except (OSError, subprocess.SubprocessError):
                raise httpx.TransportError("Native source connection failed") from None
            if result.returncode:
                raise httpx.TransportError("Native source connection failed") from None
            body, separator, status = result.stdout.rpartition("\nPBCIO_HTTP_STATUS:")
            if not separator or not status.strip().isdigit():
                raise httpx.TransportError("Native source response status missing")
            temporary.seek(0)
            header_text = temporary.read().decode("iso-8859-1")
        final_headers = {}
        for line in header_text.splitlines():
            if line.startswith("HTTP/"):
                final_headers = {}
            elif ":" in line:
                key, value = line.split(":", 1)
                final_headers[key.strip()] = value.strip()
        return httpx.Response(int(status.strip()), content=body.encode("utf-8"), headers=final_headers)

    def result(self, rows: list[dict[str, Any]], **metadata: Any) -> FetchResult:
        dates = sorted({str(row["date"]) for row in rows if row.get("date")})
        data = {
            "coverage_count": len({str(row["symbol"]) for row in rows if row.get("symbol")}),
            "rows": len(rows),
            **metadata,
        }
        if dates:
            data.setdefault("earliest_date", dates[0])
            data.setdefault("observed_until", dates[-1])
        return FetchResult(
            [{**row, "source": row.get("source", self.name)} for row in rows],
            self.name,
            data,
        )

