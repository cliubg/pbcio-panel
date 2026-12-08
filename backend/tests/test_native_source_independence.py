"""Ordinary source reads run with the separately licensed engines unavailable."""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest


@pytest.mark.parametrize("block_engines", [False, True])
def test_saved_native_source_clients_read_without_engine_packages(tmp_path, block_engines):
    backend = Path(__file__).resolve().parents[1]
    script = textwrap.dedent(
        """
        import importlib.abc
        import sys
        from datetime import datetime
        from types import SimpleNamespace

        import httpx

        class EnginesUnavailable(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if fullname.startswith("tivelo_"):
                    raise ModuleNotFoundError(f"Engine not installed: {fullname}", name=fullname)

        if sys.argv[1] == "True":
            assert not any(name.startswith("tivelo_") for name in sys.modules)
            sys.meta_path.insert(0, EnginesUnavailable())

        from app.plugins.fuyao.client import FuyaoClient
        from app.plugins.tdxquant.client import TdxQuantClient, TdxQuantRateLimitError

        def fuyao_reply(request):
            assert request.url.path == "/api/a-share/prices/historical"
            assert request.url.params["adjust"] == "none"
            assert request.headers["X-api-key"] == "saved-test-fuyao-key"
            return httpx.Response(200, json={"code": 0, "data": {"item": [{"close_price": 12.34}]}})

        http = httpx.Client
        try:
            httpx.Client = lambda **kw: http(**kw, transport=httpx.MockTransport(fuyao_reply))
            fuyao = FuyaoClient("saved-test-fuyao-key")
            try:
                assert fuyao.historical_kline("000001.SZ", 1, 2) == [{"close_price": 12.34}]
            finally:
                fuyao.close()
        finally:
            httpx.Client = http

        def tdx_reply(symbol, start, end, period, adjust, count):
            assert (symbol, start, end, period, adjust, count) == (
                "000001.SZ", "", "2026-12-04 14:59:00", "1m", "none", 1,
            )
            return {"Value": {"Close": [12.34]}}

        tdx = TdxQuantClient.__new__(TdxQuantClient)
        native = SimpleNamespace(get_his_dats=tdx_reply)
        tdx._native_cls = SimpleNamespace(get_instance=lambda: native)
        tdx._tqs = SimpleNamespace(_clean=lambda message: message)
        assert tdx.his_dats("000001.SZ", datetime(2026, 12, 4, 14, 59), 1, "1m") == {
            "Close": [12.34],
        }
        native.get_his_dats = lambda *args: {"ErrorId": 1, "Error": "请求频繁"}
        try:
            tdx.his_dats("000001.SZ", datetime(2026, 12, 4, 14, 59), 1, "1m")
        except TdxQuantRateLimitError:
            pass
        else:
            raise AssertionError("An explicit rate limit must remain an error")
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script, str(block_engines)],
        cwd=backend,
        env={**os.environ, "DATA_DIR": str(tmp_path), "PYTHONPATH": os.pathsep.join(sys.path)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
