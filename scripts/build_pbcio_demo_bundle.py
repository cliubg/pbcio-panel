"""Generate the deterministic PBCIO offline sample bundle."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import tempfile
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.data_providers.pbcio_demo.schema import (  # noqa: E402
    AS_OF,
    BUNDLE_ID,
    DATASET_SPECS,
    PROVIDER_API_VERSION,
    PROVIDER_ID,
    SCHEMA_VERSION,
    WINDOW_END,
    WINDOW_START,
    bundle_sha256,
    validate_sample_bundle,
)

GENERATOR_VERSION = "pbcio-demo-generator-v1"
GENERATED_AT = "2026-12-09T03:45:00Z"
SEED = "pbcio-demo-20261201-v1"


def _business_dates(start: str, end: str) -> list[str]:
    first = date.fromisoformat(start)
    last = date.fromisoformat(end)
    return [
        (first + timedelta(days=offset)).isoformat()
        for offset in range((last - first).days + 1)
        if (first + timedelta(days=offset)).weekday() < 5
    ]


DATES = _business_dates(WINDOW_START, WINDOW_END)
BOND_DATES = [item for item in DATES if item not in {"2026-11-11", "2026-11-26"}]
assert len(DATES) == 22
assert len(BOND_DATES) == 20


def _base(dataset: str, asset_type: str, symbol: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "snapshot_id": BUNDLE_ID,
        "data_mode": "sample",
        "data_origin": "synthetic",
        "provider_id": PROVIDER_ID,
        "source": PROVIDER_ID,
        "dataset": dataset,
        "asset_type": asset_type,
        "symbol": symbol,
    }


def _catalog() -> list[dict[str, Any]]:
    definitions = (
        ("stock", "600519.SH", "Synthetic stock sample", "CN", "CNY"),
        ("bond", "UST.US", "Synthetic US Treasury curve", "US", "USD"),
        ("index", "000300.SH", "Synthetic broad-market index", "CN", "CNY"),
        ("fund", "110022.OF", "Synthetic public fund", "CN", "CNY"),
        ("fx", "DEXCHUS", "Synthetic CNY per USD series", "US", "CNY"),
        ("commodity", "DCOILWTICO", "Synthetic WTI spot series", "US", "USD"),
    )
    rows = []
    for asset_type, symbol, name, market, currency in definitions:
        rows.append({
            **_base("catalog", asset_type, symbol),
            "name": name,
            "market": market,
            "currency": currency,
            "frequency": "daily",
            "record_id": f"catalog|{symbol}",
        })
    return rows


def _stock_daily() -> list[dict[str, Any]]:
    rows = []
    for index, day in enumerate(DATES):
        open_price = round(1480 + index * 2.4 + math.sin(index / 3) * 8, 2)
        close = round(open_price + math.sin(index / 2) * 5, 2)
        high = round(max(open_price, close) + 4 + index % 3, 2)
        low = round(min(open_price, close) - 4 - index % 2, 2)
        volume = 800_000 + index * 12_500
        rows.append({
            **_base("daily", "stock", "600519.SH"),
            "native_symbol": "600519",
            "date": day,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "amount": round(volume * close, 2),
            "market": "CN",
            "currency": "CNY",
            "price_basis": "synthetic",
            "frequency": "daily",
            "record_id": f"600519.SH|{day}",
        })
    return rows


def _company_profile() -> list[dict[str, Any]]:
    return [{
        **_base("company_profiles", "stock", "600519.SH"),
        "name": "Synthetic Stock Sample",
        "industry": "Synthetic Consumer",
        "market": "CN",
        "currency": "CNY",
        "profile_as_of": AS_OF,
        "website": None,
        "record_id": "600519.SH|profile|synthetic-v1",
    }]


def _financials() -> list[dict[str, Any]]:
    rows = []
    periods = ("2025-12-31", "2026-09-30")
    for period_index, period_end in enumerate(periods, 1):
        accession = f"DEMO-FIN-{period_index:04d}"
        common = {
            **_base("financials", "stock", "600519.SH"),
            "date": period_end,
            "period_end": period_end,
            "filing_date": "2026-11-20",
            "currency": "CNY",
            "accounting_standard": "synthetic",
            "accession": accession,
        }
        rows.extend([
            {
                **common,
                "table": "income",
                "revenue": 100_000 + period_index * 5_000,
                "operating_profit": 32_000 + period_index * 1_600,
                "net_profit": 24_000 + period_index * 1_200,
                "record_id": f"600519.SH|income|{period_end}|{accession}",
            },
            {
                **common,
                "table": "balance_sheet",
                "total_assets": 310_000 + period_index * 8_000,
                "total_liabilities": 92_000 + period_index * 2_000,
                "total_equity": 218_000 + period_index * 6_000,
                "record_id": f"600519.SH|balance_sheet|{period_end}|{accession}",
            },
            {
                **common,
                "table": "cash_flow",
                "net_operating_cash_flow": 28_000 + period_index * 900,
                "net_investing_cash_flow": -8_000 - period_index * 200,
                "net_financing_cash_flow": -10_000 - period_index * 100,
                "record_id": f"600519.SH|cash_flow|{period_end}|{accession}",
            },
        ])
    return rows


def _filings() -> list[dict[str, Any]]:
    return [{
        **_base("filings", "stock", "600519.SH"),
        "date": "2026-11-20",
        "announcement_date": "2026-11-20",
        "report_period": "2026-09-30",
        "form": "SYNTHETIC",
        "title": "Synthetic demonstration filing",
        "source_url": None,
        "record_id": "DEMO-FILING-0001",
        "synthetic": True,
    }]


def _yield_curve() -> list[dict[str, Any]]:
    rows = []
    levels = ((2, 0.038, 0.0008), (10, 0.042, 0.0010), (30, 0.047, 0.0006))
    for day_index, day in enumerate(BOND_DATES):
        for term_years, base_rate, slope in levels:
            value = round(base_rate + day_index * slope + math.sin(day_index / 4) * 0.0002, 6)
            rows.append({
                **_base("yield_curve", "bond", "UST.US"),
                "date": day,
                "term_years": term_years,
                "tenor": f"{term_years}Y",
                "value": value,
                "raw_value_percent": round(value * 100, 4),
                "unit": "ratio",
                "frequency": "daily",
                "currency": "USD",
                "market": "US",
                "yield_type": "synthetic",
                "curve_provider": "PBCIO synthetic",
                "record_id": f"UST.US|{day}|{term_years}",
            })
    rows.sort(key=lambda row: (row["date"], row["term_years"]))
    return rows


def _index_daily() -> list[dict[str, Any]]:
    rows = []
    for index, day in enumerate(DATES):
        close = round(3900 + index * 4 + math.sin(index / 3) * 12, 2)
        open_price = round(close - 5 + math.cos(index / 2) * 3, 2)
        high = round(max(open_price, close) + 8, 2)
        low = round(min(open_price, close) - 8, 2)
        rows.append({
            **_base("daily", "index", "000300.SH"),
            "native_symbol": "000300",
            "date": day,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": None,
            "amount": None,
            "market": "CN",
            "currency": "CNY",
            "price_basis": "synthetic",
            "frequency": "daily",
            "record_id": f"000300.SH|{day}",
        })
    return rows


def _index_valuation() -> list[dict[str, Any]]:
    return [{
        **_base("index_valuation", "index", "000300.SH"),
        "date": day,
        "pe": round(12.5 + index * 0.02, 4),
        "unit": "ratio",
        "frequency": "daily",
        "valuation_field": "synthetic.pe",
        "record_id": f"000300.SH|valuation|{day}",
    } for index, day in enumerate(DATES)]


def _index_constituents() -> list[dict[str, Any]]:
    return [{
        **_base("index_constituents", "index", "000300.SH"),
        "date": AS_OF,
        "snapshot_date": AS_OF,
        "constituent_symbol": f"DEMO{index:04d}.SH",
        "constituent_name": f"Synthetic Constituent {index:03d}",
        "constituent_exchange": "SH",
        "weight": round(1 / 300, 8),
        "effective_date": None,
        "record_id": f"000300.SH|{AS_OF}|DEMO{index:04d}.SH",
    } for index in range(1, 301)]


def _fund_classification() -> list[dict[str, Any]]:
    return [{
        **_base("fund_classifications", "fund", "110022.OF"),
        "fund_code": "110022",
        "name": "Synthetic Public Fund",
        "category": "演示基金分类",
        "classification_basis": "synthetic",
        "market": "CN",
        "currency": "CNY",
        "record_id": "110022.OF|classification|synthetic-v1",
    }]


def _fund_profile() -> list[dict[str, Any]]:
    return [{
        **_base("fund_profiles", "fund", "110022.OF"),
        "native_symbol": "110022",
        "name": "Synthetic Public Fund",
        "share_class": "A",
        "market": "CN",
        "currency": "CNY",
        "profile_as_of": AS_OF,
        "record_id": "110022.OF|profile|synthetic-v1",
    }]


def _fund_managers() -> list[dict[str, Any]]:
    return [
        {
            **_base("fund_managers", "fund", "110022.OF"),
            "person_id": "DEMO-MANAGER-001",
            "name": "Synthetic Manager One",
            "start_date": "2023-01-01",
            "end_date": "2025-05-31",
            "announcement_date": "2025-06-01",
            "record_id": "110022.OF|DEMO-MANAGER-001|2023-01-01",
        },
        {
            **_base("fund_managers", "fund", "110022.OF"),
            "person_id": "DEMO-MANAGER-002",
            "name": "Synthetic Manager Two",
            "start_date": "2025-06-01",
            "end_date": None,
            "announcement_date": "2025-06-01",
            "record_id": "110022.OF|DEMO-MANAGER-002|2025-06-01",
        },
    ]


def _fund_nav() -> list[dict[str, Any]]:
    rows = []
    for index, day in enumerate(DATES):
        nav = round(2.2 + index * 0.003 + math.sin(index / 3) * 0.01, 4)
        rows.append({
            **_base("fund_nav", "fund", "110022.OF"),
            "date": day,
            "date_role": "fund_nav_date",
            "unit_nav": nav,
            "accum_nav": nav,
            "currency": "CNY",
            "unit": "CNY/share",
            "record_id": f"110022.OF|{day}|fund_nav_date",
        })
    return rows


def _fund_holdings() -> list[dict[str, Any]]:
    return [{
        **_base("fund_holdings", "fund", "110022.OF"),
        "date": AS_OF,
        "period_end": AS_OF,
        "security": f"DEMO HOLDING {index:02d}",
        "weight_nav_ratio": round(0.08 - index * 0.003, 6),
        "holding_scope": "synthetic_top_ten",
        "record_id": f"110022.OF|{AS_OF}|DEMO-HOLDING-{index:02d}",
    } for index in range(1, 11)]


def _fund_assets() -> list[dict[str, Any]]:
    return [{
        **_base("fund_assets", "fund", "110022.OF"),
        "date": AS_OF,
        "period_end": AS_OF,
        "value": 12_500_000_000,
        "net_asset": 12_500_000_000,
        "asset_data_kind": "net_asset_value",
        "unit": "CNY",
        "currency": "CNY",
        "record_id": f"110022.OF|{AS_OF}|net_asset",
    }]


def _fx() -> list[dict[str, Any]]:
    return [{
        **_base("series", "fx", "DEXCHUS"),
        "date": day,
        "value": round(7.1 - index * 0.002 + math.sin(index / 4) * 0.01, 4),
        "unit": "CNY/USD",
        "frequency": "daily",
        "currency": "CNY",
        "quote_direction": "CNY per USD",
        "source_release_date": AS_OF,
        "record_id": f"DEXCHUS|{day}",
    } for index, day in enumerate(DATES)]


def _commodity() -> list[dict[str, Any]]:
    return [{
        **_base("series", "commodity", "DCOILWTICO"),
        "date": day,
        "value": round(75 + index * 0.4 + math.sin(index / 3) * 1.2, 2),
        "unit": "USD/barrel",
        "frequency": "daily",
        "currency": "USD",
        "quote_direction": "USD per barrel",
        "source_release_date": AS_OF,
        "record_id": f"DCOILWTICO|{day}",
    } for index, day in enumerate(DATES)]


def _assistant_contexts() -> list[dict[str, Any]]:
    definitions = (
        ("stock", "asset.stock.detail", "/research/stocks", "600519.SH", ["daily", "financials"], "这只示例股票的走势和财务依据是什么"),
        ("bond", "asset.bond.detail", "/research/bonds", "UST.US", ["yield_curve"], "示例国债曲线如何变化"),
        ("index", "asset.index.detail", "/research/indices", "000300.SH", ["daily", "index_valuation", "index_constituents"], "示例指数的收益、估值和成分如何"),
        ("fund", "asset.fund.detail", "/research/funds", "110022.OF", ["fund_nav", "fund_profiles", "fund_holdings"], "示例基金的净值和持仓披露是什么"),
        ("fx_commodity", "asset.series.detail", "/research/fx", "DEXCHUS", ["series"], "示例汇率和商品序列的方向与单位是什么"),
        ("ai", "assistant.research", "/research/stocks", "600519.SH", ["daily", "assistant_context"], "当前页面可以基于哪些样本数据回答"),
    )
    rows = []
    for task_id, page_id, route, object_id, datasets, first_question in definitions:
        refs = [{
            "dataset": dataset,
            "source": PROVIDER_ID,
            "as_of": AS_OF,
            "data_mode": "sample",
            "provider_id": PROVIDER_ID,
            "snapshot_id": BUNDLE_ID,
            "status": "ready",
        } for dataset in datasets]
        rows.append({
            **_base("assistant_context", "assistant", object_id),
            "date": AS_OF,
            "page_id": page_id,
            "route": route,
            "task_id": task_id,
            "object_id": object_id,
            "filters": {"start_date": WINDOW_START, "end_date": WINDOW_END, "data_mode": "sample"},
            "data_refs": refs,
            "suggests": [
                first_question,
                "当前样本的来源、固定日期和限制是什么",
                "哪些数据属于合成演示数据",
            ],
            "model_absent": {"preview_available": True, "copy_available": True},
            "record_id": f"assistant|{page_id}|{object_id}",
        })
    return rows


GENERATORS = {
    "catalog": _catalog,
    "daily:stock:600519.SH": _stock_daily,
    "company_profiles:stock:600519.SH": _company_profile,
    "financials:stock:600519.SH": _financials,
    "filings:stock:600519.SH": _filings,
    "yield_curve:bond:UST.US": _yield_curve,
    "daily:index:000300.SH": _index_daily,
    "index_valuation:index:000300.SH": _index_valuation,
    "index_constituents:index:000300.SH": _index_constituents,
    "fund_classifications:fund:110022.OF": _fund_classification,
    "fund_profiles:fund:110022.OF": _fund_profile,
    "fund_managers:fund:110022.OF": _fund_managers,
    "fund_nav:fund:110022.OF": _fund_nav,
    "fund_holdings:fund:110022.OF": _fund_holdings,
    "fund_assets:fund:110022.OF": _fund_assets,
    "series:fx:DEXCHUS": _fx,
    "series:commodity:DCOILWTICO": _commodity,
    "assistant_context": _assistant_contexts,
}

TASKS = [
    {"task_id": "stock", "label": "股票研究", "object": {"kind": "stock", "id": "600519.SH"}, "datasets": ["catalog", "daily", "company_profiles", "financials", "filings"]},
    {"task_id": "bond", "label": "债券研究", "object": {"kind": "bond", "id": "UST.US"}, "datasets": ["catalog", "yield_curve"]},
    {"task_id": "index", "label": "指数研究", "object": {"kind": "index", "id": "000300.SH"}, "datasets": ["catalog", "daily", "index_valuation", "index_constituents"]},
    {"task_id": "fund", "label": "公募基金研究", "object": {"kind": "fund", "id": "110022.OF"}, "datasets": ["catalog", "fund_classifications", "fund_profiles", "fund_managers", "fund_nav", "fund_holdings", "fund_assets"]},
    {"task_id": "fx_commodity", "label": "外汇与商品研究", "object": {"kind": "series", "id": "DEXCHUS+DCOILWTICO"}, "datasets": ["catalog", "series"]},
    {"task_id": "ai", "label": "AI 研究", "object": {"kind": "assistant_context", "id": "current-page"}, "datasets": ["assistant_context"]},
]


def _json_bytes(value: Any, *, pretty: bool) -> bytes:
    if pretty:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    else:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    return text.encode("utf-8")


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _schema_document() -> dict[str, Any]:
    common_required = [
        "schema_version", "snapshot_id", "data_mode", "data_origin", "provider_id",
        "source", "dataset", "asset_type", "symbol",
    ]
    defs: dict[str, Any] = {
        "common": {
            "type": "object",
            "required": common_required,
            "properties": {
                "schema_version": {"const": SCHEMA_VERSION},
                "snapshot_id": {"const": BUNDLE_ID},
                "data_mode": {"const": "sample"},
                "data_origin": {"const": "synthetic"},
                "provider_id": {"const": PROVIDER_ID},
                "source": {"const": PROVIDER_ID},
                "dataset": {"type": "string"},
                "asset_type": {"type": "string"},
                "symbol": {"type": "string"},
            },
        },
    }
    for spec in DATASET_SPECS:
        defs[spec.dataset if spec.dataset not in {"daily", "series"} else f"{spec.dataset}_{spec.asset_type}"] = {
            "allOf": [
                {"$ref": "#/$defs/common"},
                {"type": "object", "required": list(spec.primary_key)},
            ],
        }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://pbcio.local/schemas/{BUNDLE_ID}/datasets.schema.json",
        "title": "PBCIO synthetic demonstration datasets",
        "$defs": defs,
    }


def _license_text() -> str:
    return (
        "# PBCIO synthetic demonstration data\n\n"
        "All numeric rows in this bundle are deterministic synthetic fixtures generated by PBCIO.\n"
        "They are not external market observations and must never be represented as sourced market data.\n"
        f"Bundle: {BUNDLE_ID}\n"
        f"Generator: {GENERATOR_VERSION}\n"
        f"Seed: {SEED}\n"
    )


def build_bundle_tree(output: Path) -> dict[str, Any]:
    output.mkdir(parents=True)
    payload_entries = []
    for spec in DATASET_SPECS:
        rows = GENERATORS[spec.key]()
        if len(rows) != spec.row_count:
            raise RuntimeError(f"{spec.key} row count drifted")
        data = b"".join(_json_bytes(row, pretty=False) for row in rows)
        path = output / spec.path
        _write(path, data)
        payload_entries.append({
            "key": spec.key,
            "dataset": spec.dataset,
            "asset_type": spec.asset_type,
            "symbols": list(spec.symbols),
            "path": spec.path,
            "schema_ref": f"#/$defs/{spec.dataset if spec.dataset not in {'daily', 'series'} else f'{spec.dataset}_{spec.asset_type}'}",
            "primary_key": list(spec.primary_key),
            "row_count": spec.row_count,
            "first_date": spec.first_date,
            "last_date": spec.last_date,
            "sha256": sha256(data).hexdigest(),
        })

    assets = [
        ("schemas/datasets.schema.json", _json_bytes(_schema_document(), pretty=True)),
        ("licenses/PBCIO-SYNTHETIC.md", _license_text().encode("utf-8")),
    ]
    asset_entries = []
    for relative, data in assets:
        _write(output / relative, data)
        asset_entries.append({"path": relative, "sha256": sha256(data).hexdigest(), "size": len(data)})

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "bundle_id": BUNDLE_ID,
        "provider_id": PROVIDER_ID,
        "provider_api_version": PROVIDER_API_VERSION,
        "generator_version": GENERATOR_VERSION,
        "generated_at": GENERATED_AT,
        "as_of": AS_OF,
        "requested_window": {"start": WINDOW_START, "end": WINDOW_END},
        "data_origin": "synthetic",
        "read_only": True,
        "network_required": False,
        "credential_required": False,
        "license": "licenses/PBCIO-SYNTHETIC.md",
        "dataset_schema": "schemas/datasets.schema.json",
        "tasks": TASKS,
        "datasets": payload_entries,
        "assets": asset_entries,
    }
    manifest_data = _json_bytes(manifest, pretty=True)
    _write(output / "manifest.json", manifest_data)
    manifest_sha = sha256(manifest_data).hexdigest()
    _write(output / "manifest.sha256", f"{manifest_sha}\n".encode("ascii"))
    bundle_hash = bundle_sha256(output)
    index = {
        "schema_version": SCHEMA_VERSION,
        "active_bundle_id": BUNDLE_ID,
        "bundles": [{
            "bundle_id": BUNDLE_ID,
            "path": output.name,
            "manifest_sha256": manifest_sha,
            "bundle_sha256": bundle_hash,
        }],
    }
    _write(output.parent / "index.json", _json_bytes(index, pretty=True))
    return {"bundle_id": BUNDLE_ID, "manifest_sha256": manifest_sha, "bundle_sha256": bundle_hash}


def _tree_bytes(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def check_bundle(output: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="pbcio-demo-check-") as temporary:
        expected_root = Path(temporary) / output.name
        build_bundle_tree(expected_root)
        expected = _tree_bytes(expected_root)
        actual = _tree_bytes(output)
        if expected != actual:
            differing = sorted(key for key in expected.keys() | actual.keys() if expected.get(key) != actual.get(key))
            raise RuntimeError("样本 bundle 与确定性生成结果不一致：" + "、".join(differing[:12]))
        expected_index = (expected_root.parent / "index.json").read_bytes()
        actual_index = (output.parent / "index.json").read_bytes()
        if expected_index != actual_index:
            raise RuntimeError("样本 index.json 与确定性生成结果不一致")


def install_bundle(output: Path) -> dict[str, Any]:
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".pbcio-demo-build-", dir=output.parent) as temporary:
        temp_root = Path(temporary)
        temp_bundle = temp_root / output.name
        summary = build_bundle_tree(temp_bundle)
        validate_sample_bundle(temp_bundle, index_root=temp_root)
        backup = output.parent / f".{output.name}.backup"
        if backup.exists():
            shutil.rmtree(backup)
        if output.exists():
            os.replace(output, backup)
        try:
            os.replace(temp_bundle, output)
            os.replace(temp_root / "index.json", output.parent / "index.json")
        except Exception:
            if backup.exists() and not output.exists():
                os.replace(backup, output)
            raise
        if backup.exists():
            shutil.rmtree(backup)
        return validate_sample_bundle(output).health() | {
            "manifest_sha256": summary["manifest_sha256"],
            "bundle_sha256": summary["bundle_sha256"],
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = args.output.expanduser().resolve()
    try:
        if args.check:
            check_bundle(output)
            summary = validate_sample_bundle(output).health()
            summary["check"] = "passed"
        else:
            summary = install_bundle(output)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"样本 bundle 生成未完成：{exc}\n")
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
