"""IDX-ALIAS-01: 沪深300唯一研究对象（身份归一、目录去重、旧别名兼容）。

覆盖任务卡第 6 节后端矩阵：身份函数、目录/搜索去重、横截面/相关性/AI
候选不含别名、compare/index_relative 归一、官方缺口与别名回退读取，
以及原始 store 行不被改写。
"""
from __future__ import annotations

import pytest

from app.custom.pbcio import assistant_tools
from app.custom.pbcio.index_identity import (
    INDEX_SYMBOL_ALIASES,
    canonical_index_symbol,
    is_index_alias,
    normalize_index_symbols,
)
from app.custom.pbcio.service import ResearchService

OFFICIAL = "000300.SH"
ALIAS = "399300.SZ"
DAYS = ["2025-11-03", "2025-11-04", "2025-11-05"]


def _publish_catalog(service: ResearchService, *, official: bool = True, alias: bool = True) -> None:
    rows = []
    if official:
        rows.append({"symbol": OFFICIAL, "name": "沪深300", "market": "CN", "asset_type": "index", "category": "宽基"})
    if alias:
        rows.append({"symbol": ALIAS, "name": "沪深300", "market": "CN", "asset_type": "index", "category": "宽基"})
    if rows:
        service.store.publish("catalog", "sample", rows)


def _publish_daily(service: ResearchService, symbol: str, closes: list[float]) -> None:
    service.store.publish("daily", "indices", [
        {"symbol": symbol, "date": day, "close": close, "price_basis": "price_index"}
        for day, close in zip(DAYS[:len(closes)], closes, strict=True)
    ])


# ── 1-2 身份函数 ────────────────────────────────────────────────

def test_canonical_index_symbol_maps_only_registered_alias():
    assert canonical_index_symbol(ALIAS) == OFFICIAL
    assert canonical_index_symbol(OFFICIAL) == OFFICIAL
    assert canonical_index_symbol("000905.SH") == "000905.SH"
    assert canonical_index_symbol("") == ""
    assert is_index_alias(ALIAS) and not is_index_alias(OFFICIAL)
    assert INDEX_SYMBOL_ALIASES == {ALIAS: OFFICIAL}


def test_normalize_index_symbols_dedupes_in_first_seen_order():
    assert normalize_index_symbols([ALIAS, OFFICIAL]) == [OFFICIAL]
    assert normalize_index_symbols([OFFICIAL, ALIAS]) == [OFFICIAL]
    assert normalize_index_symbols([ALIAS, "000905.SH", OFFICIAL]) == [OFFICIAL, "000905.SH"]
    assert normalize_index_symbols([]) == []


# ── 3-4 目录与搜索 ─────────────────────────────────────────────

def test_catalog_keeps_single_official_object_when_both_rows_exist(tmp_path):
    service = ResearchService(tmp_path)
    _publish_catalog(service)
    result = service.catalog(asset_type="index", market="CN", category="宽基")
    symbols = [row["symbol"] for row in result["items"]]
    assert symbols == [OFFICIAL]
    assert ALIAS not in symbols
    assert result["canonical_gaps"] == []


def test_catalog_search_by_alias_returns_official_object_once(tmp_path):
    service = ResearchService(tmp_path)
    _publish_catalog(service)
    result = service.catalog(q=ALIAS, asset_type="index", market="CN")
    assert [row["symbol"] for row in result["items"]] == [OFFICIAL]
    assert all(row["symbol"] != ALIAS for row in result["items"])
    # 官方行精确匹配优先，且只返回一次
    assert result["total"] == 1


# ── 5 横截面、相关性与 AI catalog ──────────────────────────────

def test_cross_section_correlation_and_ai_catalog_exclude_alias(tmp_path, monkeypatch):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    service = ResearchService(tmp_path)
    _publish_catalog(service)
    # 横截面窗口是最近 366 天, 行情必须落在窗口内
    recent_end = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    recent_days = [(recent_end - timedelta(days=offset)).isoformat() for offset in (3, 2, 1)]
    service.store.publish("daily", "indices", [
        {"symbol": OFFICIAL, "date": day, "close": close, "price_basis": "price_index"}
        for day, close in zip(recent_days, [4000.0, 4010.0, 4020.0], strict=True)
    ])

    cross = service.index_cross_section(market="CN", category="宽基")
    item_symbols = [row["symbol"] for row in cross["items"]]
    missing_symbols = [row["symbol"] for row in cross.get("missing", [])]
    correlation_symbols = [row["symbol"] for row in cross["correlation"]["symbols"]]
    assert item_symbols == [OFFICIAL]
    assert ALIAS not in item_symbols + missing_symbols + correlation_symbols

    monkeypatch.setattr(assistant_tools, "_service", lambda _ctx: service)
    ai_catalog = assistant_tools.research_catalog({"asset_type": "index", "market": "CN"}, None)
    ai_symbols = [row["symbol"] for row in ai_catalog["items"]]
    assert OFFICIAL in ai_symbols
    assert ALIAS not in ai_symbols


# ── 6 compare 归一 ─────────────────────────────────────────────

def test_compare_with_both_codes_emits_single_official_series(tmp_path):
    service = ResearchService(tmp_path)
    _publish_daily(service, OFFICIAL, [4000.0, 4010.0, 4020.0])
    result = service.compare([ALIAS, OFFICIAL], DAYS[0], DAYS[-1])
    assert [row["symbol"] for row in result["series"]] == [OFFICIAL]
    assert len(result["series"]) == 1


# ── 7 index_relative 归一 ──────────────────────────────────────

def test_index_relative_normalizes_alias_symbol_and_benchmark(tmp_path):
    service = ResearchService(tmp_path)
    _publish_daily(service, OFFICIAL, [4000.0, 4010.0, 4020.0])
    _publish_daily(service, "000016.SH", [2600.0, 2610.0, 2620.0])

    by_symbol = service.index_relative(ALIAS, "000016.SH", DAYS[0], DAYS[-1])
    assert by_symbol["symbol"] == OFFICIAL and by_symbol["benchmark"] == "000016.SH"

    by_benchmark = service.index_relative("000016.SH", ALIAS, DAYS[0], DAYS[-1])
    assert by_benchmark["symbol"] == "000016.SH" and by_benchmark["benchmark"] == OFFICIAL


# ── 8 官方缺口 + 别名回退读取 ─────────────────────────────────

def test_missing_official_catalog_row_reports_gap_and_blocks_alias_candidate(tmp_path):
    service = ResearchService(tmp_path)
    _publish_catalog(service, official=False)
    result = service.catalog(asset_type="index", market="CN", category="宽基")
    assert result["items"] == []
    gaps = result["canonical_gaps"]
    assert len(gaps) == 1
    assert gaps[0]["alias"] == ALIAS and gaps[0]["canonical"] == OFFICIAL
    assert "不进入研究候选" in gaps[0]["reason"]

    cross = service.index_cross_section(market="CN", category="宽基")
    assert cross["items"] == [] and cross["correlation"]["symbols"] == []


def test_alias_history_fallback_reads_rows_but_responds_as_official(tmp_path):
    service = ResearchService(tmp_path)
    _publish_daily(service, ALIAS, [4000.0, 4010.0, 4020.0])
    result = service.observations("daily", ALIAS, start=DAYS[0], end=DAYS[-1])
    assert result["symbol"] == OFFICIAL
    assert result["read_symbol"] == ALIAS
    assert len(result["rows"]) == 3
    assert all(row["symbol"] == ALIAS for row in result["rows"])  # 原始行不改写
    assert OFFICIAL in result["alias_data_note"] and ALIAS in result["alias_data_note"]

    official = service.observations("daily", OFFICIAL, start=DAYS[0], end=DAYS[-1])
    assert official["symbol"] == OFFICIAL and official["rows"] == []
    assert "alias_data_note" not in official


# ── 9 原始 store 行不变 ────────────────────────────────────────

def test_raw_store_rows_survive_normalization_unchanged(tmp_path):
    service = ResearchService(tmp_path)
    _publish_catalog(service)
    _publish_daily(service, ALIAS, [4000.0, 4010.0])
    catalog_before = service.store.rows("catalog", symbol=ALIAS, limit=100)
    daily_before = service.store.rows("daily", symbol=ALIAS, limit=100)
    assert len(catalog_before) == 1 and catalog_before[0]["symbol"] == ALIAS

    # 触发归一链路
    service.catalog(asset_type="index", market="CN")
    service.catalog(q=ALIAS, asset_type="index")
    service.observations("daily", ALIAS, start=DAYS[0], end=DAYS[-1])
    service.compare([ALIAS, OFFICIAL], DAYS[0], DAYS[-1])
    service.index_relative(ALIAS, OFFICIAL, DAYS[0], DAYS[-1])

    catalog_after = service.store.rows("catalog", symbol=ALIAS, limit=100)
    daily_after = service.store.rows("daily", symbol=ALIAS, limit=100)
    assert catalog_after == catalog_before
    assert daily_after == daily_before
    assert [row["symbol"] for row in daily_after] == [ALIAS] * len(daily_after)


@pytest.mark.parametrize("value", [ALIAS, OFFICIAL])
def test_market_environment_accepts_alias_as_official_benchmark(tmp_path, value):
    service = ResearchService(tmp_path)
    result = service.index_market_environment(benchmarks=[value], bond_markets=["CN"])
    assert result  # 别名按官方对象接受，不再抛“未知或非宽基指数”
    assert all(item["benchmark_symbol"] == OFFICIAL for item in result.get("requested_combinations", []))
