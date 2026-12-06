"""Persist one copy of each publication receipt while retaining the read contract."""
from __future__ import annotations

import hashlib
import json


def metadata_digest(metadata: dict) -> str:
    content = json.dumps(metadata, sort_keys=True, ensure_ascii=False, allow_nan=False,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(content).hexdigest()


def compact_manifest(manifest: dict) -> dict:
    encoded = {**manifest, "storage_schema": 2, "datasets": {}, "publication_metadata": {}}
    blocks = encoded["publication_metadata"]
    fingerprints: dict[int, str] = {}
    for dataset, providers in manifest["datasets"].items():
        target = encoded["datasets"].setdefault(dataset, {})
        for provider, entries in providers.items():
            output = target.setdefault(provider, {})
            for identity, entry in entries.items():
                node = entry.copy()
                metadata = node.get("metadata")
                if isinstance(metadata, dict) and metadata:
                    key = fingerprints.get(id(metadata))
                    if key is None:
                        key = metadata_digest(metadata)
                        fingerprints[id(metadata)] = key
                    blocks.setdefault(key, metadata)
                    node.pop("metadata")
                    node["metadata_ref"] = key
                output[identity] = node
    return encoded


def read_manifest_payload(payload: dict) -> dict:
    storage_schema = payload.get("storage_schema", 1)
    if storage_schema == 1:
        return payload
    blocks = payload.get("publication_metadata")
    if storage_schema != 2 or not isinstance(blocks, dict):
        raise ValueError("研究归档索引的存储版本不可读")
    if any(not isinstance(metadata, dict) or metadata_digest(metadata) != key for key, metadata in blocks.items()):
        raise ValueError("研究归档索引的发布回执校验失败")
    for providers in payload.get("datasets", {}).values():
        for entries in providers.values():
            for entry in entries.values():
                if "metadata_ref" in entry:
                    key = entry.pop("metadata_ref")
                    metadata = blocks.get(key) if isinstance(key, str) else None
                    if not isinstance(metadata, dict) or "metadata" in entry:
                        raise ValueError("研究归档索引缺少有效的发布回执")
                    entry["metadata"] = metadata
    payload.pop("publication_metadata")
    payload.pop("storage_schema")
    return payload
