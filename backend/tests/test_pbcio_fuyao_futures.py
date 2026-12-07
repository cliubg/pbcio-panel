from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from app import secrets_store
from app.custom.pbcio.service import ResearchService
from app.data_providers.pbcio import SourceError, create_provider, fuyao_futures
from app.services.source_credentials import resolve_credentials


def test_futures_research_connection_reuses_the_native_key(tmp_path):
    service = ResearchService(tmp_path)
    spec = next(row for row in service.source_specs() if row["name"] == "fuyao")
    secrets_store.save({"fuyao_api_key": "native-fixture-key"}, data_dir=tmp_path)
    service.configure_source("fuyao", {}, True)
    saved = service.config()["sources"]["fuyao"]
    assert resolve_credentials(spec, saved, tmp_path)["api_key"] == "native-fixture-key"
    assert not saved.get("credential_refs")
    assert "native-fixture-key" not in str(service.sources())
    with pytest.raises(ValueError, match="原数据源卡片"):
        service.configure_source("fuyao", {"api_key": "some-other-fixture"}, True)


def test_actual_contract_and_designated_index_preserve_date_and_missing_settlement(monkeypatch):
    monkeypatch.setattr(fuyao_futures._PACER, "wait", lambda *_: None)
    observed = []
    ts = int(datetime(2026, 12, 4, tzinfo=ZoneInfo("Asia/Shanghai")).timestamp() * 1000)

    def respond(request):
        assert request.headers["X-api-key"] == "native-fixture-key"
        path = request.url.path
        observed.append(path)
        if path.endswith("/search"):
            data = {"item": [{
                "ticker": "IF2612", "thscode": "IF2612.CFE", "name": "样本合约",
                "asset_type": "futures", "exchange": "CFFEX",
                "list_date": "2026-04-20", "last_trade_date": "2026-12-18",
            }]}
        elif path.startswith("/api/futures/"):
            assert request.url.params["thscode"] == "IF2612.CFE"
            data = {"thscode": "IF2612.CFE", "interval": "1d",
                    "item": [{"timestamp": ts, "close_price": 3940}]}
        else:
            assert request.url.params["thscode"] == "000300.SH"
            data = {"thscode": "000300.SH", "interval": "1d",
                    "item": [{"date_ms": ts, "close_price": 3980}]}
        return httpx.Response(200, json={"code": 0, "data": data})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = create_provider("fuyao", {"api_key": "native-fixture-key"}, client=client)
        profile, = adapter.fetch("futures_contracts", {"symbol": "IF2612.CFX"}).rows
        price, = adapter.fetch("futures_daily", {"symbol": "IF2612.CFX", "date": "2026-12-04"}).rows
        spot, = adapter.fetch("daily", {"symbol": "000300.SH", "date": "2026-12-04"}).rows
        with pytest.raises(SourceError, match="实际合约"):
            adapter.fetch("futures_daily", {"symbol": "IF.L8", "date": "2026-12-04"})
    assert profile["date"] == profile["list_date"] == "2026-04-20"
    assert profile["last_trade_date"] == "2026-12-18" and profile["symbol"] == "IF2612.CFX"
    assert price["date"] == spot["date"] == "2026-12-04"
    assert price["price_basis"] == "raw" and price["settle"] is None
    assert spot["price_basis"] == "price_index" and price["close"] - spot["close"] == -40
    assert observed == ["/api/meta/tickers/search", "/api/meta/tickers/search", "/api/futures/prices/daily",
                        "/api/a-share-index/prices/historical"]
