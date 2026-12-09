"""Validation and immutable loading contracts for bundled PBCIO sample data."""

from __future__ import annotations

import copy
import json
import math
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from datetime import date as calendar_date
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

_DATE = {"type": "string", "pattern": _DATE_RE.pattern, "format": "date"}
_NULLABLE_DATE = {"type": ["string", "null"], "pattern": _DATE_RE.pattern, "format": "date"}
_STRING = {"type": "string"}
_NULLABLE_STRING = {"type": ["string", "null"]}
_NUMBER = {"type": "number"}
_POSITIVE_NUMBER = {"type": "number", "exclusiveMinimum": 0}
_NULLABLE_NUMBER = {"type": ["number", "null"]}
_DEMO_CONSTITUENT_SYMBOL = {"type": "string", "pattern": r"^DEMO\d{4}\.SH$"}

_COMMON_PROPERTIES: dict[str, dict[str, Any]] = {
    "schema_version": {"const": SCHEMA_VERSION},
    "snapshot_id": {"const": BUNDLE_ID},
    "data_mode": {"const": "sample"},
    "data_origin": {"const": "synthetic"},
    "provider_id": {"const": PROVIDER_ID},
    "source": {"const": PROVIDER_ID},
}

_SPECIFIC_PROPERTIES: dict[str, dict[str, dict[str, Any]]] = {
    "catalog": {
        "name": _STRING, "market": _STRING, "currency": _STRING, "frequency": _STRING,
        "record_id": _STRING,
    },
    "daily:stock:600519.SH": {
        "native_symbol": _STRING, "date": _DATE,
        "open": _NUMBER, "high": _NUMBER, "low": _NUMBER, "close": _NUMBER,
        "volume": {"type": ["integer", "null"]}, "amount": _NULLABLE_NUMBER,
        "market": _STRING, "currency": _STRING, "price_basis": _STRING,
        "frequency": _STRING, "record_id": _STRING,
    },
    "company_profiles:stock:600519.SH": {
        "name": _STRING, "industry": _STRING, "market": _STRING, "currency": _STRING,
        "profile_as_of": _DATE,
        "website": _NULLABLE_STRING, "record_id": _STRING,
    },
    "financials:stock:600519.SH": {
        "date": _DATE,
        "period_end": _DATE,
        "filing_date": _DATE,
        "currency": _STRING, "accounting_standard": _STRING, "accession": _STRING,
        "table": {"type": "string", "enum": ["income", "balance_sheet", "cash_flow"]},
        "revenue": _NUMBER, "operating_profit": _NUMBER, "net_profit": _NUMBER,
        "total_assets": _NUMBER, "total_liabilities": _NUMBER, "total_equity": _NUMBER,
        "net_operating_cash_flow": _NUMBER, "net_investing_cash_flow": _NUMBER,
        "net_financing_cash_flow": _NUMBER, "record_id": _STRING,
    },
    "filings:stock:600519.SH": {
        "date": _DATE,
        "announcement_date": _DATE,
        "report_period": _DATE,
        "form": _STRING, "title": _STRING, "source_url": _NULLABLE_STRING,
        "record_id": _STRING, "synthetic": {"const": True},
    },
    "yield_curve:bond:UST.US": {
        "date": _DATE,
        "term_years": {"type": "number", "enum": [2, 10, 30]},
        "tenor": {"type": "string", "enum": ["2Y", "10Y", "30Y"]},
        "value": _NUMBER, "raw_value_percent": _NUMBER, "unit": {"const": "ratio"},
        "frequency": _STRING, "currency": _STRING, "market": _STRING,
        "yield_type": _STRING, "curve_provider": _STRING, "record_id": _STRING,
    },
    "daily:index:000300.SH": {
        "native_symbol": _STRING, "date": _DATE,
        "open": _NUMBER, "high": _NUMBER, "low": _NUMBER, "close": _NUMBER,
        "volume": _NULLABLE_NUMBER, "amount": _NULLABLE_NUMBER, "market": _STRING,
        "currency": _STRING, "price_basis": _STRING, "frequency": _STRING,
        "record_id": _STRING,
    },
    "index_valuation:index:000300.SH": {
        "date": _DATE, "pe": _POSITIVE_NUMBER,
        "unit": _STRING, "frequency": _STRING, "valuation_field": _STRING,
        "record_id": _STRING,
    },
    "index_constituents:index:000300.SH": {
        "date": _DATE,
        "snapshot_date": _DATE,
        "constituent_symbol": _DEMO_CONSTITUENT_SYMBOL, "constituent_name": _STRING,
        "constituent_exchange": _STRING, "weight": _NUMBER,
        "effective_date": _NULLABLE_DATE, "record_id": _STRING,
    },
    "fund_classifications:fund:110022.OF": {
        "fund_code": _STRING, "name": _STRING, "category": _STRING,
        "classification_basis": _STRING, "market": _STRING, "currency": _STRING,
        "record_id": _STRING,
    },
    "fund_profiles:fund:110022.OF": {
        "native_symbol": _STRING, "name": _STRING, "share_class": _STRING,
        "market": _STRING, "currency": _STRING,
        "profile_as_of": _DATE,
        "record_id": _STRING,
    },
    "fund_managers:fund:110022.OF": {
        "person_id": _STRING, "name": _STRING,
        "start_date": _DATE,
        "end_date": _NULLABLE_DATE,
        "announcement_date": _DATE,
        "record_id": _STRING,
    },
    "fund_nav:fund:110022.OF": {
        "date": _DATE,
        "date_role": {"const": "fund_nav_date"}, "unit_nav": _NUMBER,
        "accum_nav": _NUMBER, "currency": _STRING, "unit": _STRING,
        "record_id": _STRING,
    },
    "fund_holdings:fund:110022.OF": {
        "date": _DATE,
        "period_end": _DATE,
        "security": _STRING, "weight_nav_ratio": _NUMBER,
        "holding_scope": _STRING, "record_id": _STRING,
    },
    "fund_assets:fund:110022.OF": {
        "date": _DATE,
        "period_end": _DATE,
        "value": _NUMBER, "net_asset": _NUMBER, "asset_data_kind": _STRING,
        "unit": _STRING, "currency": _STRING, "record_id": _STRING,
    },
    "series:fx:DEXCHUS": {
        "date": _DATE, "value": _NUMBER,
        "unit": _STRING, "frequency": _STRING, "currency": _STRING,
        "quote_direction": _STRING,
        "source_release_date": _DATE,
        "record_id": _STRING,
    },
    "series:commodity:DCOILWTICO": {
        "date": _DATE, "value": _NUMBER,
        "unit": _STRING, "frequency": _STRING, "currency": _STRING,
        "quote_direction": _STRING,
        "source_release_date": _DATE,
        "record_id": _STRING,
    },
    "assistant_context": {
        "date": _DATE,
        "page_id": _STRING, "route": _STRING, "task_id": _STRING,
        "object_id": _STRING,
        "filters": {
            "type": "object",
            "additionalProperties": False,
            "required": ["start_date", "end_date", "data_mode"],
            "properties": {
                "start_date": _DATE,
                "end_date": _DATE,
                "data_mode": {"const": "sample"},
            },
        },
        "data_refs": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "dataset", "source", "as_of", "data_mode", "provider_id",
                    "snapshot_id", "status",
                ],
                "properties": {
                    "dataset": _STRING, "source": {"const": PROVIDER_ID},
                    "as_of": _DATE,
                    "data_mode": {"const": "sample"},
                    "provider_id": {"const": PROVIDER_ID},
                    "snapshot_id": {"const": BUNDLE_ID},
                    "status": _STRING,
                },
            },
        },
        "suggests": {"type": "array", "minItems": 1, "items": _STRING},
        "model_absent": {
            "type": "object",
            "additionalProperties": False,
            "required": ["preview_available", "copy_available"],
            "properties": {
                "preview_available": {"type": "boolean"},
                "copy_available": {"type": "boolean"},
            },
        },
        "record_id": _STRING,
    },
}

_SPECIFIC_REQUIRED: dict[str, tuple[str, ...]] = {
    "catalog": ("name", "market", "currency", "frequency", "record_id"),
    "daily:stock:600519.SH": (
        "native_symbol", "date", "open", "high", "low", "close", "volume", "amount",
        "market", "currency", "price_basis", "frequency", "record_id",
    ),
    "company_profiles:stock:600519.SH": (
        "name", "industry", "market", "currency", "profile_as_of", "website", "record_id",
    ),
    "financials:stock:600519.SH": (
        "date", "period_end", "filing_date", "currency", "accounting_standard",
        "accession", "table", "record_id",
    ),
    "filings:stock:600519.SH": (
        "date", "announcement_date", "report_period", "form", "title", "source_url",
        "record_id", "synthetic",
    ),
    "yield_curve:bond:UST.US": (
        "date", "term_years", "tenor", "value", "raw_value_percent", "unit", "frequency",
        "currency", "market", "yield_type", "curve_provider", "record_id",
    ),
    "daily:index:000300.SH": (
        "native_symbol", "date", "open", "high", "low", "close", "volume", "amount",
        "market", "currency", "price_basis", "frequency", "record_id",
    ),
    "index_valuation:index:000300.SH": (
        "date", "pe", "unit", "frequency", "valuation_field", "record_id",
    ),
    "index_constituents:index:000300.SH": (
        "date", "snapshot_date", "constituent_symbol", "constituent_name",
        "constituent_exchange", "weight", "effective_date", "record_id",
    ),
    "fund_classifications:fund:110022.OF": (
        "fund_code", "name", "category", "classification_basis", "market", "currency",
        "record_id",
    ),
    "fund_profiles:fund:110022.OF": (
        "native_symbol", "name", "share_class", "market", "currency", "profile_as_of",
        "record_id",
    ),
    "fund_managers:fund:110022.OF": (
        "person_id", "name", "start_date", "end_date", "announcement_date", "record_id",
    ),
    "fund_nav:fund:110022.OF": (
        "date", "date_role", "unit_nav", "accum_nav", "currency", "unit", "record_id",
    ),
    "fund_holdings:fund:110022.OF": (
        "date", "period_end", "security", "weight_nav_ratio", "holding_scope", "record_id",
    ),
    "fund_assets:fund:110022.OF": (
        "date", "period_end", "value", "net_asset", "asset_data_kind", "unit",
        "currency", "record_id",
    ),
    "series:fx:DEXCHUS": (
        "date", "value", "unit", "frequency", "currency", "quote_direction",
        "source_release_date", "record_id",
    ),
    "series:commodity:DCOILWTICO": (
        "date", "value", "unit", "frequency", "currency", "quote_direction",
        "source_release_date", "record_id",
    ),
    "assistant_context": (
        "date", "page_id", "route", "task_id", "object_id", "filters", "data_refs",
        "suggests", "model_absent", "record_id",
    ),
}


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

_COMMON_REQUIRED = (
    "schema_version",
    "snapshot_id",
    "data_mode",
    "data_origin",
    "provider_id",
    "source",
    "dataset",
    "asset_type",
    "symbol",
)


def dataset_schema_key(spec: DatasetSpec) -> str:
    if spec.dataset in {"daily", "series"}:
        return f"{spec.dataset}_{spec.asset_type}"
    return spec.dataset


def dataset_schema_ref(spec: DatasetSpec) -> str:
    return f"#/$defs/{dataset_schema_key(spec)}"


def dataset_schema_document() -> dict[str, Any]:
    definitions: dict[str, Any] = {}
    catalog_asset_types = ["stock", "bond", "index", "fund", "fx", "commodity"]
    catalog_symbols = ["600519.SH", "UST.US", "000300.SH", "110022.OF", "DEXCHUS", "DCOILWTICO"]
    for spec in DATASET_SPECS:
        properties = {
            **copy.deepcopy(_COMMON_PROPERTIES),
            "dataset": {"const": spec.dataset},
            "asset_type": {"const": spec.asset_type},
            "symbol": {"type": "string", "enum": list(spec.symbols)},
            **copy.deepcopy(_SPECIFIC_PROPERTIES[spec.key]),
        }
        if spec.key == "catalog":
            properties["asset_type"] = {"type": "string", "enum": catalog_asset_types}
            properties["symbol"] = {"type": "string", "enum": catalog_symbols}
        elif spec.key == "assistant_context":
            properties["symbol"] = {"type": "string", "enum": catalog_symbols}
        required = [
            *_COMMON_REQUIRED,
            "dataset",
            "asset_type",
            "symbol",
            *_SPECIFIC_REQUIRED[spec.key],
        ]
        definitions[dataset_schema_key(spec)] = {
            "type": "object",
            "additionalProperties": False,
            "required": required,
            "properties": properties,
        }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://pbcio.local/schemas/{BUNDLE_ID}/datasets.schema.json",
        "title": "PBCIO synthetic demonstration datasets",
        "$defs": definitions,
    }


def _reject_non_finite(value: str) -> None:
    raise ValueError(f"non-finite JSON number: {value}")


def read_json(path: Path, *, relative_path: str | None = None) -> Any:
    label = relative_path or path.name
    try:
        return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_non_finite)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise DemoSampleError(
            "sample_data_integrity_failed",
            f"无法读取 {label}",
            details={"relative_path": label, "rule": "json.read"},
        ) from exc


def read_jsonl(path: Path, *, relative_path: str | None = None) -> list[dict[str, Any]]:
    label = relative_path or path.name
    rows: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DemoSampleError(
            "sample_data_integrity_failed",
            f"无法读取 {label}",
            details={"relative_path": label, "rule": "jsonl.read"},
        ) from exc
    if not text.endswith("\n"):
        raise DemoSampleError(
            "sample_data_integrity_failed",
            f"{label} 缺少末尾换行",
            details={"relative_path": label, "rule": "jsonl.trailing_newline"},
        )
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line:
            raise DemoSampleError(
                "sample_data_integrity_failed",
                f"{label} 含空行",
                details={"relative_path": label, "rule": "jsonl.blank_line", "line": line_number},
            )
        try:
            value = json.loads(line, parse_constant=_reject_non_finite)
        except (ValueError, json.JSONDecodeError) as exc:
            raise DemoSampleError(
                "sample_data_integrity_failed",
                f"{label} 第 {line_number} 行不是有效 JSON",
                details={"relative_path": label, "rule": "jsonl.parse", "line": line_number},
            ) from exc
        if not isinstance(value, dict):
            raise DemoSampleError(
                "sample_data_integrity_failed",
                f"{label} 第 {line_number} 行不是对象",
                details={"relative_path": label, "rule": "jsonl.object", "line": line_number},
            )
        rows.append(value)
    return rows


def file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bundle_sha256(bundle_root: Path) -> str:
    lines = []
    for path in sorted(item for item in bundle_root.rglob("*") if item.is_file()):
        relative = path.relative_to(bundle_root).as_posix()
        if relative == "manifest.sha256":
            continue
        lines.append(f"{file_sha256(path)}\t{relative}")
    return sha256("\n".join(sorted(lines)).encode("utf-8")).hexdigest()


def _safe_member(root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        label = relative if isinstance(relative, str) and relative else "<invalid>"
        raise DemoSampleError(
            "sample_data_integrity_failed",
            "样本文件路径越界",
            details={"relative_path": label, "rule": "path.containment"},
        )
    candidate = root / path
    if candidate.is_symlink():
        raise DemoSampleError(
            "sample_data_integrity_failed",
            "样本文件不能是符号链接",
            details={"relative_path": path.as_posix(), "rule": "symlink"},
        )
    try:
        candidate.resolve(strict=True).relative_to(root.resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise DemoSampleError(
            "sample_data_integrity_failed",
            "样本文件不存在或超出 bundle",
            details={"relative_path": path.as_posix(), "rule": "path.containment"},
        ) from exc
    return candidate


def _bundle_integrity_error(relative_path: str, rule: str, message: str, *, dataset: str = "") -> DemoSampleError:
    details = {"relative_path": relative_path, "rule": rule}
    if dataset:
        details["dataset"] = dataset
    return DemoSampleError("sample_data_integrity_failed", message, details=details)


def _reject_bundle_symlinks(root: Path) -> None:
    for current, directories, files in os.walk(root, followlinks=False):
        for name in (*directories, *files):
            candidate = Path(current) / name
            if candidate.is_symlink():
                relative = candidate.relative_to(root).as_posix()
                raise DemoSampleError(
                    "sample_data_integrity_failed",
                    "样本 bundle 不能包含符号链接",
                    details={"relative_path": relative, "rule": "symlink"},
                )


def _schema_error(relative_path: str, rule: str, field: str, *, dataset: str = "") -> DemoSampleError:
    details = {"relative_path": relative_path, "rule": rule, "field": field}
    if dataset:
        details["dataset"] = dataset
    return DemoSampleError(
        "sample_data_integrity_failed",
        f"{relative_path} 未通过 {rule}",
        details=details,
    )


def _resolve_schema(root_schema: dict[str, Any], reference: str, *, dataset: str = "") -> dict[str, Any]:
    if not reference.startswith("#/$defs/"):
        raise _schema_error("schemas/datasets.schema.json", "schema.ref", reference, dataset=dataset)
    name = reference.removeprefix("#/$defs/")
    resolved = (root_schema.get("$defs") or {}).get(name)
    if not isinstance(resolved, dict):
        raise _schema_error("schemas/datasets.schema.json", "schema.ref", reference, dataset=dataset)
    return resolved


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "null":
        return value is None
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    return False


def _validate_json_schema(
    value: Any,
    schema: dict[str, Any],
    root_schema: dict[str, Any],
    *,
    relative_path: str,
    field: str,
    dataset: str = "",
) -> None:
    if "$ref" in schema:
        _validate_json_schema(
            value,
            _resolve_schema(root_schema, str(schema["$ref"]), dataset=dataset),
            root_schema,
            relative_path=relative_path,
            field=field,
            dataset=dataset,
        )
        return
    for item in schema.get("allOf", []):
        if isinstance(item, dict):
            _validate_json_schema(
                value,
                item,
                root_schema,
                relative_path=relative_path,
                field=field,
                dataset=dataset,
            )
    if "const" in schema and value != schema["const"]:
        raise _schema_error(relative_path, "schema.const", field, dataset=dataset)
    if "enum" in schema and value not in schema["enum"]:
        raise _schema_error(relative_path, "schema.enum", field, dataset=dataset)
    expected_type = schema.get("type")
    if expected_type is not None:
        expected_types = [expected_type] if isinstance(expected_type, str) else list(expected_type)
        if not any(_matches_type(value, item) for item in expected_types):
            raise _schema_error(relative_path, "schema.type", field, dataset=dataset)
    if "exclusiveMinimum" in schema and _matches_type(value, "number") and value <= schema["exclusiveMinimum"]:
        raise _schema_error(relative_path, "schema.exclusive_minimum", field, dataset=dataset)
    if isinstance(value, str) and schema.get("pattern") and not re.fullmatch(str(schema["pattern"]), value):
        raise _schema_error(relative_path, "schema.pattern", field, dataset=dataset)
    if isinstance(value, str) and schema.get("format") == "date":
        try:
            parsed_date = calendar_date.fromisoformat(value)
        except ValueError:
            raise _schema_error(relative_path, "schema.format", field, dataset=dataset) from None
        if parsed_date.isoformat() != value:
            raise _schema_error(relative_path, "schema.format", field, dataset=dataset)
    if isinstance(value, dict):
        required = schema.get("required") or []
        missing = [name for name in required if name not in value]
        if missing:
            raise _schema_error(
                relative_path,
                "schema.required",
                f"{field}.{missing[0]}" if field else missing[0],
                dataset=dataset,
            )
        properties = schema.get("properties") or {}
        additional = schema.get("additionalProperties", True)
        for key, item in value.items():
            child = f"{field}.{key}" if field else key
            if key in properties:
                _validate_json_schema(
                    item,
                    properties[key],
                    root_schema,
                    relative_path=relative_path,
                    field=child,
                    dataset=dataset,
                )
            elif additional is False:
                raise _schema_error(relative_path, "schema.additional_properties", child, dataset=dataset)
            elif isinstance(additional, dict):
                _validate_json_schema(
                    item,
                    additional,
                    root_schema,
                    relative_path=relative_path,
                    field=child,
                    dataset=dataset,
                )
    if isinstance(value, list):
        if len(value) < int(schema.get("minItems", 0)):
            raise _schema_error(relative_path, "schema.min_items", field, dataset=dataset)
        items = schema.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(value):
                _validate_json_schema(
                    item,
                    items,
                    root_schema,
                    relative_path=relative_path,
                    field=f"{field}[{index}]",
                    dataset=dataset,
                )


def _validate_row(spec: DatasetSpec, row: dict[str, Any]) -> None:
    missing = sorted(set(_COMMON_REQUIRED) - row.keys())
    if missing:
        raise _bundle_integrity_error(
            spec.path,
            "row.required",
            "样本行缺少通用字段",
            dataset=spec.dataset,
        )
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
        raise _bundle_integrity_error(
            spec.path,
            "row.identity",
            "样本行身份或模式不一致",
            dataset=spec.dataset,
        )
    if spec.symbols and row.get("symbol") not in spec.symbols:
        raise _bundle_integrity_error(
            spec.path,
            "row.object",
            "样本对象与 Dataset 不一致",
            dataset=spec.dataset,
        )
    for key in spec.primary_key:
        if row.get(key) is None or row.get(key) == "":
            raise _bundle_integrity_error(
                spec.path,
                "row.primary_key",
                "样本主键为空",
                dataset=spec.dataset,
            )
    if spec.first_date:
        value = row.get("date") or row.get("period_end") or row.get("snapshot_date")
        if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
            raise _bundle_integrity_error(
                spec.path,
                "row.date",
                "样本日期无效",
                dataset=spec.dataset,
            )
        if not spec.first_date <= value <= (spec.last_date or spec.first_date):
            raise _bundle_integrity_error(
                spec.path,
                "row.date_window",
                "样本日期超出固定窗口",
                dataset=spec.dataset,
            )
    for value in row.values():
        if isinstance(value, float) and not math.isfinite(value):
            raise _bundle_integrity_error(
                spec.path,
                "row.finite_number",
                "样本含非有限数值",
                dataset=spec.dataset,
            )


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
    unresolved_root = Path(bundle_root)
    if unresolved_root.is_symlink():
        raise DemoSampleError(
            "sample_data_integrity_failed",
            "活动样本 bundle 不能是符号链接",
            details={"relative_path": unresolved_root.name, "rule": "symlink"},
        )
    try:
        root = unresolved_root.resolve(strict=True)
    except OSError as exc:
        raise DemoSampleError(
            "sample_data_integrity_failed",
            "活动样本 bundle 不存在",
            details={"relative_path": unresolved_root.name, "rule": "path.exists"},
        ) from exc
    unresolved_index_root = Path(index_root) if index_root is not None else root.parent
    if unresolved_index_root.is_symlink():
        raise DemoSampleError(
            "sample_data_integrity_failed",
            "样本索引目录不能是符号链接",
            details={"relative_path": "index.json", "rule": "symlink"},
        )
    try:
        index_root = unresolved_index_root.resolve(strict=True)
    except OSError as exc:
        raise DemoSampleError(
            "sample_data_integrity_failed",
            "样本索引目录不存在",
            details={"relative_path": "index.json", "rule": "path.exists"},
        ) from exc
    index_path = index_root / "index.json"
    if index_path.is_symlink():
        raise DemoSampleError(
            "sample_data_integrity_failed",
            "样本 index.json 不能是符号链接",
            details={"relative_path": "index.json", "rule": "symlink"},
        )
    _reject_bundle_symlinks(root)
    index = read_json(index_path, relative_path="index.json")
    if not isinstance(index, dict) or index.get("schema_version") != SCHEMA_VERSION:
        raise DemoSampleError(
            "unsupported_sample_schema",
            "样本索引 schema 不受支持",
            details={"relative_path": "index.json", "rule": "fixture_schema_version"},
        )
    if index.get("active_bundle_id") != BUNDLE_ID:
        raise DemoSampleError("sample_bundle_missing", "活动样本 bundle 不存在")
    bundles = index.get("bundles")
    if not isinstance(bundles, list) or len(bundles) != 1 or not isinstance(bundles[0], dict):
        raise _bundle_integrity_error(
            "index.json",
            "index.active_bundle",
            "样本索引必须只包含一个活动 bundle",
        )
    index_entry = bundles[0]
    if index_entry.get("bundle_id") != BUNDLE_ID or index_entry.get("path") != root.name:
        raise _bundle_integrity_error(
            "index.json",
            "index.bundle_identity",
            "样本索引与 bundle 身份不一致",
        )

    manifest_path = root / "manifest.json"
    hash_path = root / "manifest.sha256"
    manifest = read_json(manifest_path, relative_path="manifest.json")
    if not isinstance(manifest, dict):
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.object",
            "样本 manifest 不是对象",
        )
    actual_manifest_sha = file_sha256(manifest_path)
    try:
        expected_manifest_sha = hash_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise _bundle_integrity_error(
            "manifest.sha256",
            "manifest.read",
            "样本 manifest 哈希文件缺失",
        ) from exc
    if expected_manifest_sha != actual_manifest_sha:
        raise _bundle_integrity_error(
            "manifest.sha256",
            "manifest.sha256",
            "样本 manifest 哈希不一致",
        )
    if index_entry.get("manifest_sha256") != actual_manifest_sha:
        raise _bundle_integrity_error(
            "index.json",
            "manifest.sha256",
            "样本索引 manifest 哈希不一致",
        )
    if manifest.get("provider_api_version") != PROVIDER_API_VERSION:
        raise DemoSampleError(
            "unsupported_sample_schema",
            "Provider API 版本不兼容",
            details={"relative_path": "manifest.json", "rule": "provider_api_version"},
        )
    if manifest.get("bundle_id") != BUNDLE_ID or manifest.get("provider_id") != PROVIDER_ID:
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.identity",
            "样本 manifest 身份不一致",
        )
    if manifest.get("schema_version") != SCHEMA_VERSION or manifest.get("data_origin") != "synthetic":
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.schema",
            "样本 manifest schema 或数据性质不一致",
        )
    if manifest.get("license") != "licenses/PBCIO-SYNTHETIC.md":
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.license",
            "样本 manifest 许可引用不一致",
        )
    if manifest.get("dataset_schema") != "schemas/datasets.schema.json":
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.dataset_schema",
            "样本 manifest schema 引用不一致",
        )
    schema_document = read_json(
        _safe_member(root, "schemas/datasets.schema.json"),
        relative_path="schemas/datasets.schema.json",
    )
    if not isinstance(schema_document, dict):
        raise _bundle_integrity_error(
            "schemas/datasets.schema.json",
            "schema.object",
            "样本 Dataset schema 不是对象",
        )
    expected_schema_document = dataset_schema_document()
    if schema_document != expected_schema_document:
        raise _bundle_integrity_error(
            "schemas/datasets.schema.json",
            "schema.frozen",
            "样本 Dataset schema 与代码冻结契约不一致",
        )
    if manifest.get("as_of") != AS_OF:
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.as_of",
            "样本 as_of 不一致",
        )
    if manifest.get("requested_window") != {"start": WINDOW_START, "end": WINDOW_END}:
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.window",
            "样本窗口不一致",
        )
    for field in ("read_only", "network_required", "credential_required"):
        expected = field == "read_only"
        if manifest.get(field) is not expected:
            raise _bundle_integrity_error(
                "manifest.json",
                "manifest.read_only_contract",
                f"样本 {field} 不符合只读契约",
            )

    dataset_entries = manifest.get("datasets")
    if not isinstance(dataset_entries, list):
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.datasets",
            "样本 manifest 缺少 Dataset 表",
        )
    by_key = {item.get("key"): item for item in dataset_entries if isinstance(item, dict)}
    if set(by_key) != set(SPECS_BY_KEY):
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.dataset_set",
            "样本 Dataset 集合不一致",
        )

    rows_by_key: dict[str, tuple[dict[str, Any], ...]] = {}
    dataset_health = []
    expected_files = {"manifest.json", "manifest.sha256"}
    for spec in DATASET_SPECS:
        entry = by_key[spec.key]
        path = _safe_member(root, str(entry.get("path", "")))
        relative = path.relative_to(root).as_posix()
        if relative != spec.path:
            raise _bundle_integrity_error(
                relative,
                "dataset.path",
                "Dataset 路径与契约不一致",
                dataset=spec.dataset,
            )
        expected_files.add(relative)
        if entry.get("dataset") != spec.dataset or entry.get("asset_type") != spec.asset_type:
            raise _bundle_integrity_error(
                relative,
                "dataset.identity",
                "Dataset 名称或资产类型不一致",
                dataset=spec.dataset,
            )
        if entry.get("schema_ref") != dataset_schema_ref(spec):
            raise _bundle_integrity_error(
                relative,
                "dataset.schema_ref",
                "Dataset schema 引用不一致",
                dataset=spec.dataset,
            )
        if entry.get("primary_key") != list(spec.primary_key):
            raise _bundle_integrity_error(
                relative,
                "dataset.primary_key",
                "Dataset 主键不一致",
                dataset=spec.dataset,
            )
        actual_sha = file_sha256(path)
        if entry.get("sha256") != actual_sha:
            raise _bundle_integrity_error(
                relative,
                "sha256",
                "Dataset 文件哈希不一致",
                dataset=spec.dataset,
            )
        if entry.get("size") != path.stat().st_size:
            raise _bundle_integrity_error(
                relative,
                "file.size",
                "Dataset 文件大小不一致",
                dataset=spec.dataset,
            )
        rows = read_jsonl(path, relative_path=relative)
        if len(rows) != spec.row_count or entry.get("row_count") != spec.row_count:
            raise _bundle_integrity_error(
                relative,
                "dataset.row_count",
                "Dataset 行数不一致",
                dataset=spec.dataset,
            )
        for row in rows:
            _validate_row(spec, row)
            _validate_json_schema(
                row,
                {"$ref": entry["schema_ref"]},
                expected_schema_document,
                relative_path=relative,
                field="",
                dataset=spec.dataset,
            )
        keys = [tuple(row.get(field) for field in spec.primary_key) for row in rows]
        if len(keys) != len(set(keys)):
            raise _bundle_integrity_error(
                relative,
                "dataset.primary_key_unique",
                "Dataset 主键重复",
                dataset=spec.dataset,
            )
        if spec.first_date:
            dates = [row.get("date") or row.get("period_end") or row.get("snapshot_date") for row in rows]
            if dates != sorted(dates):
                raise _bundle_integrity_error(
                    relative,
                    "dataset.date_order",
                    "Dataset 日期未按升序排列",
                    dataset=spec.dataset,
                )
            if min(dates) != spec.first_date or max(dates) != spec.last_date:
                raise _bundle_integrity_error(
                    relative,
                    "dataset.date_range",
                    "Dataset 日期范围不一致",
                    dataset=spec.dataset,
                )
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
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.assets",
            "样本 manifest 缺少资产文件哈希",
        )
    asset_paths = set()
    for asset in assets:
        if not isinstance(asset, dict):
            raise _bundle_integrity_error(
                "manifest.json",
                "manifest.asset_entry",
                "样本资产条目无效",
            )
        path = _safe_member(root, str(asset.get("path", "")))
        relative = path.relative_to(root).as_posix()
        asset_paths.add(relative)
        expected_files.add(relative)
        if asset.get("size") != path.stat().st_size:
            raise _bundle_integrity_error(
                relative,
                "file.size",
                "样本资产大小不一致",
            )
        if asset.get("sha256") != file_sha256(path):
            raise _bundle_integrity_error(
                relative,
                "sha256",
                "样本资产哈希不一致",
            )
    if asset_paths != {"schemas/datasets.schema.json", "licenses/PBCIO-SYNTHETIC.md"}:
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.asset_set",
            "样本 schema 或许可文件集合不一致",
        )
    actual_files = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    if actual_files != expected_files:
        unregistered = sorted(actual_files - expected_files)
        raise _bundle_integrity_error(
            unregistered[0] if unregistered else "manifest.json",
            "file.unregistered",
            "样本 bundle 含未登记文件",
        )

    task_ids = tuple(item.get("task_id") for item in manifest.get("tasks", []) if isinstance(item, dict))
    if task_ids != TASK_IDS:
        raise _bundle_integrity_error(
            "manifest.json",
            "manifest.tasks",
            "六类任务定义不完整",
        )
    known_datasets = {spec.dataset for spec in DATASET_SPECS}
    for row in rows_by_key["assistant_context"]:
        refs = row.get("data_refs")
        if not isinstance(refs, list) or not refs:
            raise _bundle_integrity_error(
                "assistant/contexts.jsonl",
                "ai_context.data_refs",
                "AI 上下文缺少 DataRefs",
                dataset="assistant_context",
            )
        if any(not isinstance(ref, dict) or ref.get("dataset") not in known_datasets for ref in refs):
            raise _bundle_integrity_error(
                "assistant/contexts.jsonl",
                "ai_context.dataset_ref",
                "AI 上下文引用未知 Dataset",
                dataset="assistant_context",
            )

    actual_bundle_sha = bundle_sha256(root)
    if index_entry.get("bundle_sha256") != actual_bundle_sha:
        raise _bundle_integrity_error(
            "index.json",
            "bundle.sha256",
            "样本 bundle 哈希不一致",
        )
    return ValidatedSampleBundle(
        root=root,
        manifest=copy.deepcopy(manifest),
        index=copy.deepcopy(index),
        rows_by_key=rows_by_key,
        dataset_health=tuple(dataset_health),
        bundle_sha256=actual_bundle_sha,
    )
