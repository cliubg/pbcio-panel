"""Read-only Choice SDK bridge, isolated from the application process."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric, resolve_secret


def normalize_choice(
    payload: dict[str, Any], dataset: str, params: dict[str, Any], mapping: dict[str, str],
) -> list[dict[str, Any]]:
    rows = []
    dates = payload.get("Dates") or [params.get("date") or params.get("end_date")]
    fields = payload.get("Indicators") or []
    values_by_code = payload.get("Data") or {}
    if not isinstance(values_by_code, dict):
        raise SourceError("choice", "invalid_data", "Choice 返回格式未提供逐证券数据")
    names = {field.upper(): field for field in fields}
    requested = params.get("symbol") or ""
    for code, values in values_by_code.items():
        if not isinstance(values, list):
            continue
        series = values if values and isinstance(values[0], list) else [[value] for value in values]
        for index, observation_date in enumerate(dates):
            original = {
                field: series[field_index][index]
                for field_index, field in enumerate(fields)
                if field_index < len(series) and index < len(series[field_index])
            }
            row = {
                "symbol": requested if len(values_by_code) == 1 and requested else code,
                "native_symbol": code, "date": iso_date(observation_date),
                "market": params.get("market", "CN"),
                "currency": params.get("currency", "CNY"),
                "source": "choice", "original_fields": original,
            }
            for normalized, vendor in mapping.items():
                row[normalized] = original.get(names.get(vendor.upper(), vendor))
            if dataset == "daily":
                for field in ("open", "high", "low", "close", "volume", "amount"):
                    row[field] = numeric(row.get(field))
                row["price_basis"] = params.get("price_basis") or "raw"
            if dataset in ("series", "yield_curve"):
                row["value"] = numeric(row.get("value"))
                row["unit"] = params.get("unit", "value")
                row["frequency"] = params.get("frequency", "daily")
                if dataset == "yield_curve":
                    row["raw_value_percent"] = row["value"]
                    row["value"] = row["value"] / 100 if row["value"] is not None else None
                    row["unit"] = "ratio"
                    row["term_years"] = numeric(params.get("term_years"))
                    row["record_id"] = f"{row['symbol']}|{row['date']}|{row['term_years']}"
            rows.append(row)
    return rows


class ChoiceProvider(ResearchProvider):
    name = "choice"
    datasets = ("daily", "series", "yield_curve", "fund_profiles", "fund_managers", "bond_profiles")

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", "Choice 未声明该研究数据集")
        params = dict(params or {})
        sdk_path = str(self.config.get("sdk_path") or "")
        if not sdk_path or not (Path(sdk_path).expanduser() / "EmQuantAPI.py").is_file():
            raise SourceError(self.name, "configuration", "请在数据源中配置已安装的 Choice Python SDK 路径")
        definitions = self.config.get("dataset_mappings") or {}
        definition = definitions.get(dataset) or {}
        if dataset == "daily":
            definition = {
                "method": "csd",
                "fields": "OPEN,HIGH,LOW,CLOSE,VOLUME,AMOUNT",
                "mapping": {
                    "open": "OPEN", "high": "HIGH", "low": "LOW",
                    "close": "CLOSE", "volume": "VOLUME", "amount": "AMOUNT",
                },
                **definition,
            }
        if not definition.get("mapping"):
            raise SourceError(self.name, "configuration", "请先核实并保存该数据集的 Choice 指标映射")
        executable = str(self.config.get("python_executable") or sys.executable)
        if getattr(sys, "frozen", False) and not self.config.get("python_executable"):
            raise SourceError(self.name, "configuration", "桌面版的 Choice SDK 需配置独立 Python 运行环境")
        worker = (
            Path(sys._MEIPASS) / "pbcio-workers" / "choice_worker.py"
            if getattr(sys, "frozen", False) else Path(__file__).with_name("choice_worker.py")
        )
        if not worker.is_file():
            raise SourceError(self.name, "configuration", "找不到 Choice 接口执行组件，请核对安装包")
        payload = {
            "sdk_path": str(Path(sdk_path).expanduser().resolve()),
            "credentials": {name: resolve_secret(self.config, name) for name in ("api_key", "username", "password")},
            "params": params,
            "definition": definition,
        }
        try:
            result = subprocess.run(
                [str(Path(executable).expanduser()), str(worker)],
                input=json.dumps(payload), capture_output=True, text=True,
                timeout=min(60.0, max(5.0, float(self.config.get("sdk_timeout", 35)))),
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SourceError(self.name, "sdk", "Choice SDK 查询失败或超时") from exc
        receipt = next((
            line.removeprefix("PBCIO_RESULT=")
            for line in reversed(result.stdout.splitlines()) if line.startswith("PBCIO_RESULT=")
        ), None)
        if receipt is None:
            raise SourceError(self.name, "sdk", "Choice SDK 未返回有效查询回执")
        try:
            data = json.loads(receipt)
        except ValueError as exc:
            raise SourceError(self.name, "invalid_data", "Choice SDK 返回格式无效") from exc
        if data.get("error_code") == "invalid_credential_format":
            raise SourceError(self.name, "configuration", "Choice 登录信息不能包含逗号或换行")
        if data.get("error_code"):
            raise SourceError(self.name, "permission", f"Choice SDK 查询未通过（代码 {data['error_code']}）")
        if not data.get("ok"):
            raise SourceError(self.name, "sdk", "Choice SDK 查询未完成，请核对本机激活与运行环境")
        rows = normalize_choice(data["payload"], dataset, params, definition["mapping"])
        return self.result(rows, method=definition.get("method"), attribution="Choice EMQuantAPI")
