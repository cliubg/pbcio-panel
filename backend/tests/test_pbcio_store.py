import json

import polars as pl
import pytest

from app.custom.pbcio.store import ResearchStore


def test_manifest_interns_batch_metadata_and_preserves_legacy_read_contract(tmp_path):
    store = ResearchStore(tmp_path)
    metadata = {'source_url': 'https://example.test/observation', 'batch_symbols': ['AAA.US', 'BBB.US']}
    store.publish('daily', 'demo', [{'symbol': symbol, 'date': '2026-01-12', 'close': 25.0}
                                    for symbol in metadata['batch_symbols']], metadata)
    raw = json.loads(store.manifest_path.read_text())
    assert raw['storage_schema'] == 2
    assert len(raw['publication_metadata']) == 1
    refs = {entry['metadata_ref'] for entry in raw['datasets']['daily']['demo'].values()}
    assert refs == set(raw['publication_metadata'])
    expected = store.manifest()
    after_restart = ResearchStore(tmp_path)
    assert after_restart.manifest() == expected
    store.manifest_path.write_text(json.dumps(expected), encoding='utf-8')
    assert ResearchStore(tmp_path).manifest() == expected


def test_missing_manifest_metadata_reference_fails_without_dropping_provenance(tmp_path):
    store = ResearchStore(tmp_path)
    store.publish('daily', 'demo', [{'symbol': 'AAA.US', 'date': '2026-01-12'}], {'release': 'demo'})
    raw = json.loads(store.manifest_path.read_text())
    raw['publication_metadata'].clear()
    store.manifest_path.write_text(json.dumps(raw), encoding='utf-8')
    with pytest.raises(ValueError, match='发布回执'):
        ResearchStore(tmp_path).manifest()


def test_altered_manifest_metadata_rejects_mismatched_hash(tmp_path):
    store = ResearchStore(tmp_path)
    store.publish('daily', 'demo', [{'symbol': 'AAA.US', 'date': '2026-01-12'}], {'release': 'demo'})
    raw = json.loads(store.manifest_path.read_text())
    next(iter(raw['publication_metadata'].values()))['release'] = 'altered'
    store.manifest_path.write_text(json.dumps(raw), encoding='utf-8')
    with pytest.raises(ValueError, match='校验失败'):
        ResearchStore(tmp_path).manifest()


def test_coverage_reuses_one_published_view_without_rescanning_more_than_sixteen_tables(tmp_path, monkeypatch):
    store = ResearchStore(tmp_path)
    for index in range(20):
        store.publish('catalog', 'sample', [{'symbol': f'INDEX{index}.SH'}], {'scope': str(index)})
    scans = []
    scan = pl.scan_parquet

    def read(*args, **kwargs):
        scans.append(args[0])
        return scan(*args, **kwargs)

    monkeypatch.setattr(pl, 'scan_parquet', read)
    first = store.coverage()
    before = len(scans)
    assert store.coverage() == first
    assert len(scans) == before
    assert first[0]['symbols'] == 20
    store.publish('catalog', 'sample', [{'symbol': 'NEW.SH'}], {'scope': '20'})
    assert store.coverage()[0]['symbols'] == 21


def test_coverage_preserves_pinned_snapshot_and_does_not_expose_mutable_cache(tmp_path):
    store = ResearchStore(tmp_path)
    store.publish('catalog', 'sample', [{'symbol': 'ONE.SH'}])
    previous = store.manifest()
    first = store.coverage()
    first[0]['symbols'] = 999
    assert store.coverage()[0]['symbols'] == 1
    store.publish('catalog', 'sample', [{'symbol': 'TWO.SH'}, {'symbol': 'THREE.SH'}])
    assert store.coverage()[0]['symbols'] == 2
    with store.read_snapshot(previous):
        assert store.rows('catalog')[0]['symbol'] == 'ONE.SH'
        assert store.coverage()[0]['symbols'] == 1
    assert {row['symbol'] for row in store.rows('catalog')} == {'TWO.SH', 'THREE.SH'}


def test_published_coverage_remains_readable_while_a_writer_is_staging(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    store = ResearchStore(tmp_path)
    store.publish('catalog', 'sample', [{'symbol': 'ONE.SH'}])
    first = store.coverage()
    locked, release = Event(), Event()

    def writer():
        with store._publish_guard():
            locked.set()
            release.wait(3)

    with ThreadPoolExecutor(2) as pool:
        writing = pool.submit(writer)
        assert locked.wait(1)
        reading = pool.submit(store.coverage)
        try:
            assert reading.result(timeout=.5) == first
        finally:
            release.set()
            writing.result(timeout=1)


def test_revision_identity_preserves_two_filings_and_retries_do_not_duplicate(tmp_path):
    store = ResearchStore(tmp_path)
    base = {"symbol": "AAPL.US", "date": "2025-09-27", "period_start": "2024-09-29", "table": "income"}
    store.publish("financials", "sec", [{**base, "accession": "first", "revenue": 100}])
    store.publish("financials", "sec", [{**base, "accession": "amended", "revenue": 110}])
    store.publish("financials", "sec", [{**base, "accession": "amended", "revenue": 110}])
    assert {row["revenue"] for row in store.rows("financials", symbol="AAPL.US")} == {100, 110}
    assert len(store.rows("financials", symbol="AAPL.US")) == 2


def test_latest_daily_pushes_the_preview_limit_before_json_decoding(tmp_path, monkeypatch):
    from datetime import date, timedelta

    import app.custom.pbcio.store as module

    store = ResearchStore(tmp_path)
    rows = [{'symbol': 'ONE.US', 'date': (date(2025, 1, 1) + timedelta(days=index)).isoformat(), 'close': index + 1} for index in range(100)]
    store.publish('daily', 'sample', list(reversed(rows)))
    expected = store.rows('daily', source='sample', symbol='ONE.US', end='2025-02-10', limit=2)
    loads = module.json.loads
    decoded = []

    def decode(value, *args, **kwargs):
        decoded.append(1)
        return loads(value, *args, **kwargs)

    monkeypatch.setattr(module.json, 'loads', decode)
    assert store.latest_daily(source='sample', symbol='ONE.US', end='2025-02-10', limit=2) == expected
    assert len(decoded) == 2


def test_latest_daily_keeps_the_selected_published_snapshot(tmp_path):
    store = ResearchStore(tmp_path)
    store.publish('daily', 'sample', [{'symbol': 'ONE.US', 'date': '2025-01-01', 'close': 1}])
    before = store.manifest()
    store.publish('daily', 'sample', [{'symbol': 'ONE.US', 'date': '2025-01-02', 'close': 2}])
    assert store.latest_daily(source='sample', symbol='ONE.US', limit=1)[0]['close'] == 2
    with store.read_snapshot(before):
        assert store.latest_daily(source='sample', symbol='ONE.US', limit=1)[0]['close'] == 1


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


def test_contract_listing_date_does_not_count_as_market_observation(tmp_path):
    store = ResearchStore(tmp_path)
    store.publish("futures_contracts", "tushare", [
        {"symbol": "IF2503.CFX", "date": "2024-07-22", "list_date": "2024-07-22"},
        {"symbol": "IF2506.CFX", "date": "2025-01-20", "list_date": "2025-01-20"},
    ])
    store.publish("futures_daily", "tushare", [
        {"symbol": "IF2506.CFX", "date": "2025-05-12", "close": 3920.0},
    ])
    coverage = {row["dataset"]: row for row in ResearchStore(tmp_path).coverage()}
    contracts = coverage["futures_contracts"]
    assert contracts["date_role"] == "合约上市日"
    assert contracts["last_date"] is None
    assert contracts["record_last_date"] == "2025-01-20"
    assert contracts["updated_at"]
    assert coverage["futures_daily"]["last_date"] == "2025-05-12"
    assert store.rows("futures_contracts", symbol="IF2506.CFX")[0]["date"] == "2025-01-20"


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
