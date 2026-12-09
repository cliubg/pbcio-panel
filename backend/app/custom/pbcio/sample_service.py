"""Read-only HTTP-facing adapter for the bundled PBCIO sample provider."""

from __future__ import annotations

import copy
import threading
from pathlib import Path
from typing import Any

from fastapi import Request

from app.data_providers.pbcio_demo.provider import BundledSampleProvider
from app.data_providers.pbcio_demo.schema import DemoSampleError

_provider_lock = threading.Lock()
_default_provider: BundledSampleProvider | None = None


def get_sample_provider(request: Request) -> BundledSampleProvider:
    injected = getattr(request.app.state, "pbcio_demo_provider", None)
    if isinstance(injected, BundledSampleProvider):
        return injected
    global _default_provider
    with _provider_lock:
        if _default_provider is None:
            _default_provider = BundledSampleProvider()
        return _default_provider


def catalog(provider: BundledSampleProvider) -> dict[str, Any]:
    manifest = provider.manifest()
    health = provider.health()
    return {
        "schema_version": manifest["schema_version"],
        "active_bundle_id": manifest["bundle_id"],
        "provider_id": provider.provider_id,
        "provider_kind": provider.provider_kind,
        "data_origin": manifest["data_origin"],
        "as_of": manifest["as_of"],
        "read_only": manifest["read_only"],
        "network_required": manifest["network_required"],
        "credential_required": manifest["credential_required"],
        "tasks": copy.deepcopy(provider.tasks()),
        "health": {"status": health["status"]},
    }


def manifest(provider: BundledSampleProvider, bundle_id: str) -> dict[str, Any]:
    payload = provider.manifest()
    if bundle_id != payload["bundle_id"]:
        raise DemoSampleError("sample_bundle_missing", "内置样本 bundle 不存在")
    return payload


def health(provider: BundledSampleProvider, bundle_id: str) -> dict[str, Any]:
    payload = provider.health()
    if bundle_id != payload["bundle_id"]:
        raise DemoSampleError("sample_bundle_missing", "内置样本 bundle 不存在")
    return payload


def observation(
    provider: BundledSampleProvider,
    bundle_id: str,
    dataset: str,
    params: dict[str, Any],
    *,
    source: str = "",
) -> dict[str, Any]:
    if not bundle_id or bundle_id != provider.manifest()["bundle_id"]:
        raise DemoSampleError("sample_bundle_missing", "内置样本 bundle 不存在")
    if source and source != provider.provider_id:
        raise DemoSampleError(
            "sample_source_invalid",
            "样本模式不能指定真实数据来源",
            details={"source": source},
        )
    return provider.fetch(dataset, params)


def error_detail(error: DemoSampleError, *, dataset: str = "", bundle_id: str = "") -> tuple[int, dict[str, Any]]:
    status = {
        "sample_bundle_missing": 404,
        "sample_dataset_not_found": 404,
        "sample_object_not_found": 404,
        "sample_window_outside_bundle": 422,
        "sample_asset_type_required": 422,
        "sample_asset_type_mismatch": 422,
        "sample_source_invalid": 422,
        "unsupported_sample_schema": 409,
        "sample_data_integrity_failed": 503,
    }.get(error.code, 500)
    details = copy.deepcopy(error.details)
    detail = {
        "code": error.code,
        "message": error.message,
        "data_mode": "sample",
        "bundle_id": bundle_id or None,
        "dataset": dataset or details.get("dataset"),
        "object_id": details.get("symbol"),
        "recovery": "inspect_sample_bundle" if status >= 500 else "adjust_request",
    }
    relative_path = details.get("relative_path") or details.get("path")
    if (
        isinstance(relative_path, str)
        and relative_path
        and not Path(relative_path).is_absolute()
        and ".." not in Path(relative_path).parts
    ):
        detail["relative_path"] = relative_path
    if isinstance(details.get("rule"), str):
        detail["rule"] = details["rule"]
    if isinstance(details.get("field"), str):
        detail["field"] = details["field"]
    return status, detail
