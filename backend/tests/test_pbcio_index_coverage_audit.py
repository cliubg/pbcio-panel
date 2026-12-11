import polars as pl

from app.custom.pbcio.service import ResearchService


class IndexRepository:
    def __init__(self, latest_rows):
        self.latest_rows = latest_rows

    def execute_all(self, sql, params=None):
        if "kline_index_daily" not in sql or "max(date)" not in sql:
            raise AssertionError(f"unexpected coverage query: {sql}")
        return self.latest_rows

    def get_instruments(self):
        return pl.DataFrame()

    def get_index_instruments(self):
        return pl.DataFrame()

    def get_etf_instruments(self):
        return pl.DataFrame()


def test_index_coverage_uses_each_symbols_history_and_reports_directory_exclusions(tmp_path):
    service = ResearchService(tmp_path, IndexRepository([
        ("CN-BROAD", "2026-12-11"),
        ("CN-IND-1", "2026-12-08"),
        ("CN-IND-2", "2026-12-08"),
        ("CN-THEME-1", "2026-12-08"),
        ("CN-UNCLASSIFIED", "2026-12-11"),
    ]))
    service.store.publish("catalog", "fixture", [
        {"symbol": "CN-BROAD", "name": "宽基", "market": "CN", "asset_type": "index", "category": "宽基"},
        {"symbol": "CN-IND-1", "name": "行业一", "market": "CN", "asset_type": "index", "category": "行业"},
        {"symbol": "CN-IND-2", "name": "行业二", "market": "CN", "asset_type": "index", "category": "行业"},
        {"symbol": "CN-THEME-1", "name": "主题一", "market": "CN", "asset_type": "index", "category": "主题"},
        {"symbol": "CN-UNCLASSIFIED", "name": "待分类", "market": "CN", "asset_type": "index", "category": "待分类"},
        {"symbol": "US-BROAD", "name": "US broad", "market": "US", "asset_type": "index", "category": "宽基"},
    ])
    service.store.publish("daily", "fixture", [
        {"symbol": "US-BROAD", "date": "2026-12-08", "close": 100, "price_basis": "price_index"},
    ])

    result = service.index_coverage()
    cells = {(cell["market"], cell["category"]): cell for cell in result["cells"]}

    industry = cells[("CN", "行业")]
    assert industry["total_count"] == 2
    assert industry["available_count"] == 2
    assert industry["latest_date"] == "2026-12-08"
    assert result["freshness"]["CN:行业"]["stale"] is True
    assert result["freshness"]["CN:行业"]["freshness_status"] == "stale"

    theme = cells[("CN", "主题")]
    assert theme["available_count"] == 1
    assert theme["latest_date"] == "2026-12-08"
    assert result["freshness"]["CN:主题"]["stale"] is True

    broad = cells[("CN", "宽基")]
    assert broad["latest_date"] == "2026-12-11"
    assert result["freshness"]["CN:宽基"]["stale"] is False

    catalog_items = service.catalog(asset_type="index", limit=100000)["items"]
    catalog_total = len(catalog_items)
    excluded = sum(1 for item in catalog_items if item.get("category") == "待分类")
    assert result["as_of"] == "2026-12-11"
    assert result["catalog"]["total_count"] == catalog_total
    assert result["catalog"]["classified_total_count"] == catalog_total - excluded
    assert result["totals"]["total_count"] == catalog_total - excluded
    assert result["catalog"]["excluded_unclassified_count"] == excluded


def test_coverage_counts_raw_alias_while_research_catalog_exposes_only_official_code(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("catalog", "fixture", [
        {
            "symbol": "000300.SH", "name": "沪深300", "market": "CN",
            "asset_type": "index", "category": "宽基",
        },
        {
            "symbol": "399300.SZ", "name": "沪深300旧别名", "market": "CN",
            "asset_type": "index", "category": "宽基",
        },
        {
            "symbol": "UNCLASSIFIED.SH", "name": "待分类", "market": "CN",
            "asset_type": "index", "category": "待分类",
        },
    ])
    service.store.publish("daily", "fixture", [
        {"symbol": "000300.SH", "date": "2026-12-11", "close": 4000, "price_basis": "price_index"},
    ])

    coverage = service.index_coverage()
    cells = {(cell["market"], cell["category"]): cell for cell in coverage["cells"]}

    assert coverage["catalog"] == {
        "total_count": 17,
        "classified_total_count": 16,
        "excluded_unclassified_count": 1,
    }
    assert coverage["totals"]["total_count"] == 16
    assert cells[("CN", "宽基")]["total_count"] == 2
    assert cells[("CN", "宽基")]["available_count"] == 2
    assert cells[("CN", "宽基")]["latest_date"] == "2026-12-11"

    research_catalog = service.catalog(asset_type="index", limit=100000)["items"]
    research_symbols = {item["symbol"] for item in research_catalog}
    assert "000300.SH" in research_symbols
    assert "399300.SZ" not in research_symbols
