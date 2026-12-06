"""CSI official current constituent workbooks, with their internal snapshot date."""

from __future__ import annotations

import io
import re
from datetime import UTC, datetime
from typing import Any

import polars as pl

from .base import FetchResult, ResearchProvider, SourceError, iso_date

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


class CsiProvider(ResearchProvider):
    name = "csi"
    minimum_interval = 1.0
    datasets = ("index_constituents",)

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        if dataset != "index_constituents":
            raise SourceError(self.name, "unsupported", "中证此适配器提供官方当前成分快照")
        params = dict(params or {})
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
