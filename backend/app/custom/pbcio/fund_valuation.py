"""Calendar-day planning from completed CSRC valuation partitions and receipts."""

from datetime import date, timedelta
from pathlib import Path

MAX_FUND_VALUATION_DAYS = 366
VALUATION_DATASETS = {"fund_nav", "fund_money_yield"}
_ROLES = {"fund_nav": "fund_nav_date", "fund_money_yield": "fund_yield_date"}


def _verified_partition(store, entry: dict, day: str, role: str) -> bool:
    metadata = entry.get("metadata") or {}
    if role == _ROLES["fund_nav"] and metadata.get("missing_unit_nav_rows") and (
            metadata.get("unresolved_unit_nav_rows") != 0):
        # Previously a batch could succeed without reconciling its blank disclosures.
        return False
    path = Path(entry.get("path") or "")
    return bool(
        path.parts and path.parts[0] == "objects" and ".." not in path.parts
        and (store.root / path).is_file()
        and entry.get("rows", 0) > 0 and entry.get("first_date") == entry.get("last_date") == day
        and metadata.get("observation_kind") == role and not metadata.get("partial")
        and metadata.get("valuation_start") == metadata.get("valuation_end") == day
        and type(metadata.get("raw_record_count")) is int and metadata["raw_record_count"] > 0
    )


def valuation_dates_to_check(store, jobs, dataset: str, first: date, last: date, *, pending_only: bool) -> dict:
    count = (last - first).days + 1
    if not 1 <= count <= MAX_FUND_VALUATION_DAYS:
        raise ValueError(f"全市场基金估值日每批最多选择 {MAX_FUND_VALUATION_DAYS} 个自然日")
    dates = [(first + timedelta(days=i)).isoformat() for i in range(count)]
    published, no_disclosures, queued = [], [], []
    checks = jobs.latest_market_date_checks("csrc_eid", dataset, set(dates)) if pending_only else {}
    partitions = store.manifest()["datasets"].get(dataset, {}).get("csrc_eid", {}) if pending_only else {}
    individual_ranges = [(entry["first_date"], entry["last_date"]) for key, entry in partitions.items()
                         if not key.startswith("__all__") and entry.get("first_date") and entry.get("last_date")]
    for day in dates:
        status, receipt = checks.get(day, ("", {}))
        # A more recent failed, partial or in-flight check takes precedence
        # over old data. An unexpected empty response cannot erase publication.
        if pending_only and status in {"", "succeeded"} and _verified_partition(
                store, partitions.get("__all__" + day, {}), day, _ROLES[dataset]):
            published.append(day)
        elif pending_only and status == "skipped" and not partitions.get("__all__" + day) and (
                type(receipt.get("raw_record_count")) is int and receipt["raw_record_count"] == 0
                and receipt.get("observation_kind") == _ROLES[dataset]
                and receipt.get("valuation_start") == receipt.get("valuation_end") == day
                and not any(start <= day <= end for start, end in individual_ranges)):
            no_disclosures.append(day)
        else:
            queued.append(day)
    return {"valuation_plan_start": first.isoformat(), "valuation_plan_end": last.isoformat(),
            "valuation_dates_published": published, "valuation_dates_no_disclosures": no_disclosures,
            "valuation_dates_queued": queued, "pending_dates_only": pending_only}
