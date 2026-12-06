"""Compose independent catalog dimensions with their published provenance."""
from __future__ import annotations

from collections import defaultdict

from app.data_providers.pbcio.base import fund_operation_type


def fund_operations(rows: list[tuple[dict, str]]) -> dict[str, dict]:
    candidates = defaultdict(list)
    for row, dataset in rows:
        value = fund_operation_type(row.get("operation_type"))
        if row.get("asset_type") == "fund" and value:
            candidates[row["symbol"]].append((value, {"source": row.get("source"), "dataset": dataset, "field": "operation_type", "basis": row.get("operation_type_basis")}))
    output = {}
    for symbol, options in candidates.items():
        preferred = [item for item in options if item[0] in {"ETF", "LOF"}] or options
        values = {item[0] for item in preferred}
        output[symbol] = {"operation_type": preferred[-1][0] if len(values) == 1 else None,
                          "operation_type_basis": preferred[-1][1].get("basis") if len(values) == 1 else None,
                          "operation_type_status": "reported" if len(values) == 1 else "conflicting_sources",
                          "operation_type_provenance": preferred[-1][1] if len(values) == 1 else None,
                          "operation_type_candidates": [{"value": value, **provenance} for value, provenance in preferred]}
    return output


def issuer_attributes(symbol: str, profile: dict) -> dict:
    ticker = symbol.removesuffix(".US").replace("-", ".").upper()
    current = {str(item).replace("-", ".").upper() for item in profile.get("tickers") or []}
    if profile.get("source") != "sec" or ticker not in current:
        return {}
    output = {"issuer_profile_verified": True, "issuer_industry": profile.get("industry"),
              "issuer_sic": profile.get("sic"), "issuer_profile_observed_at": profile.get("observed_at")}
    if str(profile.get("industry") or "").strip().casefold() == "real estate investment trusts":
        output.update(issuer_type="reit", issuer_type_provenance={"source": "sec", "dataset": "company_profiles", "field": "industry",
                      "sic": profile.get("sic"), "source_url": profile.get("source_url"), "observed_at": profile.get("observed_at")})
    return output
