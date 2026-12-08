"""Read disclosed fund classifications and manager appointments from published records."""

from datetime import date
from functools import lru_cache

_PROFILE_SOURCES = {"csrc_eid", "fuyao", "wind"}
WIND_SECONDARY_CLASSIFICATION = "wind_investment_type_secondary"
CSRC_DISCLOSED_CLASSIFICATION = "csrc_product_summary_subtype"


@lru_cache(maxsize=8192)
def _day(value: str) -> str:
    if len(value) == 8 and value.isdigit():
        value = f"{value[:4]}-{value[4:6]}-{value[6:]}"
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return ""


def _observed(row: dict) -> str:
    return _day(str(row.get("manager_snapshot_date") or row.get("announcement_date") or row.get("ann_date")
                    or row.get("profile_as_of") or row.get("date") or ""))


def _name(row: dict) -> str:
    return str(row.get("manager_name") or row.get("name") or "").strip()


def manager_appointments(rows: list[dict], as_of: str) -> list[dict]:
    """Choose the most recent admissible version of each disclosed appointment."""
    appointments: dict[tuple, tuple[str, dict]] = {}
    latest_profile: dict[tuple, str] = {}
    for row in rows:
        observed = _observed(row)
        if observed > as_of or not _name(row):
            continue
        provider = (row.get("symbol"), row.get("source"))
        if provider[1] in _PROFILE_SOURCES:
            latest_profile[provider] = max(latest_profile.get(provider, ""), observed)
        key = (*provider, _name(row), _day(str(row.get("begin_date") or "")))
        previous = appointments.get(key)
        ended = bool(_day(str(row.get("end_date") or "")))
        if previous is None or (observed, ended) >= (previous[0], bool(_day(str(previous[1].get("end_date") or "")))):
            appointments[key] = (observed, row)

    effective = []
    for key, (observed, row) in appointments.items():
        begin = key[3]
        end = _day(str(row.get("end_date") or ""))
        status = row.get("temporal_status")
        pending = _day(str(row.get("verification_pending_date") or ""))
        needs_recheck = bool(pending and pending <= as_of)
        from_profile = key[1] in _PROFILE_SOURCES
        current_profile = from_profile and status == "current" and observed and observed == latest_profile[key[:2]]
        current_identity = key[1] == "wind" and current_profile
        if end and begin and end < begin:
            state = "unverified"
        elif begin and begin > as_of:
            state = "upcoming"
        elif end and end < as_of:
            state = "historical"
        elif needs_recheck or (not begin and not current_identity) or status in {"unverified", "ended"} or (from_profile and not current_profile):
            state = "unverified"
        else:
            state = "current"
        effective.append({**row, "name": _name(row), "appointment_state": state, "appointment_as_of": as_of,
                          "appointment_start_status": "reported" if begin else "unverified"})
    return effective


def manager_source(rows_by_source: dict[str, list[dict]], explicit: str, catalogue_source: str = "") -> tuple[str, list[str]]:
    if explicit:
        return explicit, []
    if len(rows_by_source) <= 1:
        return next(iter(rows_by_source), ""), []
    if catalogue_source in rows_by_source:
        return catalogue_source, []
    return "", list(rows_by_source)


def profile_classification(row: dict) -> dict | None:
    if row.get("source") == "wind" and row.get("classification_basis") == WIND_SECONDARY_CLASSIFICATION:
        category, provider, basis = row.get("category"), "万得投资类型二级", WIND_SECONDARY_CLASSIFICATION
    elif row.get("source") == "csrc_eid":
        category, provider, basis = row.get("source_fund_subtype"), "基金产品资料概要", CSRC_DISCLOSED_CLASSIFICATION
    else:
        return None
    if not isinstance(category, str) or not category.strip():
        return None
    return {
        **{key: row.get(key) for key in ("symbol", "date", "name", "source", "source_url")},
        "market": "CN", "asset_type": "fund", "category": category.strip(),
        "category_original": category, "classification_provider": provider,
        "classification_basis": basis, "published_dataset": "fund_profiles",
    }


def select_classification(published: dict | None, profile: dict | None, explicit: str = "") -> dict:
    # Preserve a published directory classification unless a source is selected.
    return next((row for row in (published, profile)
                 if row and (row.get("category") or row.get("fund_type"))
                 and (not explicit or row["source"] == explicit)), {})
