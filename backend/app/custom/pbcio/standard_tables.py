"""Publish typed relations beside the research archive through TSP's collector contract."""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from typing import Any

import polars as pl

from app.extensions.contracts import ExtCollector, ExtCollectorContext, ExtCollectorResult
from app.services.ext_data import ExtConfig, ExtConfigStore, ExtField, rows_to_parquet

from .store import ResearchStore, read_json, write_json

logger = logging.getLogger(__name__)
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


class FundManagerTable:
    """Native relation for the catalog's manager names, tied to the raw archive."""

    _ID = "pbcio_standard_fund_managers"
    _READ_COLUMNS = ("symbol", "name", "manager_name", "begin_date", "end_date", "announcement_date", "ann_date", "date")
    _LEGACY_COLUMNS = ("manager_name", "ann_date", "date")
    _VERSION = 1
    _MAX_ROWS = 1_000_000

    def __init__(self, store: ResearchStore) -> None:
        self.store = store
        self.data_dir = store.root.parent
        self.directory = self.data_dir / "ext_data" / self._ID

    @staticmethod
    def _source_fingerprint(manifest: dict) -> str:
        sources = manifest["datasets"].get("fund_managers", {})
        # Use the same source and object order as the compatibility reader.
        objects = [(source, row.get("sha256") or row["path"]) for source, partitions in sources.items()
                   for row in sorted(partitions.values(), key=lambda entry: entry.get("updated_at", ""))]
        return hashlib.sha256(json.dumps(objects, separators=(",", ":")).encode()).hexdigest()

    def _checked_partition(self, fingerprint: str) -> tuple[bytes, int] | None:
        try:
            receipt = read_json(self.directory / "archive.json", {})
            if receipt.get("schema") != self._VERSION or receipt.get("source_fingerprint") != fingerprint:
                return None
            contents = (self.directory / "part.parquet").read_bytes()
            if hashlib.sha256(contents).hexdigest() == receipt.get("parquet_sha256"):
                return contents, receipt["rows"]
        except (OSError, ValueError, AttributeError, KeyError):
            pass
        return None

    def catalog_rows(self, manifest: dict) -> list[dict] | None:
        checked = self._checked_partition(self._source_fingerprint(manifest))
        if checked is None:
            return None
        contents, rows = checked
        try:
            frame = pl.read_parquet(BytesIO(contents), columns=self._READ_COLUMNS)
        except (OSError, ValueError, pl.exceptions.PolarsError):
            return None
        return frame.to_dicts() if frame.height == rows else None

    def refresh(self) -> None:
        """Reconcile a committed archive on the existing research worker."""
        manifest = self.store.manifest()
        sources = manifest["datasets"].get("fund_managers", {})
        if not sources:
            return
        fingerprint = self._source_fingerprint(manifest)
        if self._checked_partition(fingerprint) is not None:
            return
        try:
            self._write_verified(manifest, fingerprint)
        except (OSError, ValueError, TypeError, RuntimeError, pl.exceptions.PolarsError) as exc:
            logger.warning("基金经理任期标准表未通过核验，继续读取已发布档案 (%s)", type(exc).__name__)

    def _write_verified(self, manifest: dict, fingerprint: str) -> None:
        partitions = manifest["datasets"]["fund_managers"].values()
        if sum(row["rows"] for partition in partitions for row in partition.values()) > self._MAX_ROWS:
            raise ValueError("基金经理任期档案超出当前标准表单次处理上限")
        with self.store.read_snapshot(manifest):
            rows = self.store.rows("fund_managers", limit=self._MAX_ROWS)
        if not rows:
            return
        collector = ResearchRelationCollector("fund_managers")
        projected = []
        for row in rows:
            values = collector._project(row, manifest)
            values.update({field: str(row[field]) if row.get(field) else None for field in self._LEGACY_COLUMNS})
            projected.append(values)
        fields = [ExtField.from_dict(field) for field in collector.default_fields]
        fields.extend(ExtField(name, dtype="string") for name in self._LEGACY_COLUMNS)
        config = ExtConfig(self._ID, collector.label, collector.default_mode, fields,
                           description="PBCIO 根据已发布基金经理档案逐值核验，自动更新。",
                           primary_key=collector.required_primary_key)
        configs = ExtConfigStore(self.data_dir)
        with self.store._publish_guard():
            if self._source_fingerprint(self.store.manifest()) != fingerprint:
                return
            previous = configs.get(config.id)
            if previous is None:
                if self.directory.is_dir() and not any(self.directory.iterdir()):
                    # A process can stop between reserving a new directory and its first config write.
                    configs.upsert(config, keep_strategy_cache=True)
                else:
                    configs.create(config, keep_strategy_cache=True)
            elif (previous.mode != config.mode or previous.primary_key != config.primary_key or previous.pull is not None
                  or previous.market_level or previous.symbol_map or previous.code_map
                  or previous.description != config.description
                  or [field.to_dict() for field in previous.fields] != [field.to_dict() for field in config.fields]):
                raise ValueError("同名标准表配置已更改，原表保持不变")
            count = rows_to_parquet(projected, config, self.data_dir,
                                    replace_partition=True, keep_strategy_cache=True)
            payload = (self.directory / "part.parquet").read_bytes()
            if count != len(rows) or pl.read_parquet(BytesIO(payload)).to_dicts() != projected:
                raise ValueError("基金经理任期标准表字段或主键未通过逐值核验")
            write_json(self.directory / "archive.json", {
                "schema": self._VERSION, "source_fingerprint": fingerprint, "archive_generation": manifest["generation"],
                "parquet_sha256": hashlib.sha256(payload).hexdigest(), "rows": count,
            }, private=True)
