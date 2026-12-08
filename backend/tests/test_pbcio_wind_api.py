from pathlib import Path

import httpx
import pytest

from app.data_providers.pbcio import SourceError, create_provider, wind


def client_for(monkeypatch, payload, requests=None):
    monkeypatch.setattr(wind._PACER, "wait", lambda *_: None)

    def handler(request):
        import json

        body = json.loads(request.content)
        if requests is not None:
            requests.append((request.url.host, request.url.path, request.headers.get("Authorization"), body))
        if body["method"] == "initialize":
            result = {"protocolVersion": "2025-03-26"}
        else:
            answer = payload(body["params"]["arguments"]) if callable(payload) else payload
            result = {"content": [{"type": "text", "text": json.dumps(answer, ensure_ascii=False)}]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "result": result})

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("date_label", ["日期", "实际净值观察日"])
def test_wind_fund_nav_uses_the_observation_date_not_a_latest_fund_date(tmp_path, monkeypatch, date_label):
    rows = {
        "columns": [{"name": field} for field in (
            "Wind代码", "基金净值日期", "2026年12月1日每日的单位净值", date_label,
            "2026年12月1日每日的累计单位净值", "累计单位净值时间", "单位净值币种_2",
            "2026年12月1日的单位净值币种",
        )] + [{"name": "单位净值披露首日", "type": "date"}],
        "rows": [["000001.OF", "2026-12-04", 1.20, "2026-12-01", 1.40, "2026-12-01", "人民币元", "CNY", "2010-08-20"]],
    }
    reference = Path(tmp_path) / "wind-config"
    reference.write_text("WIND_API_KEY=fixture-token\n")
    calls = []
    source = create_provider("wind", {"credential_file": str(reference)}, client=client_for(
        monkeypatch, {"data": {"data": [rows]}, "error": None}, calls,
    ))
    result = source.fetch("fund_nav", {"symbol": "000001.OF", "date": "2026-12-01"})
    assert len(result.rows) == 1
    assert result.rows[0]["date"] == "2026-12-01"
    assert result.rows[0]["value"] == 1.2 and result.rows[0]["accum_nav"] == 1.4
    assert result.rows[0]["currency"] == "CNY"
    assert [c[3]["method"] for c in calls] == ["initialize", "tools/call"]
    assert all(c[0] == "mcp.wind.com.cn" and c[2] == "Bearer fixture-token" for c in calls)
    rows["rows"][0][7] = "USD"
    with pytest.raises(SourceError, match="币种不一致"):
        source.fetch("fund_nav", {"symbol": "000001.OF", "date": "2026-12-01"})


@pytest.mark.parametrize(("symbol", "vendor_symbol"), [("DEMO.US", "DEMO.O"), ("DEMO.B.US", "DEMO.B.N")])
def test_wind_us_kline_retains_symbol_currency_and_adjustment_basis(monkeypatch, symbol, vendor_symbol):
    payload = {"data": {
        "windcode": vendor_symbol,
        "columns": [
            {"name": "TIME"}, {"name": "OPEN"}, {"name": "HIGH"}, {"name": "LOW"}, {"name": "MATCH"},
        ],
        "rows": [["2026-12-03T00:00:00-05:00", "23.00", "24.00", "22.00", "23.50"]],
    }, "error": None}
    source = create_provider("wind", {"api_key": "fixture-token"}, client=client_for(monkeypatch, payload))
    result = source.fetch("daily", {"symbol": symbol, "date": "2026-12-03"})
    row, = result.rows
    assert (row["symbol"], row["native_symbol"], row["date"]) == (symbol, vendor_symbol, "2026-12-03")
    assert (row["currency"], row["price_basis"], row["close"]) == ("USD", "qfq", 23.5)
    payload["data"]["windcode"] = "OTHER.O"
    with pytest.raises(SourceError) as error:
        source.fetch("daily", {"symbol": symbol, "date": "2026-12-03"})
    assert error.value.category == "symbol_mismatch"


def test_wind_classifies_a_business_level_qps_failure_as_a_retryable_limit(monkeypatch):
    source = create_provider("wind", {"api_key": "fixture-token"}, client=client_for(monkeypatch, {
        "data": None, "error": {"message": "当前套餐每秒调用频率（QPS）超过限制"},
    }))
    with pytest.raises(SourceError) as error:
        source.fetch("daily", {"symbol": "000300.SH", "asset_type": "index", "date": "2026-12-03"})
    assert error.value.category == "rate_limit" and error.value.retry_after == 5


def test_wind_symbol_group_keeps_successful_rows_and_defers_remaining_calls_on_rate_limit(monkeypatch):
    attempted = []

    def answer(args):
        symbol = args["windcode"]
        attempted.append(symbol)
        if symbol == "000905.SH":
            return {"error": {"message": "当前套餐每秒调用频率（QPS）超过限制"}}
        return {"data": {"windcode": symbol, "columns": [{"name": "TIME"}, {"name": "MATCH"}],
                         "rows": [["2026-12-03", 4200]]}}

    source = create_provider("wind", {"api_key": "fixture-token"}, client=client_for(monkeypatch, answer))
    result = source.fetch("daily", {
        "symbols": ["000300.SH", "000300.SH", "000905.SH", "000852.SH"], "date": "2026-12-03",
        "asset_type": "index",
    })
    assert attempted == ["000300.SH", "000905.SH"]
    assert [row["symbol"] for row in result.rows] == ["000300.SH"]
    assert result.metadata["partial"] is True
    assert result.metadata["failed_symbols"][0]["category"] == "rate_limit"
    assert result.metadata["deferred_symbols"] == ["000852.SH"]
@pytest.mark.parametrize("symbol", ["510300.SH", "159915.SZ", "000001.OF"])
def test_wind_fund_profile_accepts_registered_market_code_and_keeps_classification_separate(monkeypatch, symbol):
    from app.data_providers.pbcio.wind import WindProvider

    names = ["Wind代码", "证券简称", "投资类型_二级分类", "基金管理人", "现任基金经理姓名", "现任基金经理任职日期"]

    def call(_self, server, tool, params):
        assert server == "fund_data" and tool == "get_fund_info" and symbol in params["question"]
        return [{"columns": [{"name": label} for label in names],
                 "rows": [[symbol, "合成基金", "偏债混合型", "测试机构", "经理甲", "2024-01-01"]]}]

    monkeypatch.setattr(WindProvider, "_call", call)
    provider = WindProvider()
    profile, = provider.fetch("fund_profiles", {"symbol": symbol, "date": "2026-01-11"}).rows
    assert profile["symbol"] == symbol and profile["category"] == "偏债混合型"
    assert "invest_type" not in profile
    tenure, = provider.fetch("fund_managers", {"symbol": symbol, "date": "2026-01-11"}).rows
    assert (tenure["symbol"], tenure["temporal_status"], tenure["date_role"]) == (symbol, "current", "profile_as_of")


def test_wind_reported_current_names_do_not_inherit_an_unpaired_start_date(tmp_path, monkeypatch):
    from app.custom.pbcio.service import ResearchService

    symbol = "180101.SZ"
    names = ["Wind代码", "2026年1月11日现任基金经理姓名", "2026年1月11日现任基金经理任职日期"]
    monkeypatch.setattr(wind.WindProvider, "_call", lambda *_: [{
        "columns": [{"name": label} for label in names],
        "rows": [[symbol, "经理甲、经理乙、经理丙", "2024-01-01"]],
    }])
    provider = wind.WindProvider()
    result = provider.fetch("fund_managers", {"symbol": symbol, "date": "2026-01-11"})
    assert len(result.rows) == 3 and all(row["begin_date"] is None for row in result.rows)
    service = ResearchService(tmp_path)
    service.store.publish("catalog", "example", [{"symbol": symbol, "name": "合成REIT", "market": "CN", "asset_type": "fund"}])
    service.store.publish("fund_managers", "wind", result.rows)
    service.fund_managers.refresh()
    item, = service.catalog(asset_type="fund")["items"]
    detail = service.observations("fund_managers", symbol, filters={"manager_as_of": "2026-01-11"})
    assert set(detail["summary"]["current_managers"]) == {"经理甲", "经理乙", "经理丙"}
    assert item["manager"] == "、".join(detail["summary"]["current_managers"])
    assert detail["summary"]["current_appointments_without_verified_start"] == 3
    with pytest.raises(SourceError, match="观察日"):
        provider.fetch("fund_managers", {"symbol": symbol, "date": "2026-01-12"})
