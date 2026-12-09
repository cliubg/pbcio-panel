"""Read-only independent provider for the bundled PBCIO sample dataset."""

from __future__ import annotations

import copy
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .schema import (
    BUNDLE_ID,
    DATASET_SPECS,
    PROVIDER_ID,
    PROVIDER_KIND,
    SCHEMA_VERSION,
    DatasetSpec,
    DemoSampleError,
    ValidatedSampleBundle,
    read_json,
    validate_sample_bundle,
)


def default_bundle_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent)) / "app" / "pbcio_demo"
    return Path(__file__).resolve().parents[4] / "packaging" / "pbcio_demo_bundles"


class BundledSampleProvider:
    provider_id = PROVIDER_ID
    provider_kind = PROVIDER_KIND

    def __init__(self, bundle_root: Path | None = None) -> None:
        self.bundle_root = Path(bundle_root or default_bundle_root()).resolve()
        self._lock = threading.RLock()
        self._validated: ValidatedSampleBundle | None = None
        self._failure_receipt: dict[str, Any] | None = None

    def _bundle(self) -> ValidatedSampleBundle:
        with self._lock:
            if self._validated is not None:
                return self._validated
            try:
                index_path = self.bundle_root / "index.json"
                if index_path.is_symlink():
                    raise DemoSampleError(
                        "sample_data_integrity_failed",
                        "样本 index.json 不能是符号链接",
                        details={"relative_path": "index.json", "rule": "symlink"},
                    )
                if not index_path.is_file():
                    raise DemoSampleError("sample_bundle_missing", "内置样本 bundle 不存在")
                index = read_json(index_path, relative_path="index.json")
                active_id = index.get("active_bundle_id") if isinstance(index, dict) else None
                bundles = index.get("bundles") if isinstance(index, dict) else None
                if active_id != BUNDLE_ID or not isinstance(bundles, list) or len(bundles) != 1:
                    raise DemoSampleError("sample_bundle_missing", "活动样本 bundle 不存在")
                relative = bundles[0].get("path") if isinstance(bundles[0], dict) else None
                if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
                    raise DemoSampleError("sample_data_integrity_failed", "样本索引路径无效")
                bundle_path = self.bundle_root / relative
                if bundle_path.is_symlink():
                    raise DemoSampleError(
                        "sample_data_integrity_failed",
                        "活动样本 bundle 不能是符号链接",
                        details={"relative_path": relative, "rule": "symlink"},
                    )
                if not bundle_path.is_dir():
                    raise DemoSampleError("sample_bundle_missing", "内置样本 bundle 不存在")
                self._validated = validate_sample_bundle(bundle_path, index_root=self.bundle_root)
                self._failure_receipt = None
            except DemoSampleError as exc:
                if exc.code in {"sample_data_integrity_failed", "unsupported_sample_schema"}:
                    self._failure_receipt = self._failed_health(exc)
                raise
            except (OSError, TypeError, KeyError) as exc:
                raise DemoSampleError("sample_bundle_missing", "内置样本 bundle 不可用") from exc
            return self._validated

    def manifest(self) -> dict[str, Any]:
        return self._bundle().public_manifest()

    def tasks(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._bundle().manifest["tasks"])

    def health(self) -> dict[str, Any]:
        with self._lock:
            try:
                return self._bundle().health()
            except DemoSampleError as exc:
                if exc.code not in {"sample_data_integrity_failed", "unsupported_sample_schema"}:
                    raise
                receipt = self._failure_receipt or self._failed_health(exc)
                self._failure_receipt = copy.deepcopy(receipt)
                return receipt

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        params = dict(params or {})
        validated = self._bundle()
        requested_asset_type = str(params.get("asset_type") or "").strip()
        spec = self._select_spec(dataset, requested_asset_type)
        rows = copy.deepcopy(list(validated.rows_by_key[spec.key]))
        if requested_asset_type:
            rows = [row for row in rows if row.get("asset_type") == requested_asset_type]
            if not rows:
                raise DemoSampleError(
                    "sample_asset_type_mismatch",
                    "内置样本资产类型不匹配",
                    details={"dataset": dataset, "asset_type": requested_asset_type},
                )
        symbol = str(params.get("symbol") or "").strip()
        if symbol:
            rows = [row for row in rows if row.get("symbol") == symbol]
            if not rows:
                raise DemoSampleError(
                    "sample_object_not_found",
                    "内置样本中没有该对象",
                    details={"dataset": dataset, "symbol": symbol},
                )
        start = str(params.get("start_date") or "")
        end = str(params.get("end_date") or "")
        window_start = str(validated.manifest["requested_window"]["start"])
        window_end = str(validated.manifest["requested_window"]["end"])
        if start and start < window_start:
            raise DemoSampleError("sample_window_outside_bundle", "所选日期超出内置样本范围")
        if end and end > window_end:
            raise DemoSampleError("sample_window_outside_bundle", "所选日期超出内置样本范围")
        if start and end and start > end:
            raise DemoSampleError("sample_window_outside_bundle", "起始日期晚于结束日期")
        if spec.first_date and (start or end):
            rows = [
                row for row in rows
                if _observation_date(row) is not None
                and (not start or _observation_date(row) >= start)
                and (not end or _observation_date(row) <= end)
            ]
            if not rows:
                raise DemoSampleError("sample_window_outside_bundle", "所选窗口没有内置样本")

        dates = [value for row in rows if (value := _observation_date(row)) is not None]
        row_asset_types = {str(row.get("asset_type")) for row in rows if row.get("asset_type")}
        object_type = next(iter(row_asset_types)) if len(row_asset_types) == 1 else "catalog"
        object_id = symbol or (str(rows[0]["symbol"]) if len({row.get("symbol") for row in rows}) == 1 else "all")
        return {
            "schema_version": SCHEMA_VERSION,
            "data_mode": "sample",
            "provider_id": PROVIDER_ID,
            "provider_kind": PROVIDER_KIND,
            "snapshot_id": validated.bundle_id,
            "source": PROVIDER_ID,
            "data_origin": "synthetic",
            "read_only": True,
            "dataset": spec.dataset,
            "object": {
                "kind": object_type,
                "id": object_id,
                "market": rows[0].get("market") if rows else None,
                "currency": rows[0].get("currency") if rows else None,
            },
            "filters": {
                "asset_type": params.get("asset_type") or None,
                "symbol": symbol or None,
                "start_date": start or None,
                "end_date": end or None,
            },
            "generation": None,
            "coverage": {
                "first_date": min(dates) if dates else None,
                "last_date": max(dates) if dates else None,
                "rows": len(rows),
                "complete": True,
            },
            "rows": rows,
            "health": {
                "status": "ready",
                "checksum_matched": True,
                "network_used": False,
            },
        }

    @staticmethod
    def _select_spec(dataset: str, asset_type: str) -> DatasetSpec:
        candidates = [item for item in DATASET_SPECS if item.dataset == dataset]
        if not candidates:
            raise DemoSampleError(
                "sample_dataset_not_found",
                "内置样本不支持该 Dataset",
                details={"dataset": dataset},
            )
        if dataset in {"daily", "series"}:
            if not asset_type:
                raise DemoSampleError(
                    "sample_asset_type_required",
                    "该 Dataset 需要 asset_type",
                    details={"dataset": dataset},
                )
            candidates = [item for item in candidates if item.asset_type == asset_type]
            if not candidates:
                raise DemoSampleError(
                    "sample_asset_type_mismatch",
                    "内置样本资产类型不匹配",
                    details={"dataset": dataset, "asset_type": asset_type},
                )
        elif asset_type and dataset != "catalog":
            candidates = [item for item in candidates if item.asset_type == asset_type]
            if not candidates:
                raise DemoSampleError(
                    "sample_asset_type_mismatch",
                    "内置样本资产类型不匹配",
                    details={"dataset": dataset, "asset_type": asset_type},
                )
        if len(candidates) != 1:
            raise DemoSampleError(
                "sample_object_not_found",
                "无法唯一确定内置样本 Dataset",
                details={"dataset": dataset, "asset_type": asset_type or None},
            )
        return candidates[0]

    def _failed_health(self, error: DemoSampleError) -> dict[str, Any]:
        details = error.details if isinstance(error.details, dict) else {}
        relative_path = details.get("relative_path") or details.get("path") or "index.json"
        if (
            not isinstance(relative_path, str)
            or not relative_path
            or Path(relative_path).is_absolute()
            or ".." in Path(relative_path).parts
        ):
            relative_path = "index.json"
        rule = details.get("rule") if isinstance(details.get("rule"), str) else "validation"
        issue: dict[str, Any] = {
            "relative_path": relative_path,
            "rule": rule,
        }
        if isinstance(details.get("field"), str):
            issue["field"] = details["field"]
        if isinstance(details.get("dataset"), str):
            issue["dataset"] = details["dataset"]
        issue["message"] = error.message
        return {
            "schema_version": SCHEMA_VERSION,
            "data_mode": "sample",
            "provider_id": PROVIDER_ID,
            "bundle_id": BUNDLE_ID,
            "status": "incompatible" if error.code == "unsupported_sample_schema" else "failed",
            "checked_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "network_used": False,
            "credential_used": False,
            "manifest_sha256": None,
            "bundle_sha256": None,
            "datasets": [],
            "issues": [issue],
        }


def _observation_date(row: dict[str, Any]) -> str | None:
    value = row.get("date") or row.get("period_end") or row.get("snapshot_date")
    return str(value) if value is not None else None
