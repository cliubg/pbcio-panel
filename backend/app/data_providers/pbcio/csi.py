"""CSI official current constituent workbooks, with their internal snapshot date."""

from __future__ import annotations

import io
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

import polars as pl

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric

_COUNTS = {"000300": 300, "000905": 500, "000852": 1000}
_FIELDS = {
    "date": "日期Date", "index": "指数代码 Index Code", "index_name": "指数名称 Index Name",
    "code": "成份券代码Constituent Code", "name": "成份券名称Constituent Name",
    "exchange": "交易所Exchange",
}
_EXCHANGES = {"深圳证券交易所": "SZ", "上海证券交易所": "SH", "北京证券交易所": "BJ"}


def normalize_csi_constituents(
    records: list[dict[str, Any]], code: str, *, requested_date: str | None = None,
) -> list[dict[str, Any]]:
    rows, seen, dates = [], set(), set()
    for item in records:
        if any(field not in item for field in _FIELDS.values()):
            raise SourceError("csi", "invalid_data", "中证成分文件缺少关键字段")
        if str(item[_FIELDS["index"]]).strip() != code:
            raise SourceError("csi", "identity", "中证成分文件与所选指数不一致")
        stamp = iso_date(item[_FIELDS["date"]])
        if not stamp or (requested_date and stamp != requested_date):
            raise SourceError("csi", "date_mismatch", "中证当前成分文件不对应所选历史日期")
        dates.add(stamp)
        member = str(item[_FIELDS["code"]]).strip()
        exchange = _EXCHANGES.get(str(item[_FIELDS["exchange"]]).strip())
        if not re.fullmatch(r"\d{6}", member) or not exchange:
            raise SourceError("csi", "identity", "中证成分证券代码或交易所不可验证")
        constituent = f"{member}.{exchange}"
        if constituent in seen:
            raise SourceError("csi", "invalid_data", "中证成分文件包含重复证券")
        seen.add(constituent)
        rows.append({
            "symbol": f"{code}.SH", "native_symbol": code, "name": item[_FIELDS["index_name"]],
            "date": stamp, "snapshot_date": stamp, "market": "CN", "asset_type": "index",
            "constituent_symbol": constituent, "constituent_code": member,
            "constituent_name": item[_FIELDS["name"]], "constituent_exchange": exchange,
            "weight": None, "effective_date": None, "membership_start_date": None,
            "membership_date_basis": "snapshot_only_not_individual_inclusion_date",
            "source": "csi", "record_id": f"{code}|{stamp}|{constituent}",
        })
    if len(dates) != 1:
        raise SourceError("csi", "date_mismatch", "中证成分文件没有唯一实际观察日")
    if code in _COUNTS and len(rows) != _COUNTS[code]:
        raise SourceError("csi", "coverage", "中证当前成分数量与指数定义不符")
    return rows


def normalize_csi_index_valuation(
    payload: dict[str, Any], symbol: str, start: date, end: date
) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or str(payload.get("code")) != "200" or not isinstance(payload.get("data"), list):
        raise SourceError("csi", "invalid_data", "中证指数估值返回格式无效")
    rows, seen = [], set()
    for item in payload["data"]:
        if not isinstance(item, dict):
            raise SourceError("csi", "invalid_data", "中证指数估值记录格式无效")
        stamp = iso_date(item.get("tradeDate"))
        pe = numeric(item.get("peg"))
        if not stamp:
            raise SourceError("csi", "invalid_data", "中证指数估值缺少观察日")
        if pe is None or pe <= 0:
            continue
        day = date.fromisoformat(stamp)
        if day < start or day > end:
            raise SourceError("csi", "date_mismatch", "中证指数估值超出请求区间")
        if stamp in seen:
            raise SourceError("csi", "invalid_data", "中证指数估值包含重复日期")
        seen.add(stamp)
        rows.append({
            "symbol": symbol.upper(), "date": stamp, "index_code": str(item.get("indexCode") or ""),
            "index_name": item.get("indexNameCn") or item.get("indexNameCnAll"),
            "pe": pe, "date_role": "index_valuation_date", "frequency": "daily",
            "asset_type": "index", "currency": "CNY", "source": "csi",
            "valuation_field": "csindex.index-perf.peg",
            "record_id": f"{symbol.upper()}|{stamp}",
        })
    if not rows:
        raise SourceError("csi", "invalid_data", "中证指数估值缺少有效市盈率")
    rows.sort(key=lambda row: row["date"])
    return rows


class CsiProvider(ResearchProvider):
    name = "csi"
    minimum_interval = 1.0
    datasets = ("index_constituents", "index_valuation")
    valuation_markets = ("CN",)
    valuation_categories = ("宽基", "行业", "主题")

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = dict(params or {})
        if dataset == "index_valuation":
            return self._valuation(params)
        if dataset == "index_constituents":
            return self._constituents(params)
        if dataset != "index_constituents":
            raise SourceError(self.name, "unsupported", "中证此适配器提供官方成分和指数估值")

    def _valuation(self, params: dict[str, Any]) -> FetchResult:
        symbol = str(params.get("symbol") or "").strip().upper()
        code = symbol.split(".")[0]
        if not re.fullmatch(r"\d{6}", code):
            raise SourceError(self.name, "input", "请选择有效的中证六位指数代码")
        end = date.fromisoformat(str(params.get("end_date") or params.get("date") or date.today()))
        start_text = params.get("start_date")
        start = date.fromisoformat(str(start_text)) if start_text else end - timedelta(days=365 * 5)
        if start > end:
            raise SourceError(self.name, "input", "中证指数估值起止日期无效")
        url = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
        payload = self.get_json(url, params={
            "indexCode": code, "startDate": start.strftime("%Y%m%d"), "endDate": end.strftime("%Y%m%d"),
        }, headers={"Referer": "https://www.csindex.com.cn/"})
        rows = normalize_csi_index_valuation(payload, symbol, start, end)
        return self.result(
            rows, source_url=url, frequency="daily", valuation_field="csindex.index-perf.peg",
            skipped_invalid_valuation_rows=len(payload["data"]) - len(rows),
        )

    def _constituents(self, params: dict[str, Any]) -> FetchResult:
        code = str(params.get("symbol") or params.get("index_code") or "").split(".")[0]
        if not re.fullmatch(r"\d{6}", code):
            raise SourceError(self.name, "input", "请选择有效的中证六位指数代码")
        url = f"https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/{code}cons.xls"
        response = self.request("GET", url)
        if len(response.content) > 20_000_000:
            raise SourceError(self.name, "invalid_data", "中证成分文件超出有界解析大小")
        try:
            frame = pl.read_excel(io.BytesIO(response.content), engine="calamine")
        except Exception:  # noqa: BLE001 -- native workbook parsers expose multiple exception classes
            raise SourceError(self.name, "invalid_data", "中证当前成分工作簿不可解析") from None
        requested = iso_date(params.get("date"))
        rows = normalize_csi_constituents(frame.to_dicts(), code, requested_date=requested)
        for row in rows:
            row["source_url"] = url
        return self.result(
            rows, source_url=url, snapshot_only=True, historical_lookup_available=False,
            source_last_modified=response.headers.get("Last-Modified"),
            retrieved_at=datetime.now(UTC).isoformat(),
            individual_inclusion_dates_available=False,
        )
