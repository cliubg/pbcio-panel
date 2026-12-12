"""CMD-DATA-01 商品数据线：四条现货序列的目录身份、真实回执与补数计划。"""

from __future__ import annotations

import json

import httpx

from app.custom.pbcio.service import ResearchService
from app.custom.pbcio.source_catalog import ResearchSourceCatalog
from app.data_providers.pbcio import create_provider
from app.data_providers.pbcio.eia import spot_definitions
from app.data_providers.pbcio.tushare import fx_spot_definitions
from app.extensions import DataSourceCatalogContext

SPOT_SYMBOLS = ["DCOILWTICO", "DCOILBRENTEU", "XAUUSD.FXCM", "XAGUSD.FXCM"]


def _catalog(service: ResearchService) -> dict:
    return service.commodity_series_catalog()


def _by_symbol(catalog: dict) -> dict[str, dict]:
    return {row["symbol"]: row for row in catalog["series"]}


def _publish(service: ResearchService, source: str, symbol: str, value: float) -> None:
    service.store.publish("series", source, [{
        "symbol": symbol, "date": "2026-12-11", "value": value,
        "unit": "USD/barrel" if source == "eia" else "USD/oz",
    }])


def _receipt(service: ResearchService, source: str, payload: dict) -> None:
    service._source_health(source, "series", payload)


def test_catalog_returns_four_spot_series_with_identity_and_empty_state(tmp_path):
    service = ResearchService(tmp_path)
    catalog = _catalog(service)
    rows = catalog["series"]

    assert [row["symbol"] for row in rows] == SPOT_SYMBOLS
    assert catalog["dataset"] == "series" and catalog["scope"] == "commodity_spot"

    by_symbol = _by_symbol(catalog)
    assert {by_symbol["DCOILWTICO"]["unit"], by_symbol["DCOILBRENTEU"]["unit"]} == {"USD/barrel"}
    assert {by_symbol["XAUUSD.FXCM"]["unit"], by_symbol["XAGUSD.FXCM"]["unit"]} == {"USD/oz"}
    assert by_symbol["DCOILWTICO"]["quote_identity"] == "现货"
    assert by_symbol["XAUUSD.FXCM"]["quote_identity"] == "现货买入报价（bid）"
    assert by_symbol["XAGUSD.FXCM"]["quote_identity"] == "现货买入报价（bid）"
    assert {row["source"] for row in rows if row["symbol"].startswith("DCOIL")} == {"eia"}
    assert {row["source"] for row in rows if row["symbol"].endswith(".FXCM")} == {"tushare"}
    assert by_symbol["DCOILWTICO"]["source_display_name"] == "美国能源信息署"
    assert by_symbol["XAUUSD.FXCM"]["source_display_name"] == "Tushare"
    assert all(row["frequency"] == "daily" for row in rows)

    # 无数据即空态：不补造行、不伪造 coverage。
    for row in rows:
        assert row["latest_observed_date"] is None
        assert row["coverage"] == {}
        assert row["status"] == "fail"
        assert row["status_reason"]


def test_catalog_keeps_wti_brent_gold_silver_labels_apart(tmp_path):
    service = ResearchService(tmp_path)
    by_symbol = _by_symbol(_catalog(service))

    assert "WTI" in by_symbol["DCOILWTICO"]["name"]
    assert "Brent" in by_symbol["DCOILBRENTEU"]["name"]
    assert "黄金" in by_symbol["XAUUSD.FXCM"]["name"]
    assert "白银" in by_symbol["XAGUSD.FXCM"]["name"]
    for symbol in ("XAUUSD.FXCM", "XAGUSD.FXCM"):
        assert "WTI" not in by_symbol[symbol]["name"] and "Brent" not in by_symbol[symbol]["name"]
    for symbol in ("DCOILWTICO", "DCOILBRENTEU"):
        assert "黄金" not in by_symbol[symbol]["name"] and "白银" not in by_symbol[symbol]["name"]

    payload = json.dumps(_catalog(service), ensure_ascii=False)
    for forbidden in ("LBMA", "定盘价", "期货结算", "结算价"):
        assert forbidden not in payload
    # 跨品种不作单位换算后的高低结论：目录只给各自单位，不产出比较字段。
    for row in _catalog(service)["series"]:
        for key in ("rank", "comparison", "relative_value", "higher", "lower", "normalized_unit"):
            assert key not in row


def test_catalog_reports_published_coverage_and_matching_receipts(tmp_path):
    service = ResearchService(tmp_path)
    _publish(service, "eia", "DCOILWTICO", 70.5)
    _publish(service, "eia", "DCOILBRENTEU", 74.25)
    _receipt(service, "eia", {"status": "succeeded", "rows_received": 2, "checked_at": "2026-12-12T00:00:00+00:00"})
    _publish(service, "tushare", "XAUUSD.FXCM", 3728.7)
    _receipt(service, "tushare", {
        "status": "succeeded", "rows_received": 1, "requested_symbol": "XAUUSD.FXCM",
        "checked_at": "2026-12-12T00:00:00+00:00",
    })

    rows = _by_symbol(_catalog(service))
    for symbol in ("DCOILWTICO", "DCOILBRENTEU"):
        assert rows[symbol]["status"] == "ok"
        assert rows[symbol]["status_reason"] is None
        assert rows[symbol]["latest_observed_date"] == "2026-12-11"
        assert rows[symbol]["coverage"]["rows"] == 1
    assert rows["XAUUSD.FXCM"]["status"] == "ok"
    assert rows["XAUUSD.FXCM"]["latest_observed_date"] == "2026-12-11"

    # 金银未就绪不阻断 WTI/Brent：白银逐序列独立回执，且不伪造覆盖。
    assert rows["XAGUSD.FXCM"]["status"] == "fail"
    assert "XAUUSD.FXCM" in rows["XAGUSD.FXCM"]["status_reason"]
    assert rows["XAGUSD.FXCM"]["latest_observed_date"] is None
    assert rows["XAGUSD.FXCM"]["coverage"] == {}

    # 回执与真实文件内容一致。
    stored = json.loads((service.store.root / "source_health" / "tushare.json").read_text(encoding="utf-8"))
    assert rows["XAUUSD.FXCM"]["receipt"] == stored["series"]
    assert rows["XAGUSD.FXCM"]["receipt"] == stored["series"]


def test_catalog_marks_missing_and_failed_receipts_without_fabricating_coverage(tmp_path):
    service = ResearchService(tmp_path)
    _publish(service, "eia", "DCOILWTICO", 70.5)
    _receipt(service, "tushare", {
        "status": "failed", "error_category": "identity", "error": "该 ts_code 查无数据",
        "requested_symbol": "XAGUSD.FXCM",
    })

    rows = _by_symbol(_catalog(service))
    assert rows["DCOILWTICO"]["status"] == "partial"
    assert "缺少 series 的 source-health 回执" in rows["DCOILWTICO"]["status_reason"]
    assert rows["DCOILWTICO"]["coverage"]["rows"] == 1

    assert rows["DCOILBRENTEU"]["status"] == "fail"
    assert rows["DCOILBRENTEU"]["coverage"] == {}
    assert rows["XAUUSD.FXCM"]["status"] == "fail"
    assert "XAGUSD.FXCM" in rows["XAUUSD.FXCM"]["status_reason"]
    assert rows["XAGUSD.FXCM"]["status"] == "fail"
    assert "该 ts_code 查无数据" in rows["XAGUSD.FXCM"]["status_reason"]


def test_source_catalog_choices_carry_series_metadata_without_mixed_symbols(tmp_path):
    service = ResearchService(tmp_path)
    _publish(service, "eia", "DCOILWTICO", 70.5)
    _receipt(service, "eia", {"status": "succeeded", "rows_received": 1})

    sources = {
        item["name"]: item
        for item in ResearchSourceCatalog().list_sources(
            DataSourceCatalogContext(api_version=1, data_dir=tmp_path)
        )
    }
    eia_choices = sources["eia"]["dataset_choices"]["series"]
    tushare_choices = sources["tushare"]["dataset_choices"]["series"]

    assert [choice["symbol"] for choice in eia_choices] == ["DCOILWTICO", "DCOILBRENTEU"]
    assert [choice["symbol"] for choice in tushare_choices] == ["XAUUSD.FXCM", "XAGUSD.FXCM"]
    assert all(choice["unit"] == "USD/barrel" for choice in eia_choices)
    assert all(choice["unit"] == "USD/oz" for choice in tushare_choices)
    assert eia_choices[0]["quote_identity"] == "现货"
    assert tushare_choices[0]["quote_identity"] == "现货买入报价（bid）"
    assert eia_choices[0]["source_display_name"] == "美国能源信息署"
    assert tushare_choices[0]["source_display_name"] == "Tushare"
    assert eia_choices[0]["latest_observed_date"] == "2026-12-11"
    assert eia_choices[0]["status"] == "ok"
    assert tushare_choices[0]["status"] == "fail"
    assert "WTI" in eia_choices[0]["label"] and "黄金" not in eia_choices[0]["label"]
    assert "白银" in tushare_choices[1]["label"] and "Brent" not in tushare_choices[1]["label"]
    # 目录里非商品序列不受本次商品目录回执影响（fed_h10 的单位来自外汇自身声明，非商品单位）。
    assert sources["fed_h10"]["dataset_choices"]["series"][0].get("unit") not in {"USD/barrel", "USD/oz"}


def test_tushare_fx_spot_rows_declare_bid_spot_identity(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["api_name"] == "fx_daily"
        return httpx.Response(200, json={
            "code": 0,
            "data": {
                "fields": ["ts_code", "trade_date", "bid_close"],
                "items": [["XAUUSD.FXCM", "20261211", 3728.7]],
            },
        })

    source = create_provider(
        "tushare", {"token": "test", "min_interval": 0},
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    rows = source.fetch("series", {"symbol": "XAUUSD.FXCM"}).rows
    assert rows[0]["symbol"] == "XAUUSD.FXCM"
    assert rows[0]["unit"] == "USD/oz"
    assert rows[0]["quote_side"] == "bid"
    assert rows[0]["price_basis"] == "spot"
    assert rows[0]["currency"] == "USD"
    assert rows[0]["value"] == 3728.7

    unknown = source.fetch("series", {"symbol": "EURUSD.FXCM"}).rows
    assert unknown[0]["unit"] == "price"
    assert "price_basis" not in unknown[0]


def test_provider_definitions_declare_spot_units():
    eia_rows = {row["symbol"]: row for row in spot_definitions()}
    assert set(eia_rows) == {"DCOILWTICO", "DCOILBRENTEU"}
    assert all(row["unit"] == "USD/barrel" for row in eia_rows.values())
    assert all(row["price_basis"] == "spot" and row["quote_identity"] == "现货" for row in eia_rows.values())
    assert all(row["frequency"] == "daily" for row in eia_rows.values())

    fx_rows = {row["symbol"]: row for row in fx_spot_definitions()}
    assert set(fx_rows) == {"XAUUSD.FXCM", "XAGUSD.FXCM"}
    assert all(row["unit"] == "USD/oz" for row in fx_rows.values())
    assert all(row["quote_side"] == "bid" and row["price_basis"] == "spot" for row in fx_rows.values())


def test_commodity_series_plans_cover_four_series_and_stay_paused_until_enabled(tmp_path):
    service = ResearchService(tmp_path)

    def commodity_plans():
        return {
            plan["request"]["params"]["symbol"]: plan
            for plan in service.effective_schedules()
            if plan["request"].get("dataset") == "series"
            and plan["request"].get("source") in {"eia", "tushare"}
        }

    # 与 continuous 计划同一门槛：来源尚未配置时不注入计划。
    assert commodity_plans() == {}

    service.configure_source("eia", {}, True)
    service.configure_source("tushare", {}, True)
    plans = commodity_plans()
    assert set(plans) == set(SPOT_SYMBOLS)
    assert all(plan["enabled"] is True for plan in plans.values())
    assert plans["XAUUSD.FXCM"]["request"]["params"]["rolling_days"] == 30
    assert plans["DCOILWTICO"]["request"]["params"] == {"symbol": "DCOILWTICO"}

    service.configure_source("tushare", {}, False)
    plans = commodity_plans()
    assert plans["XAUUSD.FXCM"]["enabled"] is False
    assert plans["DCOILWTICO"]["enabled"] is True

    # 计划写回配置后不重复注入。
    service.set_schedules(list(service.effective_schedules()))
    assert set(commodity_plans()) == set(SPOT_SYMBOLS)
