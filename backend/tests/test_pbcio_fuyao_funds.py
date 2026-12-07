from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.custom.pbcio.service import ResearchService
from app.data_providers.pbcio import SourceError, fuyao_funds


def _stamp(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=ZoneInfo("Asia/Shanghai")).timestamp() * 1000)


def test_fund_directory_pages_by_share_code_without_assuming_asset_subtype(monkeypatch):
    monkeypatch.setattr(fuyao_funds, "_PAGE_SIZE", 2)
    seen = []

    def query(path, params):
        assert path == "/api/meta/tickers/list" and params["limit"] == 2
        seen.append(params["offset"])
        if params["offset"] == 0:
            return {"item": [
                {"thscode": "000001.OF", "asset_type": "fund-otc", "name": "样本开放份额"},
                {"thscode": "510300.SH", "asset_type": "fund-etf", "name": "样本 ETF"},
            ]}
        return {"item": [{"thscode": "000001_1.OF", "asset_type": "fund-otc", "name": "源报扩展代码"}]}

    rows, info = fuyao_funds.fetch_fund_data(query, "catalog", {})
    assert seen == [0, 2] and info["replace_source"]
    assert [row["source_market"] for row in rows] == ["OTC", "E", "OTC"]
    assert [row["identifier_kind"] for row in rows] == ["share_code", "share_code", "provider_extended"]
    assert rows[0]["symbol"] != rows[2]["symbol"]
    assert all(row["asset_type"] == "fund" and "category" not in row for row in rows)


def test_fund_profile_uses_reported_manager_tenures_and_preserves_unknown_classification():
    def query(path, params):
        assert path == "/api/fund/profile/detail" and params["thscode"] == "110022.OF"
        return {"timestamp": _stamp("2026-12-07"), "item": [{
            "thscode": "110022.OF", "fund_name": "样本A", "mgmt_name": "样本管理人",
            "manager_name": "现任经理", "estab_date": _stamp("2010-08-20"),
            "manager_info": [
                {"manager_id": "old", "manager_name": "前经理", "start_date_ms": _stamp("2019-10-15"),
                 "end_date_ms": _stamp("2022-04-01")},
                {"manager_id": "new", "manager_name": "现任经理", "start_date_ms": _stamp("2022-04-02"),
                 "end_date_ms": 0},
            ],
        }]}

    rows, _ = fuyao_funds.fetch_fund_data(query, "fund_profiles", {"symbol": "110022.OF"})
    profile, = rows
    assert profile["found_date"] == "2010-08-20" and "category" not in profile
    entries, _ = fuyao_funds.fetch_fund_data(query, "fund_managers", {"symbol": "110022.OF"})
    assert [(m["temporal_status"], m["begin_date"], m["end_date"]) for m in entries] == [
        ("ended", "2019-10-15", "2022-04-01"), ("current", "2022-04-02", None),
    ]


def test_observed_unit_and_adjusted_nav_remain_separate_and_windowed(monkeypatch):
    monkeypatch.setattr(fuyao_funds, "cn_today", lambda: date(2026, 12, 7))

    def query(path, params):
        assert path == "/api/fund/performance/nav"
        assert params == {"thscode": "110022.OF", "range": "week", "nav_type": "unit,adj"}
        return {"item": [
            {"nav_date": _stamp("2026-12-02"), "unit_nav": 2.50, "adj_nav": 3.70},
            {"nav_date": _stamp("2026-12-03"), "unit_nav": 2.55, "adj_nav": 3.80},
        ]}

    rows, metadata = fuyao_funds.fetch_fund_data(query, "fund_nav", {"symbol": "110022.OF", "date": "2026-12-03"})
    row, = rows
    assert (row["date"], row["unit_nav"], row["adj_nav"]) == ("2026-12-03", 2.55, 3.80)
    assert row["value"] == row["unit_nav"] and "accum_nav" not in row
    assert row["currency"] is None and metadata["observation_kind"] == "fund_nav_date"
    with pytest.raises(SourceError, match="五个自然年"):
        fuyao_funds.fetch_fund_data(query, "fund_nav", {"symbol": "110022.OF", "date": "2018-01-01"})


@pytest.mark.parametrize(("start", "expected_range"), [
    ("2024-01-29", "month"), ("2023-02-28", "year"), ("2019-02-28", "fyear"),
])
def test_nav_window_uses_calendar_months_across_leap_day(monkeypatch, start, expected_range):
    monkeypatch.setattr(fuyao_funds, "cn_today", lambda: date(2024, 2, 29))

    def query(_path, params):
        assert params["range"] == expected_range
        return {"item": [{"nav_date": _stamp(start), "unit_nav": 2.5}]}

    rows, _ = fuyao_funds.fetch_fund_data(query, "fund_nav", {"symbol": "110022.OF", "start_date": start})
    assert [row["date"] for row in rows] == [start]


def test_fuyao_reit_nav_uses_reported_dates_without_claiming_a_frequency(monkeypatch):
    monkeypatch.setattr(fuyao_funds, "cn_today", lambda: date(2026, 12, 7))

    def query(_path, _params):
        return {"item": [
            {"nav_date": _stamp("2025-12-31"), "unit_nav": 2.01, "adj_nav": 2.43},
            {"nav_date": _stamp("2026-06-30"), "unit_nav": 2.05, "adj_nav": 2.52},
        ]}

    rows, _ = fuyao_funds.fetch_fund_data(
        query, "fund_nav", {"symbol": "180101.SZ", "start_date": "2025-12-07"},
    )
    assert [row["date"] for row in rows] == ["2025-12-31", "2026-06-30"]
    assert all(row["date_role"] == "fund_nav_date" and row.get("frequency") is None for row in rows)
    assert [row["adj_nav"] for row in rows] == [2.43, 2.52]


def test_legacy_fuyao_nav_reads_with_corrected_metadata_without_rewriting_the_archive(tmp_path):
    service = ResearchService(tmp_path)
    old = {"symbol": "180101.SZ", "date": "2026-06-30", "value": 2.05, "frequency": "daily"}
    service.store.publish("fund_nav", "fuyao", [old])
    generation = service.store.manifest()["generation"]
    row, = service.observations("fund_nav", "180101.SZ", source="fuyao")["rows"]

    assert (row["date"], row["value"], row["source"]) == ("2026-06-30", 2.05, "fuyao")
    assert row["date_role"] == "fund_nav_date" and row.get("frequency") is None
    assert service.store.rows("fund_nav", source="fuyao")[0]["frequency"] == "daily"
    assert service.store.manifest()["generation"] == generation
