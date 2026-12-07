"""Adapt the shared HTTP transport to the independent engine error contract."""

from pbcio_host_core.custom_http.transport import DAILY_FIELDS as DAILY_FIELDS
from pbcio_host_core.custom_http.transport import HTTPSourceClient
from tivelo_contracts.errors import ErrorCode, TiveloError


class CheckedHTTPClient(HTTPSourceClient):
    def _error(self, code: str, message: str, *, retry_after: float | None = None) -> Exception:
        return TiveloError(ErrorCode(code), message, retry_after=retry_after)


CheckedDailyClient = CheckedHTTPClient
