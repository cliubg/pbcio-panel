"""Validation and immutable loading contracts for bundled PBCIO sample data."""

from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

PROVIDER_ID = "pbcio.demo.bundle"
PROVIDER_KIND = "bundled_sample"
BUNDLE_ID = "pbcio-demo-2026-12-01-v1"
SCHEMA_VERSION = 1
PROVIDER_API_VERSION = 1
AS_OF = "2026-12-01"
WINDOW_START = "2026-11-02"
WINDOW_END = "2026-12-01"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class DemoSampleError(ValueError):
    """Stable, redacted sample validation failure."""

    def __init__(self, code: str, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True, slots=True)
class DatasetSpec:
    key: str
    dataset: str
    path: str
    asset_type: str
    symbols: tuple[str, ...]
    primary_key: tuple[str, ...]
    row_count: int
    first_date: str | None
    last_date: str | None


DATASET_SPECS: tuple[DatasetSpec, ...] = (
    DatasetSpec("catalog", "catalog", "objects/catalog.jsonl", "catalog", (), ("symbol",), 6, None, None),
    DatasetSpec("daily:stock:600519.SH", "daily", "stock/daily.jsonl", "stock", ("600519.SH",), ("symbol", "date"), 22, WINDOW_START, WINDOW_END),
    DatasetSpec("company_profiles:stock:600519.SH", "company_profiles", "stock/company_profiles.jsonl", "stock", ("600519.SH",), ("symbol", "record_id"), 1, None, None),
    DatasetSpec("financials:stock:600519.SH", "financials", "stock/financials.jsonl", "stock", ("600519.SH",), ("symbol", "table", "period_end", "accession"), 6, "2025-12-31", "2026-09-30"),
    DatasetSpec("filings:stock:600519.SH", "filings", "stock/filings.jsonl", "stock", ("600519.SH",), ("symbol", "record_id"), 1, "2026-11-20", "2026-11-20"),
    DatasetSpec("yield_curve:bond:UST.US", "yield_curve", "bond/yield_curve.jsonl", "bond", ("UST.US",), ("symbol", "date", "term_years"), 60, WINDOW_START, WINDOW_END),
    DatasetSpec("daily:index:000300.SH", "daily", "index/daily.jsonl", "index", ("000300.SH",), ("symbol", "date"), 22, WINDOW_START, WINDOW_END),
    DatasetSpec("index_valuation:index:000300.SH", "index_valuation", "index/index_valuation.jsonl", "index", ("000300.SH",), ("symbol", "date"), 22, WINDOW_START, WINDOW_END),
    DatasetSpec("index_constituents:index:000300.SH", "index_constituents", "index/index_constituents.jsonl", "index", ("000300.SH",), ("symbol", "date", "constituent_symbol"), 300, AS_OF, AS_OF),
    DatasetSpec("fund_classifications:fund:110022.OF", "fund_classifications", "fund/fund_classifications.jsonl", "fund", ("110022.OF",), ("symbol", "record_id"), 1, None, None),
    DatasetSpec("fund_profiles:fund:110022.OF", "fund_profiles", "fund/fund_profiles.jsonl", "fund", ("110022.OF",), ("symbol", "record_id"), 1, None, None),
    DatasetSpec("fund_managers:fund:110022.OF", "fund_managers", "fund/fund_managers.jsonl", "fund", ("110022.OF",), ("symbol", "person_id", "start_date"), 2, None, None),
    DatasetSpec("fund_nav:fund:110022.OF", "fund_nav", "fund/fund_nav.jsonl", "fund", ("110022.OF",), ("symbol", "date", "date_role"), 22, WINDOW_START, WINDOW_END),
    DatasetSpec("fund_holdings:fund:110022.OF", "fund_holdings", "fund/fund_holdings.jsonl", "fund", ("110022.OF",), ("symbol", "period_end", "security"), 10, AS_OF, AS_OF),
    DatasetSpec("fund_assets:fund:110022.OF", "fund_assets", "fund/fund_assets.jsonl", "fund", ("110022.OF",), ("symbol", "period_end", "asset_data_kind"), 1, AS_OF, AS_OF),
    DatasetSpec("series:fx:DEXCHUS", "series", "series/fx.jsonl", "fx", ("DEXCHUS",), ("symbol", "date"), 22, WINDOW_START, WINDOW_END),
    DatasetSpec("series:commodity:DCOILWTICO", "series", "series/commodity.jsonl", "commodity", ("DCOILWTICO",), ("symbol", "date"), 22, WINDOW_START, WINDOW_END),
    DatasetSpec("assistant_context", "assistant_context", "assistant/contexts.jsonl", "assistant", (), ("page_id", "object_id"), 6, AS_OF, AS_OF),
)

SPECS_BY_KEY = {item.key: item for item in DATASET_SPECS}
TASK_IDS = ("stock", "bond", "index", "fund", "fx_commodity", "ai")

_COMMON_REQUIRED = {
    "schema_version",
    "snapshot_id",
    "data_mode",
    "data_origin",
    "provider_id",
    "source",
    "dataset",
    "asset_type",
    "symbol",
}


def _reject_non_finite(value: str) -> None:
    raise ValueError(f"non-finite JSON number: {value}")


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_non_finite)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise DemoSampleError("sample_data_integrity_failed", f"无法读取 {path.name}") from exc


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DemoSampleError("sample_data_integrity_failed", f"无法读取 {path.name}") from exc
    if not text.endswith("\n"):
        raise DemoSampleError("sample_data_integrity_failed", f"{path.name} 缺少末尾换行")
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line:
            raise DemoSampleError("sample_data_integrity_failed", f"{path.name} 含空行", details={"line": line_number})
        try:
            value = json.loads(line, parse_constant=_reject_non_finite)
        except (ValueError, json.JSONDecodeError) as exc:
            raise DemoSampleError(
                "sample_data_integrity_failed",
                f"{path.name} 第 {line_number} 行不是有效 JSON",
            ) from exc
        if not isinstance(value, dict):
            raise DemoSampleError("sample_data_integrity_failed", f"{path.name} 第 {line_number} 行不是对象")
        rows.append(value)
    return rows


def file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bundle_sha256(bundle_root: Path) -> str:
    entries = []
    for path in sorted(item for item in bundle_root.rglob("*") if item.is_file()):
        relative = path.relative_to(bundle_root).as_posix()
        if relative == "manifest.sha256":
            continue
        entries.append(f"{file_sha256(path)}\t{relative}")
    return sha256("\n".join(entries).encode("utf-8")).hexdigest()


def _safe_member(root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise DemoSampleError("sample_data_integrity_failed", "样本文件路径越界")
    candidate = root / path
    if candidate.is_symlink():
        raise DemoSampleError("sample_data_integrity_failed", "样本文件不能是符号链接")
    try:
        candidate.resolve(strict=True).relative_to(root.resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise DemoSampleError("sample_data_integrity_failed", "样本文件不存在或超出 bundle") from exc
    return candidate


def _validate_row(spec: DatasetSpec, row: dict[str, Any]) -> None:
    missing = sorted(_COMMON_REQUIRED - row.keys())
    if missing:
        raise DemoSampleError("sample_data_integrity_failed", "样本行缺少通用字段", details={"dataset": spec.key, "fields": missing})
    exact = {
        "schema_version": SCHEMA_VERSION,
        "snapshot_id": BUNDLE_ID,
        "data_mode": "sample",
        "data_origin": "synthetic",
        "provider_id": PROVIDER_ID,
        "source": PROVIDER_ID,
        "dataset": spec.dataset,
    }
    if spec.key != "catalog":
        exact["asset_type"] = spec.asset_type
    mismatched = {key: row.get(key) for key, expected in exact.items() if row.get(key) != expected}
    if mismatched:
        raise DemoSampleError("sample_data_integrity_failed", "样本行身份或模式不一致", details={"dataset": spec.key, "fields": sorted(mismatched)})
    if spec.symbols and row.get("symbol") not in spec.symbols:
        raise DemoSampleError("sample_data_integrity_failed", "样本对象与 Dataset 不一致", details={"dataset": spec.key})
    for key in spec.primary_key:
        if row.get(key) is None or row.get(key) == "":
            raise DemoSampleError("sample_data_integrity_failed", "样本主键为空", details={"dataset": spec.key, "field": key})
    if spec.first_date:
        value = row.get("date") or row.get("period_end") or row.get("snapshot_date")
        if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
            raise DemoSampleError("sample_data_integrity_failed", "样本日期无效", details={"dataset": spec.key})
        if not spec.first_date <= value <= (spec.last_date or spec.first_date):
            raise DemoSampleError("sample_data_integrity_failed", "样本日期超出固定窗口", details={"dataset": spec.key})
    for value in row.values():
        if isinstance(value, float) and not math.isfinite(value):
            raise DemoSampleError("sample_data_integrity_failed", "样本含非有限数值", details={"dataset": spec.key})


@dataclass(frozen=True, slots=True)
class ValidatedSampleBundle:
    root: Path
    manifest: dict[str, Any]
    index: dict[str, Any]
    rows_by_key: dict[str, tuple[dict[str, Any], ...]]
    dataset_health: tuple[dict[str, Any], ...]
    bundle_sha256: str

    @property
    def bundle_id(self) -> str:
        return str(self.manifest["bundle_id"])

    def public_manifest(self) -> dict[str, Any]:
        return copy.deepcopy(self.manifest)

    def health(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "data_mode": "sample",
            "provider_id": PROVIDER_ID,
            "bundle_id": self.bundle_id,
            "status": "ready",
            "checked_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "network_used": False,
            "credential_used": False,
            "manifest_sha256": self.index["bundles"][0]["manifest_sha256"],
            "bundle_sha256": self.bundle_sha256,
            "datasets": copy.deepcopy(list(self.dataset_health)),
            "issues": [],
        }


def validate_sample_bundle(bundle_root: Path, *, index_root: Path | None = None) -> ValidatedSampleBundle:
    root = Path(bundle_root).resolve()
    index_root = Path(index_root).resolve() if index_root is not None else root.parent
    index_path = index_root / "index.json"
    index = read_json(index_path)
    if not isinstance(index, dict) or index.get("schema_version") != SCHEMA_VERSION:
        raise DemoSampleError("unsupported_sample_schema", "样本索引 schema 不受支持")
    if index.get("active_bundle_id") != BUNDLE_ID:
        raise DemoSampleError("sample_bundle_missing", "活动样本 bundle 不存在")
    bundles = index.get("bundles")
    if not isinstance(bundles, list) or len(bundles) != 1 or not isinstance(bundles[0], dict):
        raise DemoSampleError("sample_data_integrity_failed", "样本索引必须只包含一个活动 bundle")
    index_entry = bundles[0]
    if index_entry.get("bundle_id") != BUNDLE_ID or index_entry.get("path") != root.name:
        raise DemoSampleError("sample_data_integrity_failed", "样本索引与 bundle 身份不一致")

    manifest_path = root / "manifest.json"
    hash_path = root / "manifest.sha256"
    manifest = read_json(manifest_path)
    if not isinstance(manifest, dict):
        raise DemoSampleError("sample_data_integrity_failed", "样本 manifest 不是对象")
    actual_manifest_sha = file_sha256(manifest_path)
    try:
        expected_manifest_sha = hash_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise DemoSampleError("sample_data_integrity_failed", "样本 manifest 哈希文件缺失") from exc
    if expected_manifest_sha != actual_manifest_sha:
        raise DemoSampleError("sample_data_integrity_failed", "样本 manifest 哈希不一致")
    if index_entry.get("manifest_sha256") != actual_manifest_sha:
        raise DemoSampleError("sample_data_integrity_failed", "样本索引 manifest 哈希不一致")
    if manifest.get("provider_api_version") != PROVIDER_API_VERSION:
        raise DemoSampleError("unsupported_sample_schema", "Provider API 版本不兼容")
    if manifest.get("bundle_id") != BUNDLE_ID or manifest.get("provider_id") != PROVIDER_ID:
        raise DemoSampleError("sample_data_integrity_failed", "样本 manifest 身份不一致")
    if manifest.get("schema_version") != SCHEMA_VERSION or manifest.get("data_origin") != "synthetic":
        raise DemoSampleError("sample_data_integrity_failed", "样本 manifest schema 或数据性质不一致")
    if manifest.get("license") != "licenses/PBCIO-SYNTHETIC.md":
        raise DemoSampleError("sample_data_integrity_failed", "样本 manifest 许可引用不一致")
    if manifest.get("dataset_schema") != "schemas/datasets.schema.json":
        raise DemoSampleError("sample_data_integrity_failed", "样本 manifest schema 引用不一致")
    if manifest.get("as_of") != AS_OF:
        raise DemoSampleError("sample_data_integrity_failed", "样本 as_of 不一致")
    if manifest.get("requested_window") != {"start": WINDOW_START, "end": WINDOW_END}:
        raise DemoSampleError("sample_data_integrity_failed", "样本窗口不一致")
    for field in ("read_only", "network_required", "credential_required"):
        expected = field == "read_only"
        if manifest.get(field) is not expected:
            raise DemoSampleError("sample_data_integrity_failed", f"样本 {field} 不符合只读契约")

    dataset_entries = manifest.get("datasets")
    if not isinstance(dataset_entries, list):
        raise DemoSampleError("sample_data_integrity_failed", "样本 manifest 缺少 Dataset 表")
    by_key = {item.get("key"): item for item in dataset_entries if isinstance(item, dict)}
    if set(by_key) != set(SPECS_BY_KEY):
        raise DemoSampleError("sample_data_integrity_failed", "样本 Dataset 集合不一致")

    rows_by_key: dict[str, tuple[dict[str, Any], ...]] = {}
    dataset_health = []
    expected_files = {"manifest.json", "manifest.sha256"}
    for spec in DATASET_SPECS:
        entry = by_key[spec.key]
        path = _safe_member(root, str(entry.get("path", "")))
        relative = path.relative_to(root).as_posix()
        if relative != spec.path:
            raise DemoSampleError("sample_data_integrity_failed", "Dataset 路径与契约不一致", details={"dataset": spec.key})
        expected_files.add(relative)
        if entry.get("dataset") != spec.dataset or entry.get("asset_type") != spec.asset_type:
            raise DemoSampleError("sample_data_integrity_failed", "Dataset 名称或资产类型不一致", details={"dataset": spec.key})
        schema_name = spec.dataset if spec.dataset not in {"daily", "series"} else f"{spec.dataset}_{spec.asset_type}"
        if entry.get("schema_ref") != f"#/$defs/{schema_name}":
            raise DemoSampleError("sample_data_integrity_failed", "Dataset schema 引用不一致", details={"dataset": spec.key})
        if entry.get("primary_key") != list(spec.primary_key):
            raise DemoSampleError("sample_data_integrity_failed", "Dataset 主键不一致", details={"dataset": spec.key})
        actual_sha = file_sha256(path)
        if entry.get("sha256") != actual_sha:
            raise DemoSampleError("sample_data_integrity_failed", "Dataset 文件哈希不一致", details={"dataset": spec.key})
        rows = read_jsonl(path)
        if len(rows) != spec.row_count or entry.get("row_count") != spec.row_count:
            raise DemoSampleError("sample_data_integrity_failed", "Dataset 行数不一致", details={"dataset": spec.key})
        for row in rows:
            _validate_row(spec, row)
        keys = [tuple(row.get(field) for field in spec.primary_key) for row in rows]
        if len(keys) != len(set(keys)):
            raise DemoSampleError("sample_data_integrity_failed", "Dataset 主键重复", details={"dataset": spec.key})
        if spec.first_date:
            dates = [row.get("date") or row.get("period_end") or row.get("snapshot_date") for row in rows]
            if dates != sorted(dates):
                raise DemoSampleError("sample_data_integrity_failed", "Dataset 日期未按升序排列", details={"dataset": spec.key})
            if min(dates) != spec.first_date or max(dates) != spec.last_date:
                raise DemoSampleError("sample_data_integrity_failed", "Dataset 日期范围不一致", details={"dataset": spec.key})
        rows_by_key[spec.key] = tuple(copy.deepcopy(row) for row in rows)
        dataset_health.append({
            "dataset": spec.dataset,
            "dataset_key": spec.key,
            "asset_type": spec.asset_type,
            "symbols": list(spec.symbols),
            "status": "ready",
            "rows": spec.row_count,
            "first_date": spec.first_date,
            "last_date": spec.last_date,
            "file_sha256": actual_sha,
            "validation": "passed",
        })

    assets = manifest.get("assets")
    if not isinstance(assets, list) or not assets:
        raise DemoSampleError("sample_data_integrity_failed", "样本 manifest 缺少资产文件哈希")
    asset_paths = set()
    for asset in assets:
        if not isinstance(asset, dict):
            raise DemoSampleError("sample_data_integrity_failed", "样本资产条目无效")
        path = _safe_member(root, str(asset.get("path", "")))
        relative = path.relative_to(root).as_posix()
        asset_paths.add(relative)
        expected_files.add(relative)
        if asset.get("size") != path.stat().st_size:
            raise DemoSampleError("sample_data_integrity_failed", "样本资产大小不一致", details={"path": relative})
        if asset.get("sha256") != file_sha256(path):
            raise DemoSampleError("sample_data_integrity_failed", "样本资产哈希不一致", details={"path": relative})
    if asset_paths != {"schemas/datasets.schema.json", "licenses/PBCIO-SYNTHETIC.md"}:
        raise DemoSampleError("sample_data_integrity_failed", "样本 schema 或许可文件集合不一致")
    actual_files = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    if actual_files != expected_files:
        raise DemoSampleError("sample_data_integrity_failed", "样本 bundle 含未登记文件")

    task_ids = tuple(item.get("task_id") for item in manifest.get("tasks", []) if isinstance(item, dict))
    if task_ids != TASK_IDS:
        raise DemoSampleError("sample_data_integrity_failed", "六类任务定义不完整")
    known_datasets = {spec.dataset for spec in DATASET_SPECS}
    for row in rows_by_key["assistant_context"]:
        refs = row.get("data_refs")
        if not isinstance(refs, list) or not refs:
            raise DemoSampleError("sample_data_integrity_failed", "AI 上下文缺少 DataRefs")
        if any(not isinstance(ref, dict) or ref.get("dataset") not in known_datasets for ref in refs):
            raise DemoSampleError("sample_data_integrity_failed", "AI 上下文引用未知 Dataset")

    actual_bundle_sha = bundle_sha256(root)
    if index_entry.get("bundle_sha256") != actual_bundle_sha:
        raise DemoSampleError("sample_data_integrity_failed", "样本 bundle 哈希不一致")
    return ValidatedSampleBundle(
        root=root,
        manifest=copy.deepcopy(manifest),
        index=copy.deepcopy(index),
        rows_by_key=rows_by_key,
        dataset_health=tuple(dataset_health),
        bundle_sha256=actual_bundle_sha,
    )
