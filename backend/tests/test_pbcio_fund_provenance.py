from app.custom.pbcio.service import ResearchService
from app.custom.pbcio.store import write_json


def test_unverified_and_revised_managers_use_one_effective_view(tmp_path):
    service = ResearchService(tmp_path)
    symbol = "000001.OF"
    service.store.publish("fund_profiles", "fuyao", [{"symbol": symbol, "name": "合成基金"}])
    service.store.publish("fund_managers", "fuyao", [
        {"symbol": symbol, "record_id": "old-current", "name": "经理甲", "begin_date": "2020-01-01",
         "temporal_status": "current", "date": "2022-01-10"},
        {"symbol": symbol, "record_id": "old-end", "name": "经理甲", "begin_date": "2020-01-01",
         "end_date": "2023-01-10", "temporal_status": "ended", "date": "2023-01-11"},
        {"symbol": symbol, "record_id": "unverified", "name": "经理乙", "begin_date": "2020-01-02",
         "temporal_status": "unverified", "date": "2025-01-11"},
        {"symbol": symbol, "record_id": "current", "name": "经理丙", "begin_date": "2023-01-11",
         "temporal_status": "current", "date": "2025-01-11"},
    ])
    service.fund_managers.refresh()
    item, = service.catalog(asset_type="fund")["items"]
    result = service.observations("fund_managers", symbol)
    assert item["manager"] == "经理丙"
    assert result["summary"]["current_managers"] == ["经理丙"]
    assert {row["name"]: row["appointment_state"] for row in result["rows"]} == {
        "经理甲": "historical", "经理乙": "unverified", "经理丙": "current",
    }
    assert len(result["rows"]) == 3
    previous = service.observations("fund_managers", symbol, filters={"manager_as_of": "2022-04-01"})
    assert previous["summary"]["current_managers"] == ["经理甲"]


def test_fund_manager_source_changes_are_reflected_in_catalogue_and_detail(tmp_path):
    service = ResearchService(tmp_path)
    symbol = "000001.OF"
    service.store.publish("fund_profiles", "wind", [{"symbol": symbol, "name": "合成基金"}])
    for source, name in [("wind", "风源经理"), ("fuyao", "扶摇经理")]:
        service.store.publish("fund_managers", source, [{
            "symbol": symbol, "record_id": source, "name": name,
            "date": "2025-01-11", "begin_date": "2024-01-11", "temporal_status": "current",
        }])
    item, = service.catalog(asset_type="fund")["items"]
    assert item["manager"] == ""
    assert service.observations("fund_managers", symbol)["available_sources"] == ["wind", "fuyao"]
    config = service.config()
    config["routes"][f"fund_managers:{symbol}"] = "wind"
    write_json(service.config_path, config)
    item, = service.catalog(asset_type="fund")["items"]
    assert (item["manager"], item["manager_source"]) == ("风源经理", "wind")
    detail = service.observations("fund_managers", symbol)
    assert detail["source"] == "wind" and detail["summary"]["current_managers"] == ["风源经理"]


def test_reported_secondary_fund_classification_is_available_in_detail_and_catalogue(tmp_path):
    service = ResearchService(tmp_path)
    symbol = "000001.OF"
    service.store.publish("fund_profiles", "wind", [{
        "symbol": symbol, "name": "合成基金", "category": "偏债混合型", "invest_type": "偏债混合型",
        "classification_basis": "wind_investment_type_secondary",
    }])
    row, = service.observations("fund_classifications", symbol)["rows"]
    item, = service.catalog(asset_type="fund", category="偏债混合型")["items"]
    assert row["category"] == item["category"] == "偏债混合型"
    assert row["source"] == item["classification_source"] == "wind"
    assert item["classification_status"] == "detailed_published"
    assert not item.get("invest_type")

    service.store.publish("fund_classifications", "eastmoney", [{
        "symbol": symbol, "category": "混合型-偏债", "classification_provider": "东方财富基金分类",
    }])
    item, = service.catalog(asset_type="fund")["items"]
    row, = service.observations("fund_classifications", symbol)["rows"]
    assert row["category"] == item["category"] == "混合型-偏债"
    assert row["source"] == item["classification_source"] == "eastmoney"
