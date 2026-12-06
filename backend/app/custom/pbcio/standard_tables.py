"""Publish typed relations beside the research archive through TSP's collector contract."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.extensions.contracts import ExtCollector, ExtCollectorContext, ExtCollectorResult

from .store import ResearchStore

_COMMON = (
    ("symbol", "string"), ("source", "string"), ("source_url", "string"),
    ("archive_generation", "int"), ("archive_published_at", "string"), ("archive_row_hash", "string"),
)
_LIMIT = 2000


@dataclass(frozen=True)
class Relation:
    label: str
    mode: str
    fields: tuple[tuple[str, str], ...]
    primary_key: tuple[str, ...]


RELATIONS = {
    "yield_curve": Relation(
        "收益率曲线明细", "timeseries",
        (("date", "string"), ("term_years", "float"), ("value", "float"),
         ("unit", "string"), ("currency", "string"), ("curve_provider", "string"),
         ("yield_type", "string"), ("bond_type", "string"), ("rating", "string")),
        ("symbol", "source", "term_years"),
    ),
    "fund_managers": Relation(
        "基金经理任期明细", "snapshot",
        (("record_id", "string"), ("name", "string"), ("begin_date", "string"),
         ("end_date", "string"), ("announcement_date", "string"),
         ("temporal_status", "string"), ("resume", "string")),
        ("symbol", "source", "record_id"),
    ),
    "fund_holdings": Relation(
        "基金披露持仓明细", "timeseries",
        (("record_id", "string"), ("period_end", "string"), ("announcement_date", "string"),
         ("holding_code", "string"), ("holding_symbol", "string"), ("holding_name", "string"),
         ("holdings_scope", "string"), ("holding_shares", "float"), ("shares_unit", "string"),
         ("market_value", "float"), ("market_value_currency", "string"),
         ("weight_nav_ratio", "float"), ("weight_stock_assets_ratio", "float")),
        ("symbol", "source", "record_id"),
    ),
}


class ResearchRelationCollector(ExtCollector):
    """Read one published scope at a fixed generation. No second provider request."""

    params_schema = {
        "source": {"type": "string", "label": "已发布的来源", "required": True},
        "symbol": {"type": "string", "label": "一个标的或序列代码", "required": True},
    }

    def __init__(self, dataset: str) -> None:
        self.dataset = dataset
        self.relation = RELATIONS[dataset]
        self.label = self.relation.label
        self.description = "从已发布的研究档案读取单标的标准明细，供标准表影子核验。"
        self.default_mode = self.relation.mode
        self.required_primary_key = self.relation.primary_key
        self.default_fields = tuple({"name": name, "dtype": dtype, "label": name}
                                    for name, dtype in _COMMON + self.relation.fields)

    def collect(self, context: ExtCollectorContext) -> ExtCollectorResult:
        source, symbol = (str(context.params.get(name) or "").strip() for name in ("source", "symbol"))
        if not source or not symbol or len(symbol) > 80:
            raise ValueError("请设置一个已发布的来源和标的代码")
        store = ResearchStore(context.data_dir)
        manifest = store.manifest()
        day = context.target_date.isoformat() if self.relation.mode == "timeseries" else ""
        with store.read_snapshot(manifest):
            rows = store.rows(self.dataset, source=source, symbol=symbol, start=day, end=day, limit=_LIMIT + 1)
        if not rows:
            return ExtCollectorResult(skipped_reason="所选范围暂未发布，保留原表")
        if len(rows) > _LIMIT:
            raise ValueError("所选范围超过单次核验上限")
        projected = []
        identities: set[tuple[Any, ...]] = set()
        for row in rows:
            typed = self._project(row, manifest)
            identity = tuple(typed[name] for name in self.relation.primary_key)
            if any(value is None or value == "" for value in identity) or identity in identities:
                raise ValueError("来源记录缺少主键或出现重复，请核对原档案")
            identities.add(identity)
            projected.append(typed)
        return ExtCollectorResult(rows=tuple(projected), message=f"核验档案版本 {manifest['generation']} 的 {len(projected)} 条记录")

    def _project(self, row: dict, manifest: dict) -> dict:
        result = {field["name"]: row.get(field["name"]) for field in self.default_fields}
        if self.dataset == "yield_curve" and (row.get("unit") != "ratio" or not row.get("currency")):
            raise ValueError("收益率曲线须使用有币种的小数收益率")
        for field in ("date", "period_end", "begin_date", "end_date", "announcement_date"):
            if field in result and result[field] not in (None, ""):
                if date.fromisoformat(result[field]).isoformat() != result[field]:
                    raise ValueError("档案日期须为 YYYY-MM-DD")
        if self.dataset == "fund_holdings" and row.get("date") != row.get("period_end"):
            raise ValueError("持仓分区须使用原报告期末")
        result.update(
            archive_generation=manifest["generation"],
            archive_published_at=manifest.get("published_at"),
            archive_row_hash=hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        )
        return result
