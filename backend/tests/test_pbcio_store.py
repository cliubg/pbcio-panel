import pytest

from app.custom.pbcio.store import ResearchStore


def test_revision_identity_preserves_two_filings_and_retries_do_not_duplicate(tmp_path):
    store = ResearchStore(tmp_path)
    base = {"symbol": "AAPL.US", "date": "2025-09-27", "period_start": "2024-09-29", "table": "income"}
    store.publish("financials", "sec", [{**base, "accession": "first", "revenue": 100}])
    store.publish("financials", "sec", [{**base, "accession": "amended", "revenue": 110}])
    store.publish("financials", "sec", [{**base, "accession": "amended", "revenue": 110}])
    assert {row["revenue"] for row in store.rows("financials", symbol="AAPL.US")} == {100, 110}
    assert len(store.rows("financials", symbol="AAPL.US")) == 2


def test_empty_or_invalid_publish_preserves_last_generation(tmp_path):
    store = ResearchStore(tmp_path)
    store.publish("daily", "sample", [{"symbol": "AAPL.US", "date": "2026-12-04", "close": 100}])
    before = store.manifest()
    with pytest.raises(ValueError):
        store.publish("daily", "sample", [])
    with pytest.raises(ValueError):
        store.publish("../daily", "sample", [{"close": 2}])
    with pytest.raises(ValueError):
        store.publish("daily", "sample", [{"close": float("nan")}])
    assert store.manifest() == before
    assert ResearchStore(tmp_path).rows("daily")[0]["close"] == 100


def test_catalog_scopes_preserve_exchanges_and_replace_renamed_entries(tmp_path):
    store = ResearchStore(tmp_path)
    store.publish("catalog", "sample", [{"symbol": "A.SH", "name": "Old"}], {"scope": "SSE"})
    store.publish("catalog", "sample", [{"symbol": "B.SZ", "name": "Other"}], {"scope": "SZSE"})
    store.publish("catalog", "sample", [{"symbol": "A.SH", "name": "New"}], {"scope": "SSE"})
    assert {row["symbol"]: row["name"] for row in store.rows("catalog")} == {"A.SH": "New", "B.SZ": "Other"}
    assert store.rows("catalog", symbol="B.SZ")[0]["name"] == "Other"


def test_full_market_fund_nav_is_partitioned_and_merges_single_fund_history(tmp_path):
    store = ResearchStore(tmp_path)
    store.publish("fund_nav", "tushare", [{"symbol": "000001.OF", "date": "2026-01-01", "unit_nav": 1}])
    rows = [{"symbol": f"{number:06d}.OF", "date": "2026-01-02", "unit_nav": 2} for number in range(1001)]
    store.publish("fund_nav", "tushare", rows)
    assert len(store.manifest()["datasets"]["fund_nav"]["tushare"]) == 2
    result = store.rows("fund_nav", symbol="000001.OF")
    assert [row["unit_nav"] for row in result] == [1, 2]
    store.publish("fund_nav", "tushare", [{"symbol": "000001.OF", "date": "2026-01-02", "unit_nav": 2.1}])
    assert [row["unit_nav"] for row in store.rows("fund_nav", symbol="000001.OF")] == [1, 2.1]
    coverage = store.coverage()[0]
    assert coverage["symbols"] == 1001
    assert coverage["partition_symbol_instances"] == 1002
    assert "重叠未去重" in coverage["rows_count_basis"]


def test_full_catalog_publication_retires_legacy_scope_without_deleting_objects(tmp_path):
    store = ResearchStore(tmp_path)
    store.publish("catalog", "nasdaq", [{"symbol": "EXCLUDED.US"}, {"symbol": "AAPL.US"}])
    old_path = store.root / store.manifest()["datasets"]["catalog"]["nasdaq"]["__all__"]["path"]
    store.publish("catalog", "nasdaq", [{"symbol": "AAPL.US"}], {"scope": {"market": "US"}, "replace_source": True})
    assert [row["symbol"] for row in store.rows("catalog")] == ["AAPL.US"]
    assert old_path.is_file()
def test_subject_snapshot_replaces_obsolete_manager_rows_without_touching_other_funds(tmp_path):
    from app.custom.pbcio.store import ResearchStore

    store = ResearchStore(tmp_path)
    store.publish("fund_managers", "tushare", [
        {"symbol": "001001.OF", "name": "旧任", "begin_date": "2020-01-01", "end_date": None},
        {"symbol": "001002.OF", "name": "另一基金经理", "begin_date": "2020-01-01"},
    ])
    old_object = tmp_path / "pbcio" / store.manifest()["datasets"]["fund_managers"]["tushare"]["__all__"]["path"]
    store.publish("fund_managers", "tushare", [
        {"symbol": "001001.OF", "name": "旧任", "begin_date": "2020-01-01", "end_date": "2025-12-31"},
        {"symbol": "001001.OF", "name": "新任", "begin_date": "2026-01-01"},
    ], {"snapshot_scope": {"symbol": "001001.OF"}})
    rows = store.rows("fund_managers")
    assert len(rows) == 3
    assert not any(row["symbol"] == "001001.OF" and row["name"] == "旧任" and row.get("end_date") is None for row in rows)
    assert any(row["symbol"] == "001002.OF" for row in rows)
    assert old_object.exists()


def test_market_snapshot_prunes_only_the_selected_fund_population(tmp_path):
    from app.custom.pbcio.store import ResearchStore

    store = ResearchStore(tmp_path)
    store.publish("fund_profiles", "tushare", [
        {"symbol": "001001.SH", "fund_market": "E", "source_reported_status": "L"},
        {"symbol": "001002.OF", "fund_market": "O", "source_reported_status": "L"},
        {"symbol": "001003.OF", "fund_market": "O", "source_reported_status": "D"},
    ])
    store.publish("fund_profiles", "tushare", [{"symbol": "001004.SH", "fund_market": "E", "source_reported_status": "L"}], {"snapshot_scope": {"fund_market": "E", "source_reported_status": "L"}})
    assert {row["symbol"] for row in store.rows("fund_profiles")} == {"001002.OF", "001003.OF", "001004.SH"}


def test_partial_directory_never_discards_the_last_known_other_members(tmp_path):
    from app.custom.pbcio.store import ResearchStore

    store = ResearchStore(tmp_path)
    store.publish("catalog", "sina", [{"symbol": "ONE.SZ"}, {"symbol": "TWO.SZ"}])
    store.publish("catalog", "sina", [{"symbol": "ONE.SZ"}], {"partial": True, "replace_source": True})
    assert {row["symbol"] for row in store.rows("catalog")} == {"ONE.SZ", "TWO.SZ"}
