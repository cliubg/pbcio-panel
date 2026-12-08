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


class _VerifiedArchiveTable:
    """Publish a queryable native snapshot after verifying the archived relation."""

    _DATASET: str
    _DESCRIPTION: str
    _EXTRA_COLUMNS: tuple[str, ...] = ()
    _VERSION = 1
    _MAX_ROWS = 1_000_000

    def __init__(self, store: ResearchStore) -> None:
        self.store = store
        self.data_dir = store.root.parent
        self.table_id = "pbcio_standard_" + self._DATASET
        self.directory = self.data_dir / "ext_data" / self.table_id
        self.collector = ResearchRelationCollector(self._DATASET)
        self._verified_frame: tuple[tuple, pl.DataFrame] | None = None

    def _source_fingerprint(self, manifest: dict) -> str:
        sources = manifest["datasets"].get(self._DATASET, {})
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

    def _read_frame(self, manifest: dict, columns: tuple[str, ...]) -> pl.DataFrame | None:
        fingerprint = self._source_fingerprint(manifest)
        try:
            index = (self.directory / "archive.json").stat()
            partition = (self.directory / "part.parquet").stat()
        except OSError:
            return None
        signature = tuple((stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns) for stat in (index, partition))
        key = (fingerprint, columns, signature)
        cached = self._verified_frame
        if cached is not None and cached[0] == key:
            return cached[1]
        checked = self._checked_partition(fingerprint)
        if checked is None:
            return None
        contents, rows = checked
        try:
            frame = pl.read_parquet(BytesIO(contents), columns=columns)
        except (OSError, ValueError, pl.exceptions.PolarsError):
            return None
        if frame.height != rows:
            return None
        self._verified_frame = (key, frame)
        return frame

    def refresh(self) -> None:
        """Reconcile a committed archive on the existing research worker."""
        manifest = self.store.manifest()
        sources = manifest["datasets"].get(self._DATASET, {})
        if not sources:
            return
        fingerprint = self._source_fingerprint(manifest)
        if self._checked_partition(fingerprint) is not None:
            return
        try:
            self._write_verified(manifest, fingerprint)
        except (OSError, ValueError, TypeError, RuntimeError, pl.exceptions.PolarsError) as exc:
            logger.warning("%s标准表未通过核验，继续读取已发布档案 (%s)", self.collector.label, type(exc).__name__)

    def _write_verified(self, manifest: dict, fingerprint: str) -> None:
        partitions = manifest["datasets"][self._DATASET].values()
        if sum(row["rows"] for partition in partitions for row in partition.values()) > self._MAX_ROWS:
            raise ValueError("研究档案超出标准表单次处理上限")
        with self.store.read_snapshot(manifest):
            rows = self.store.rows(self._DATASET, limit=self._MAX_ROWS)
        if not rows:
            return
        collector = self.collector
        projected = []
        for row in rows:
            values = collector._project(row, manifest)
            values.update({field: str(row[field]) if row.get(field) is not None else None for field in self._EXTRA_COLUMNS})
            projected.append(values)
        fields = [ExtField.from_dict(field) for field in collector.default_fields]
        fields.extend(ExtField(name, dtype="string") for name in self._EXTRA_COLUMNS)
        primary_key = collector.required_primary_key
        if collector.default_mode == "timeseries":
            # The original daily collector uses the partition date as part of
            # its key. The query snapshot includes that dimension explicitly.
            primary_key = (*primary_key, "date")
        config = ExtConfig(self.table_id, collector.label, "snapshot", fields,
                           description=self._DESCRIPTION, primary_key=primary_key)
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
                raise ValueError("标准表字段或主键未通过逐值核验")
            write_json(self.directory / "archive.json", {
                "schema": self._VERSION, "source_fingerprint": fingerprint, "archive_generation": manifest["generation"],
                "parquet_sha256": hashlib.sha256(payload).hexdigest(), "rows": count,
            }, private=True)


class FundManagerTable(_VerifiedArchiveTable):
    _VERSION = 2
    _DATASET = "fund_managers"
    _DESCRIPTION = "PBCIO 根据已发布基金经理档案逐值核验，自动更新。"
    _EXTRA_COLUMNS = ("manager_name", "ann_date", "date", "manager_snapshot_date", "verification_pending_date")
    _READ_COLUMNS = ("symbol", "source", "name", "manager_name", "begin_date", "end_date",
                     "announcement_date", "ann_date", "date", "record_id", "temporal_status",
                     "manager_snapshot_date", "verification_pending_date")

    def catalog_rows(self, manifest: dict) -> list[dict] | None:
        frame = self._read_frame(manifest, self._READ_COLUMNS)
        return frame.to_dicts() if frame is not None else None


class YieldCurveTable(_VerifiedArchiveTable):
    _DATASET = "yield_curve"
    _DESCRIPTION = "PBCIO 根据已发布收益率曲线逐值核验，供同快照的利差查询。"
    _EXTRA_COLUMNS = ("filing_date", "announcement_date", "ann_date")
    _READ_COLUMNS = ("symbol", "source", "date", "term_years", "value", "unit", "currency", "curve_provider", "yield_type", *_EXTRA_COLUMNS)

    def _spread_window(self, manifest: dict, *, start: str, end: str, as_of: str) -> pl.DataFrame | None:
        frame = self._read_frame(manifest, self._READ_COLUMNS)
        if frame is None:
            return None
        return frame.filter(
            pl.col("date").is_between(pl.lit(start), pl.lit(min(end, as_of) if end else as_of)),
            pl.col("filing_date").fill_null("") <= as_of,
            pl.col("announcement_date").fill_null("") <= as_of,
            pl.col("announcement_date").is_not_null()
            | (pl.col("ann_date").fill_null("").str.replace_all("-", "") <= as_of.replace("-", "")),
        )

    def reference_rows(self, manifest: dict, symbol: str, source: str,
                       *, start: str, end: str, as_of: str) -> list[dict] | None:
        window = self._spread_window(manifest, start=start, end=end, as_of=as_of)
        if window is None:
            return None
        return window.filter(pl.col("symbol") == symbol, pl.col("source") == source).to_dicts()

    def spread_rows(self, manifest: dict, legs: tuple[tuple[str, str, float], tuple[str, str, float]],
                    *, start: str, end: str, as_of: str) -> tuple[list[dict], list[dict]] | None:
        window = self._spread_window(manifest, start=start, end=end, as_of=as_of)
        if window is None:
            return None

        def leg_rows(leg: tuple[str, str, float]) -> list[dict]:
            symbol, source, term = leg
            return window.filter(pl.col("symbol") == symbol, pl.col("source") == source,
                                 pl.col("term_years") == term).to_dicts()

        return leg_rows(legs[0]), leg_rows(legs[1])


class FundHoldingsTable(_VerifiedArchiveTable):
    _DATASET = "fund_holdings"
    _DESCRIPTION = "PBCIO 根据已发布基金持仓逐值核验，按报告期和权重分母合计。"
    _EXTRA_COLUMNS = ("date",)
    _SELECTION_KEY = ("symbol", "source", "record_id", "date")
    _SUMMARY_COLUMNS = (*_SELECTION_KEY, "period_end", "holding_code", "holding_name",
                        "weight_nav_ratio", "weight_stock_assets_ratio", "archive_row_hash")

    def summary_rows(self, manifest: dict, detail_rows: list[dict]) -> list[dict] | None:
        # The detailed archive query has already applied its source, date and
        # disclosure filters. Use exactly those rows in the native aggregate.
        if not detail_rows or any(not row.get(field) for row in detail_rows for field in self._SELECTION_KEY):
            return None
        frame = self._read_frame(manifest, self._SUMMARY_COLUMNS)
        if frame is None:
            return None
        requested = pl.DataFrame([{field: row[field] for field in self._SELECTION_KEY} for row in detail_rows])
        selected = requested.join(frame, on=list(self._SELECTION_KEY), how="inner", maintain_order="left")
        return selected.to_dicts() if selected.height == len(detail_rows) else None
