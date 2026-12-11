from types import SimpleNamespace

from app.api.data import _safe_aggregate_daily


def test_daily_status_counts_published_rows_and_symbols(tmp_path):
    (tmp_path / "kline_daily").mkdir()

    def execute_one(sql, params=None):
        assert "count(*)" in sql
        assert "count(DISTINCT symbol)" in sql
        return (1_388_636, "2025-11-28", "2026-12-11", 5_610, 252)

    repo = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path), execute_one=execute_one)
    result = _safe_aggregate_daily(repo)

    assert result["rows"] == 1_388_636
    assert result["symbols_covered"] == 5_610
    assert result["trading_days"] == 252
    assert result["earliest_date"] == "2025-11-28"
    assert result["latest_date"] == "2026-12-11"
    assert result["count_basis"] == "published_table_rows"


def test_daily_status_reports_zero_rows_without_inventing_coverage(tmp_path):
    (tmp_path / "kline_daily").mkdir()
    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        execute_one=lambda sql, params=None: (0, None, None, 0, 0),
    )

    result = _safe_aggregate_daily(repo)

    assert result == {
        "rows": 0,
        "earliest_date": None,
        "latest_date": None,
        "symbols_covered": 0,
        "trading_days": 0,
        "count_basis": "published_table_rows",
    }
