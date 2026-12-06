"""CFETS public closing curves, RMB basket indices and USD/CNY central parity.

These are independently identified CFETS series. They are never merged with
ChinaBond curves of a similarly named credit class.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric

CORE_CURVES = {
    "CYCC000": "CFETS_CGB.CN",
    "CYCC021": "CFETS_CDB.CN",
    "CYCC82B": "CFETS_MTN_AAA.CN",
    "CYCC82D": "CFETS_MTN_AA_PLUS.CN",
    "CYCC82E": "CFETS_MTN_AA.CN",
    "CYCC85A": "CFETS_BANK_AAA.CN",
    "CYCC85B": "CFETS_BANK_AA_PLUS.CN",
    "CYCC85D": "CFETS_BANK_AA.CN",
    "CYCC80B": "CFETS_ENTERPRISE_AAA.CN",
    "CYCC80D": "CFETS_ENTERPRISE_AA_PLUS.CN",
    "CYCC80E": "CFETS_ENTERPRISE_AA.CN",
}
FX_SERIES = {
    "CFETS_RMB.CN": ("CFETS人民币汇率指数", "cfetsIndexRate", "weekly", "index_points"),
    "CFETS_BIS_RMB.CN": ("参考BIS篮子人民币汇率指数", "bisIndexRate", "weekly", "index_points"),
    "CFETS_SDR_RMB.CN": ("参考SDR篮子人民币汇率指数", "sdrIndexRate", "weekly", "index_points"),
    "CFETS_USDCNY.CN": ("美元兑人民币中间价", "USD/CNY", "daily", "CNY/USD"),
}


def curve_catalog(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output = []
    for raw in records:
        code = str(raw.get("value") or "")
        label = str(raw.get("cnLabel") or "")
        if not code or not label:
            continue
        match = re.search(r"\((AAA[+-]?|AA[+-]?|A[+-]?|BBB[+-]?|BB|B)(?:\(2\))?\)", label)
        rating = match.group(1) if match else None
        output.append({
            "symbol": CORE_CURVES.get(code, f"CFETS_{code}.CN"),
            "native_symbol": code, "name": f"CFETS {label}收盘到期收益率",
            "asset_type": "series", "type": "yield", "market": "CN",
            "category": label.split("(")[0], "rating": rating,
            "currency": "CNY", "unit": "ratio", "frequency": "daily",
            "curve_provider": "CFETS", "yield_type": "ytm", "source": "chinamoney",
        })
    return output


def normalize_curve_history(
    records: list[dict[str, Any]], definition: dict[str, Any], start: str, end: str,
) -> list[dict[str, Any]]:
    output = []
    for item in records:
        stamp = iso_date(item.get("newDateValueCN"))
        if not stamp or not start <= stamp <= end:
            raise SourceError("chinamoney", "date_mismatch", "CFETS 返回曲线日期超出请求范围")
        years = numeric(item.get("yearTermStr"))
        value = numeric(item.get("maturityYieldStr"))
        if years is None or value is None:
            continue
        output.append({
            **definition, "date": stamp, "term_years": years,
            "tenor": f"{years:g}Y", "value": value / 100,
            "raw_value_percent": value,
            "record_id": f"{definition['symbol']}|{stamp}|{years:g}",
        })
    return output


class ChinamoneyProvider(ResearchProvider):
    name = "chinamoney"
    datasets = ("catalog", "yield_curve", "series")
    minimum_interval = 0.35
    http_backend = "urllib"
    base_url = "https://www.chinamoney.com.cn/ags/ms/"

    def __init__(self, config: dict[str, Any] | None = None, **kwargs: Any) -> None:
        super().__init__(config, **kwargs)
        self._curves: list[dict[str, Any]] | None = None

    def call(self, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self.request("POST", self.base_url + endpoint, params=params or {})
        try:
            data = response.json()
        except ValueError as exc:
            raise SourceError(self.name, "invalid_data", "中国货币网返回格式无效") from exc
        if str(data.get("head", {}).get("rep_code")) != "200":
            raise SourceError(self.name, "permission", "中国货币网未提供可用数据")
        message = (data.get("data") or {}).get("message")
        if message:
            raise SourceError(self.name, "date_range", "中国货币网要求调整所选历史区间")
        return data

    def _catalog(self) -> list[dict[str, Any]]:
        if self._curves is None:
            data = self.call("cm-u-bk-currency/ClsYldCurvCurvGO")
            self._curves = curve_catalog(data.get("records") or [])
        return self._curves

    def _curve_history(
        self, definition: dict[str, Any], start: str, end: str,
    ) -> list[dict[str, Any]]:
        output = []
        max_pages = min(300, max(1, int(self.config.get("max_pages", 100))))
        expected_total = None
        raw_count = 0
        seen = set()
        for page in range(1, max_pages + 1):
            data = self.call("cm-u-bk-currency/ClsYldCurvHis", {
                "lang": "CN", "reference": "1", "bondType": definition["native_symbol"],
                "startDate": start, "endDate": end, "termId": "0.5",
                "pageNum": page,
                "pageSize": min(50, max(10, int(self.config.get("page_size", 50)))),
            })
            details = data.get("data") or {}
            if details.get("firstBondType") not in (None, definition["native_symbol"]):
                raise SourceError(self.name, "identity", "CFETS 返回曲线代码与请求不同")
            raw = data.get("records") or []
            raw_count += len(raw)
            part = normalize_curve_history(raw, definition, start, end)
            keys = tuple(row["record_id"] for row in part)
            if keys and keys in seen:
                raise SourceError(self.name, "pagination", "CFETS 返回重复历史分页")
            seen.add(keys)
            output.extend(part)
            page_total = int(details.get("pageTotal") or 1)
            total = int(details.get("total") or len(raw))
            if expected_total is not None and total != expected_total:
                raise SourceError(self.name, "pagination", "CFETS 分页期间记录总数发生变化")
            expected_total = total
            if page >= page_total:
                if raw_count != total:
                    raise SourceError(self.name, "pagination", "CFETS 历史记录不完整")
                return output
        raise SourceError(self.name, "pagination", "CFETS 达到有界分页限制，请缩小区间")

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = dict(params or {})
        if dataset == "catalog":
            fx = [{
                "symbol": code, "name": values[0], "asset_type": "series",
                "type": "currency_index" if "RMB" in code else "fx",
                "market": "CN", "currency": "CNY", "frequency": values[2], "unit": values[3],
            } for code, values in FX_SERIES.items()]
            return self.result([*self._catalog(), *fx], source_url="https://www.chinamoney.com.cn")
        if dataset == "series":
            return self._fx(params)
        if dataset != "yield_curve":
            raise SourceError(self.name, "unsupported", "中国货币网未声明该数据集")
        end = str(params.get("end_date") or params.get("date") or "")
        if not end:
            data = self.call("cm-u-bk-currency/ClsYldCurvCurvData")
            end = data.get("data", {}).get("interestRateDateCN", "")
        start = str(params.get("start_date") or params.get("date") or end)
        if not end or date.fromisoformat(end) < date.fromisoformat(start):
            raise SourceError(self.name, "input", "请选择有效的收益率日期区间")
        requested = set(params.get("symbols") or ([params["symbol"]] if params.get("symbol") else []))
        definitions = [
            item for item in self._catalog()
            if (item["symbol"] in requested or item["native_symbol"] in requested)
            or (not requested and item["native_symbol"] in CORE_CURVES)
        ]
        if not definitions:
            raise SourceError(self.name, "not_found", "未找到所选 CFETS 曲线")
        rows = []
        segment_start = date.fromisoformat(start)
        last = date.fromisoformat(end)
        while segment_start <= last:
            # Public closing-curve history accepts at most one month per query.
            # A 28-day inclusive segment also stays valid across February.
            segment_end = min(last, segment_start + timedelta(days=27))
            for definition in definitions:
                rows.extend(self._curve_history(
                    definition, segment_start.isoformat(), segment_end.isoformat(),
                ))
            segment_start = segment_end + timedelta(days=1)
        return self.result(rows, curve_provider="CFETS", yield_type="ytm")

    def _fx(self, params: dict[str, Any]) -> FetchResult:
        symbol = str(params.get("symbol") or "CFETS_RMB.CN")
        if symbol not in FX_SERIES:
            raise SourceError(self.name, "unsupported", "请选择已登记的人民币指数或中间价")
        end = str(params.get("end_date") or params.get("date") or date.today().isoformat())
        start = str(params.get("start_date") or params.get("date") or (
            date.fromisoformat(end) - timedelta(days=366)
        ).isoformat())
        name, value_key, frequency, unit = FX_SERIES[symbol]
        rows = []
        if (date.fromisoformat(end) - date.fromisoformat(start)).days > 180:
            collected = []
            segment_start = date.fromisoformat(start)
            last = date.fromisoformat(end)
            while segment_start <= last:
                segment_end = min(last, segment_start + timedelta(days=179))
                part = self._fx({
                    **params, "start_date": segment_start.isoformat(),
                    "end_date": segment_end.isoformat(),
                })
                collected.extend(part.rows)
                segment_start = segment_end + timedelta(days=1)
            return self.result(
                collected, historical_mode="bounded_window_segments",
                requested_start=start, requested_end=end,
            )
        if symbol == "CFETS_USDCNY.CN":
            page, page_total = 1, 1
            while page <= page_total:
                if page > 100:
                    raise SourceError(self.name, "pagination", "中间价历史达到有界分页限制")
                data = self.call("cm-u-bk-ccpr/CcprHisNew", {
                    "startDate": start, "endDate": end, "currency": "USD/CNY",
                    "pageNum": page, "pageSize": 10,
                })
                page_total = int(data.get("data", {}).get("pageTotal") or 1)
                for item in data.get("records") or []:
                    values = item.get("values") or []
                    value = numeric(values[0]) if values else None
                    if value is not None:
                        rows.append({"date": iso_date(item.get("date")), "value": value})
                page += 1
        else:
            data = self.call("cm-u-bk-fx/RmbIdxHis", {
                "lang": "cn", "startDate": start, "endDate": end,
            })
            for item in data.get("records") or []:
                value = numeric(item.get(value_key))
                if value is not None:
                    rows.append({"date": iso_date(item.get("showDate")), "value": value})
        if any(not row["date"] or not start <= row["date"] <= end for row in rows):
            raise SourceError(self.name, "date_mismatch", "人民币序列日期超出请求范围")
        return self.result([{
            **row, "symbol": symbol, "name": name, "unit": unit,
            "frequency": frequency, "currency": "CNY", "market": "CN",
            "source_url": "https://www.chinamoney.com.cn/chinese/bkrmbidx/",
        } for row in rows])
