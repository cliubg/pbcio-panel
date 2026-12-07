"""Run the configured Choice EMQuantAPI SDK in its own interpreter."""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import sys
import tempfile
from pathlib import Path
from typing import Any


def _sdk_worker(request: dict[str, Any]) -> dict[str, Any]:
    sdk_path = request["sdk_path"]
    credentials = request["credentials"]
    params = request["params"]
    definition = request["definition"]
    # The vendor discovers its native library through EmQuantAPI.pth. Register
    # it for this worker only, without changing the user's Python installation.
    with tempfile.TemporaryDirectory(prefix="pbcio-choice-") as directory:
        registration = Path(directory) / "site-packages"
        registration.mkdir()
        (registration / "EmQuantAPI.pth").write_text(sdk_path, encoding="utf-8")
        sys.path.insert(0, str(registration))
        sys.path.insert(0, sdk_path)
        sdk = importlib.import_module("EmQuantAPI").c
        return _query_sdk(sdk, credentials, params, definition)


def _query_sdk(sdk, credentials: dict, params: dict, definition: dict) -> dict[str, Any]:
    api_key = credentials["api_key"]
    username = credentials["username"]
    password = credentials["password"]
    if any(any(delimiter in value for delimiter in ",\r\n") for value in (api_key, username, password)):
        return {"ok": False, "error_code": "invalid_credential_format"}
    options = "ForceLogin=0,RecordLoginInfo=0"
    if api_key:
        options += f",api_key={api_key}"
    elif username and password:
        options += f",UserName={username},Password={password}"
    login = sdk.start(options, lambda *args: 1, lambda *args: None)
    if login.ErrorCode:
        return {"ok": False, "error_code": login.ErrorCode}
    try:
        method = definition.get("method")
        code = params.get("native_symbol") or params.get("symbol") or definition.get("code")
        codes = ",".join(params["symbols"]) if params.get("symbols") else str(code)
        fields = str(definition.get("fields") or "")
        query_options = str(definition.get("options") or "Ispandas=0")
        if method == "csd":
            response = sdk.csd(
                codes, fields, params.get("start_date"), params.get("end_date"), query_options,
            )
        elif method == "css":
            response = sdk.css(codes, fields, query_options)
        elif method == "edb":
            response = sdk.edb(
                codes, f"StartDate={params.get('start_date')},EndDate={params.get('end_date')},Ispandas=0",
            )
        else:
            return {"ok": False, "error_code": "unsupported_read_query"}
        if response.ErrorCode:
            return {"ok": False, "error_code": response.ErrorCode}
        return {"ok": True, "payload": {
            key: getattr(response, key, None) for key in ("Codes", "Indicators", "Dates", "Data")
        }}
    finally:
        sdk.stop()


if __name__ == "__main__":
    try:
        incoming = json.load(sys.stdin)
        with contextlib.redirect_stdout(io.StringIO()):
            result = _sdk_worker(incoming)
    except Exception as exc:  # noqa: BLE001 — SDK worker must return a credential-safe receipt.
        result = {"ok": False, "error_type": type(exc).__name__}
    print("PBCIO_RESULT=" + json.dumps(result, default=str, ensure_ascii=False))
