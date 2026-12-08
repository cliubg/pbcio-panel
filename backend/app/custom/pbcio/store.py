"""Versioned research tables using TSP's Parquet and atomic-file primitives."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

from app.services.fs_utils import atomic_write_parquet, atomic_write_text
from app.services.mining_process_lock import MiningProcessLock, MiningProcessLockError

from .manifest_codec import compact_manifest, read_manifest_payload

_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_FUND_REFERENCE_PREFIX = "__all__fund_reference_"
_FUND_REFERENCE_DATASETS = {"fund_profiles", "fund_managers"}
_DIRECTORIES = {"catalog", "issuer_reference", "fund_profiles", "fund_classifications", "fund_managers", "futures_contracts"}
_COVERAGE_DATE_ROLES = {
    "futures_contracts": "合约上市日",
    "daily": "行情交易日",
    "futures_daily": "期货交易日",
    "yield_curve": "收益率观察日",
    "fund_nav": "净值日",
    "fund_money_yield": "基金估值日",
    "fund_holdings": "持仓报告期末",
    "fund_filings": "基金公告送出日",
    "financials": "财务报告期末",
    "filings": "公告或申报日期",
}


def is_directory_dataset(dataset: str) -> bool:
    return dataset in _DIRECTORIES


_VERSION_FIELDS = (
    "record_id", "accession", "period_start", "period_end", "form", "table",
    "field", "indicator", "term_years", "rating", "curve_id", "price_basis",
    "begin_date", "end_date", "manager_id", "manager_name", "name", "currency", "unit",
)
_READ_SNAPSHOT: ContextVar[tuple[str, dict] | None] = ContextVar("pbcio_read_snapshot", default=None)


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any, *, private: bool = False, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        path, json.dumps(value, ensure_ascii=False, allow_nan=False,
                         indent=None if compact else 2, separators=(",", ":") if compact else None),
        mode=0o600 if private else None, durable=True,
    )


def _valid_name(value: str) -> str:
    if not _NAME.fullmatch(value):
        raise ValueError("无效的数据集或来源标识")
    return value


def _row_key(row: dict) -> str:
    if row.get("record_id"):
        return hashlib.sha256(f"{row['symbol']}|{row['record_id']}".encode()).hexdigest()
    identity = [row.get("symbol", ""), row.get("date", "")]
    identity.extend(row.get(field) for field in _VERSION_FIELDS)
    if row.get("date_role") == "fund_yield_date" and row.get("source_share_class"):
        identity.append(row["source_share_class"])
    return hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _snapshot_matches(row: dict, scope: dict) -> bool:
    values = {**row, "source_reported_status": row.get("source_reported_status", row.get("status")),
              "fund_market": row.get("fund_market", row.get("source_market"))}
    return all(key in values and values[key] == value for key, value in scope.items())


def _listed_nav_symbol(row: dict) -> str | None:
    evidence = row.get("nav_registration_evidence")
    if not isinstance(evidence, dict) or evidence.get("symbol") != row["symbol"]:
        return None
    listed = evidence.get("listed_symbol")
    code = row["symbol"].removesuffix(".OF")
    return listed if isinstance(listed, str) and listed in (code + ".SH", code + ".SZ") else None


def _symbol_entries(entities: dict, symbol: str, *, registered_nav: bool) -> list[dict]:
    selected = [entities[symbol]] if symbol in entities else []
    if registered_nav and symbol.endswith((".SH", ".SZ")):
        canonical = symbol.rsplit(".", 1)[0] + ".OF"
        entry = entities.get(canonical)
        if entry and entry.get("nav_registration_index", {}).get(symbol) == canonical:
            selected.append(entry)
    bucket = _fund_reference_partition(symbol)
    selected.extend(entry for key, entry in entities.items()
                    if key.startswith("__all__") and (not key.startswith(_FUND_REFERENCE_PREFIX) or key == bucket))
    return selected


def _fund_reference_partition(symbol: str) -> str:
    return _FUND_REFERENCE_PREFIX + (symbol[0] if symbol and symbol[0].isascii() and symbol[0].isdigit() else "other")


def _resolve_nav_registration_reads(rows: list[dict]) -> list[dict]:
    """Retain original venue records and flag disagreements with linked values."""
    linked = {row["date"]: row for row in rows if row.get("nav_canonical_symbol")}
    if not linked:
        return rows
    direct_dates = {row["date"] for row in rows if row["source"] == "csrc_eid" and not row.get("nav_canonical_symbol")}
    output = []
    for row in rows:
        if row["source"] == "csrc_eid" and row["date"] in direct_dates and (candidate := linked.get(row["date"])):
            if row.get("nav_canonical_symbol"):
                continue
            if any(row.get(key) != candidate.get(key) for key in ("unit_nav", "accum_nav", "unit", "currency", "source_fund_id")):
                row = {**row, "nav_registration_conflict": True}
        output.append(row)
    return output


class ResearchStore:
    def __init__(self, data_dir: Path):
        self.root = Path(data_dir) / "pbcio"
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / "manifest.json"
        self._mutex = threading.RLock()
        self._writer = MiningProcessLock(self.root / "publish")
        self._manifest_cache: dict | None = None
        self._manifest_stat: tuple | None = None
        self._bulk_symbol_cache: dict[str, set[str]] = {}
        self._coverage_lock = threading.RLock()
        self._coverage_view: tuple[dict, str, list[dict]] | None = None

    @contextmanager
    def _publish_guard(self):
        with self._mutex:
            deadline = time.monotonic() + 30
            while True:
                try:
                    self._writer.acquire(role="pbcio-publish")
                    break
                except MiningProcessLockError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
            try:
                yield
            finally:
                self._writer.release()

    def manifest(self) -> dict:
        snapshot = _READ_SNAPSHOT.get()
        if snapshot is not None and snapshot[0] == str(self.root.resolve()):
            return snapshot[1]
        try:
            stat = self.manifest_path.stat()
            identity = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
        except FileNotFoundError:
            return {"schema": 1, "generation": 0, "datasets": {}}
        # The published object is immutable. Readers may retain it while a
        # writer stages the next version, as with TSP's generation-bound views.
        cached = self._manifest_cache
        if cached is not None and identity == self._manifest_stat:
            return cached
        with self._mutex:
            try:
                stat = self.manifest_path.stat()
                identity = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
            except FileNotFoundError:
                return {"schema": 1, "generation": 0, "datasets": {}}
            if identity != self._manifest_stat:
                self._manifest_cache = read_manifest_payload(read_json(self.manifest_path, {}))
                self._manifest_stat = identity
            return self._manifest_cache

    @contextmanager
    def read_snapshot(self, manifest: dict):
        token = _READ_SNAPSHOT.set((str(self.root.resolve()), manifest))
        try:
            yield
        finally:
            _READ_SNAPSHOT.reset(token)

    def publish(self, dataset: str, source: str, rows: list[dict], metadata: dict | None = None,
                *, entity_metadata: dict[str, dict] | None = None) -> dict:
        """Commit immutable objects first, then atomically publish their pointers."""
        snapshot = _READ_SNAPSHOT.get()
        if snapshot is not None and snapshot[0] == str(self.root.resolve()):
            raise RuntimeError("固定研究版本只允许读取")
        _valid_name(dataset)
        _valid_name(source)
        if not rows:
            raise ValueError("来源返回空数据，保留上次有效发布")
        grouped: dict[str, list[dict]] = defaultdict(list)
        bulk_by_date = dataset in {"fund_nav", "trading_status"} and len({row.get("symbol") for row in rows}) > 1000
        if (dataset == "fund_money_yield" or (dataset == "fund_nav" and source == "csrc_eid")) and (metadata or {}).get("market_batch"):
            bulk_by_date = True
        for original in rows:
            row = dict(original)
            row["source"] = source
            symbol = str(row.get("symbol") or row.get("series_id") or row.get("code") or dataset)
            row["symbol"] = symbol
            row["date"] = str(row.get("date") or row.get("period_end") or row.get("nav_date") or "")
            # Enforce serializability before touching a published snapshot.
            json.dumps(row, allow_nan=False)
            entity = "__all__" if dataset in _DIRECTORIES else symbol
            if dataset in _FUND_REFERENCE_DATASETS and source == "csrc_eid":
                entity = _fund_reference_partition(symbol)
            if bulk_by_date:
                entity = "__all__" + row["date"]
            if dataset in {"catalog", "issuer_reference"} and metadata and metadata.get("scope"):
                entity += "_" + hashlib.sha256(str(metadata["scope"]).encode()).hexdigest()[:16]
            grouped[entity].append(row)
        if entity_metadata and entity_metadata.keys() - grouped.keys():
            raise ValueError("标的回执引用了本批未发布的标的")
        with self._publish_guard():
            manifest = copy.deepcopy(self.manifest())
            complete = not (metadata or {}).get("partial") and not (metadata or {}).get("incremental")
            if dataset == "catalog" and (metadata or {}).get("replace_source") and complete:
                manifest["datasets"].setdefault(dataset, {})[source] = {}
            entries = manifest["datasets"].setdefault(dataset, {}).setdefault(source, {})
            written = 0
            for entity, incoming in grouped.items():
                existing = entries.get(entity)
                previous = self._read_object(existing) if existing and not ((metadata or {}).get("replace_entities") and complete) else []
                scopes = list((metadata or {}).get("snapshot_scopes") or [])
                if "snapshot_scope" in (metadata or {}):
                    scopes.append(metadata["snapshot_scope"])
                if complete and dataset in {"fund_profiles", "fund_managers", "fund_holdings"} and scopes:
                    previous = [row for row in previous if not any(_snapshot_matches(row, scope) for scope in scopes)]
                if dataset in {"catalog", "issuer_reference"}:
                    merged = {row["symbol"]: row for row in previous} if not complete else {}
                    merged.update({row["symbol"]: row for row in incoming})
                elif dataset in {"fund_profiles", "fund_classifications"}:
                    merged = {row["symbol"]: row for row in previous}
                    merged.update({row["symbol"]: row for row in incoming
                                   if dataset != "fund_profiles" or source != "csrc_eid"
                                   or row["date"] >= merged.get(row["symbol"], {}).get("date", "")})
                else:
                    merged = {_row_key(row): row for row in previous}
                    merged.update({_row_key(row): row for row in incoming})
                ordered = sorted(merged.values(), key=lambda row: (row["date"], row["symbol"], _row_key(row)))
                serialized = [
                    {"symbol": row["symbol"], "date": row["date"], "payload": json.dumps(row, ensure_ascii=False, allow_nan=False)}
                    for row in ordered
                ]
                fingerprint = hashlib.sha256(
                    json.dumps(serialized, ensure_ascii=False, sort_keys=True).encode(),
                ).hexdigest()
                relative = Path("objects") / dataset / source / f"{fingerprint}.parquet"
                target = self.root / relative
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write_parquet(pl.DataFrame(serialized), target)
                dates = [row["date"] for row in ordered if row["date"]]
                usable_dates = [day for day in dates if day <= datetime.now(UTC).date().isoformat()]
                entries[entity] = {
                    "path": str(relative), "sha256": fingerprint,
                    "rows": len(ordered), "first_date": min(dates) if dates else None,
                    "last_date": max(dates) if dates else None,
                    "latest_observed_date": max(usable_dates) if usable_dates else None,
                    "symbols": len({row["symbol"] for row in ordered}),
                    "future_dated_rows": sum(day > datetime.now(UTC).date().isoformat() for day in dates),
                    "updated_at": now_iso(), "metadata": (entity_metadata or {}).get(entity, metadata or {}),
                }
                if dataset == "fund_nav" and source == "csrc_eid":
                    links = {listed: row["symbol"] for row in ordered if (listed := _listed_nav_symbol(row))}
                    if links:
                        entries[entity]["nav_registration_index"] = links
                written += len(incoming)
            manifest["generation"] += 1
            manifest["published_at"] = now_iso()
            write_json(self.manifest_path, compact_manifest(manifest), compact=True)
            stat = self.manifest_path.stat()
            self._manifest_cache = manifest
            self._manifest_stat = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
            return {"rows_received": written, "entities": len(grouped), "generation": manifest["generation"]}

    def _read_object(
        self, entry: dict, *, symbol: str | None = None, start: str = "", end: str = "",
        tail: int | None = None, registered_nav: bool = False,
    ) -> list[dict]:
        relative = Path(entry["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("发布索引包含无效路径")
        frame = pl.scan_parquet(self.root / relative)
        linked_symbol = entry.get("nav_registration_index", {}).get(symbol) if symbol and registered_nav else None
        if linked_symbol:
            frame = frame.filter(pl.col("symbol").is_in([symbol, linked_symbol]))
        elif symbol:
            frame = frame.filter(pl.col("symbol") == symbol)
        if start:
            frame = frame.filter(pl.col("date") >= start)
        if end:
            frame = frame.filter(pl.col("date") <= end)
        frame = frame.select("payload")
        if tail is not None and not linked_symbol:
            # Publication sorts by date, symbol and record identity. Filter the
            # committed object first, then decode only the requested preview.
            frame = frame.tail(tail)
        rows = [json.loads(value) for value in frame.collect()["payload"]]
        if linked_symbol:
            rows = [row if row["symbol"] == symbol else {**row, "symbol": symbol, "nav_canonical_symbol": linked_symbol}
                    for row in rows if row["symbol"] == symbol or _listed_nav_symbol(row) == symbol]
            if tail is not None:
                rows = rows[-tail:]
        return rows

    def latest_daily(self, *, source: str, symbol: str, end: str = "", limit: int = 2) -> list[dict]:
        _valid_name(source)
        entries = self.manifest()["datasets"].get("daily", {}).get(source, {})
        entry = entries.get(symbol)
        count = max(1, min(limit, 1000000))
        if entry and entry.get("symbols") == 1 and not any(key.startswith("__all__") for key in entries):
            return self._read_object(entry, symbol=symbol, end=end, tail=count)
        return self.rows("daily", source=source, symbol=symbol, end=end, limit=count)

    def rows(
        self, dataset: str, *, symbol: str | None = None, source: str | None = None,
        start: str = "", end: str = "", limit: int = 10000,
    ) -> list[dict]:
        _valid_name(dataset)
        if source:
            _valid_name(source)
        providers = self.manifest()["datasets"].get(dataset, {})
        records: list[dict] = []
        for provider, entities in providers.items():
            if source and provider != source:
                continue
            registered_nav = dataset == "fund_nav" and provider == "csrc_eid"
            if symbol:
                selected = _symbol_entries(entities, symbol, registered_nav=registered_nav)
            else:
                selected = list(entities.values())
            for entry in sorted(selected, key=lambda item: item.get("updated_at", "")):
                if start and entry.get("last_date") and entry["last_date"] < start:
                    continue
                if end and entry.get("first_date") and entry["first_date"] > end:
                    continue
                records.extend(self._read_object(entry, symbol=symbol, start=start, end=end, registered_nav=registered_nav))
        if dataset == "fund_nav" and symbol:
            records = _resolve_nav_registration_reads(records)
        records = list({(row.get("source"), _row_key(row)): row for row in records}.values())
        if dataset == "fund_profiles":
            csrc: dict[str, dict] = {}
            other = []
            for row in records:
                if row["source"] != "csrc_eid":
                    other.append(row)
                    continue
                if row["date"] >= csrc.get(row["symbol"], {}).get("date", ""):
                    csrc[row["symbol"]] = row
            records = [*other, *csrc.values()]
        records.sort(key=lambda row: (row["date"], row["symbol"]))
        return records[-max(1, min(limit, 1000000)):]

    def fund_timeseries_sources(self, dataset: str, symbol: str) -> list[str]:
        """Find fund observations in security partitions and market-wide date batches."""
        providers = self.manifest()["datasets"].get(dataset, {})
        return [
            source for source, entries in providers.items()
            if symbol in entries or any(
                self._read_object(entry, symbol=symbol, tail=1, registered_nav=dataset == "fund_nav" and source == "csrc_eid")
                for entry in reversed(_symbol_entries(entries, symbol, registered_nav=dataset == "fund_nav" and source == "csrc_eid"))
            )
        ]

    def coverage(self) -> list[dict]:
        manifest = self.manifest()
        today = datetime.now(UTC).date().isoformat()
        cached = self._coverage_view
        if cached is not None and cached[0] is manifest and cached[1] == today:
            return copy.deepcopy(cached[2])
        # Statistics refresh is separate from the publication lock; concurrent
        # requests share one complete view and never see a partially built one.
        with self._coverage_lock:
            cached = self._coverage_view
            if cached is None or cached[0] is not manifest or cached[1] != today:
                self._coverage_view = (manifest, today, self._coverage_from_manifest(manifest))
            return copy.deepcopy(self._coverage_view[2])

    def _coverage_from_manifest(self, manifest: dict) -> list[dict]:
        output = []
        for dataset, sources in manifest["datasets"].items():
            for source, entities in sources.items():
                entries = list(entities.values())
                symbols = {key for key in entities if not key.startswith("__all__")}
                for key, entry in entities.items():
                    if not key.startswith("__all__"):
                        continue
                    relative = Path(entry["path"])
                    if relative.is_absolute() or ".." in relative.parts:
                        raise ValueError("发布索引包含无效路径")
                    cache_key = str(relative)
                    if cache_key not in self._bulk_symbol_cache:
                        if len(self._bulk_symbol_cache) >= 16:
                            self._bulk_symbol_cache.pop(next(iter(self._bulk_symbol_cache)))
                        self._bulk_symbol_cache[cache_key] = set(pl.scan_parquet(self.root / relative).select("symbol").unique().collect()["symbol"])
                    symbols.update(self._bulk_symbol_cache[cache_key])
                first = [row["first_date"] for row in entries if row.get("first_date")]
                last = [row.get("latest_observed_date", row.get("last_date")) for row in entries]
                today = datetime.now(UTC).date().isoformat()
                last = [day for day in last if day and day <= today]
                directory = is_directory_dataset(dataset)
                record_dates = [row["last_date"] for row in entries if row.get("last_date")]
                output.append({
                    "dataset": dataset, "source": source, "entities": len(entities),
                    "symbols": len(symbols),
                    "partition_symbol_instances": sum(row.get("symbols", 1) for row in entries),
                    "rows": sum(row["rows"] for row in entries),
                    "rows_count_basis": "当前发布分区累计记录，跨分区重叠未去重；单标的查询按记录身份去重",
                    "future_dated_rows": sum(row.get("future_dated_rows", 0) for row in entries),
                    "date_role": _COVERAGE_DATE_ROLES.get(dataset, "档案或目录日期" if directory else "来源观察日"),
                    "first_date": min(first) if first and not directory else None,
                    "last_date": max(last) if last and not directory else None,
                    "oldest_entity_date": min(last) if last and not directory else None,
                    **({"record_first_date": min(first, default=None),
                        "record_last_date": max(record_dates, default=None)} if directory else {}),
                    "updated_at": max(row["updated_at"] for row in entries),
                })
        return output
