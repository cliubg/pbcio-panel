"""The CSRC public index of product summaries and manager change notices."""

from __future__ import annotations

import json
import re
from datetime import date
from urllib.parse import urlencode

from .base import FetchResult, ResearchProvider, SourceError

_SITE = "http://eid.csrc.gov.cn/fund/disclose/"
_COLUMNS = ("fundCode", "fundId", "reportName", "organName", "reportDesp", "reportSendDate")
_PAGE_SIZE = 20  # The public announcement index returns at most 20 records per request.
_NOTICE_TYPES = {
    "FA011": {"FA010070": "基金产品资料概要", "FA010080": "基金产品资料概要更新"},
    "FC100050": {"FC100050": "基金经理变更公告"},
}


def _positive_id(value) -> str:
    value = str(value)
    return value if re.fullmatch(r"[1-9][0-9]*", value) else ""


def _date(value) -> str:
    try:
        normalized = date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        return ""
    return normalized if normalized == value else ""


def _records(provider: ResearchProvider, product_code: str, kind: str, first: date, last: date) -> list[dict]:
    records = []
    total = None
    while total is None or len(records) < total:
        offset = len(records)
        page = offset // _PAGE_SIZE + 1
        query = {
            "sEcho": page, "iColumns": len(_COLUMNS), "iDisplayStart": offset, "iDisplayLength": _PAGE_SIZE,
            **{f"mDataProp_{i}": name for i, name in enumerate(_COLUMNS)}, "iSortingCols": 0,
            "fundType": "", "reportType": kind, "reportYear": "", "fundCompanyShortName": "",
            "fundCode": product_code, "fundShortName": "",
            "startUploadDate": first.isoformat(), "endUploadDate": last.isoformat(),
        }
        data = provider.get_json(
            _SITE + "advanced_search_report.do",
            params={"aoData": json.dumps([{"name": key, "value": value} for key, value in query.items()])},
            headers={"Referer": _SITE + "index.html", "Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        if not isinstance(data, dict) or str(data.get("sEcho")) != str(page):
            raise SourceError(provider.name, "invalid_data", "基金公告未确认请求页码，未发布本批公告")
        reported, all_records = data.get("iTotalDisplayRecords"), data.get("iTotalRecords")
        if type(reported) is not int or type(all_records) is not int or not 0 <= reported <= min(all_records, 20000):
            raise SourceError(provider.name, "invalid_data", "基金公告返回的记录总数无效")
        if total is not None and reported != total:
            raise SourceError(provider.name, "invalid_data", "取数期间基金公告总数变化，请重试")
        total = reported
        received = data.get("aaData")
        if not isinstance(received, list) or len(received) != min(_PAGE_SIZE, total - offset):
            raise SourceError(provider.name, "invalid_data", "基金公告分页不完整，未发布本批公告")
        records.extend(received)
    return records


def _source_document(record: dict, identifier: str, detail: str) -> str:
    attachment = bool(record.get("attachFileName") and record.get("attachFilePath"))
    path = "fund_attach_detail.html" if attachment else "instance_show_pdf_id.do"
    query = {"instanceid": identifier}
    corrections = str(record.get("correctionsNum") or "0")
    if record.get("operationUploadType") != "9090-1010" and corrections.isdigit() and int(corrections) > 0:
        query["uploadInfoDetailId"] = detail
    return _SITE + path + "?" + urlencode(query)


def fund_notices(provider: ResearchProvider, product_code: str, kind: str, first: date, last: date) -> list[dict]:
    rows, seen = [], set()
    allowed = _NOTICE_TYPES[kind]
    window = first.isoformat(), last.isoformat()
    for raw in _records(provider, product_code, kind, first, last):
        if not isinstance(raw, dict):
            raise SourceError(provider.name, "invalid_data", "基金公告记录格式无效")
        code = str(raw.get("fundCode") or "")
        if not re.fullmatch(r"\d{6}", code) or (product_code and code != product_code):
            raise SourceError(provider.name, "identity", "基金公告返回的主代码超出请求范围")
        published = _date(raw.get("reportSendDate"))
        if not window[0] <= published <= window[1]:
            raise SourceError(provider.name, "date_contract", "基金公告送出日期超出所选范围")
        identity = _positive_id(raw.get("fundId"))
        identifier = _positive_id(raw.get("uploadInfoId"))
        detail = _positive_id(raw.get("uploadInfoDetailId"))
        report = str(raw.get("reportCode") or "")
        title = str(raw.get("reportName") or "").strip()
        key = (identifier, detail)
        if not identity or not identifier or not detail or not title or report not in allowed or key in seen:
            raise SourceError(provider.name, "invalid_data", "基金公告编号重复或公告身份、类型不完整")
        seen.add(key)
        rows.append({
            "native_symbol": code, "asset_type": "fund", "market": "CN",
            "record_id": f"{identifier}:{detail}", "date": published, "date_role": "filing_date",
            "announcement_date": published, "source_uploaded_date": _date(raw.get("uploadDate")) or None,
            "title": title, "announcement_type": allowed[report], "announcement_scope": "fund_product",
            "source_product_code": code, "source_fund_id": identity, "source_report_code": report,
            "source_document_id": identifier, "source_document_detail_id": detail,
            "source_url": _source_document(raw, identifier, detail),
        })
    return rows


def fetch_fund_filings(provider: ResearchProvider, shares: dict, symbol: str, first: date, last: date) -> FetchResult:
    code = symbol.split(".", 1)[0] if symbol else ""
    if not shares or (symbol and shares.get(code) != {symbol}):
        raise SourceError(provider.name, "input", "请先同步境内公募基金目录，并填写唯一登记的完整基金主代码")
    if not code and (last - first).days > 30:
        raise SourceError(provider.name, "input", "全市场基金公告一次最多查询相差 30 天的公告日区间")

    rows, missing, unlinked = [], set(), []
    notices = [row for kind in _NOTICE_TYPES for row in fund_notices(provider, code, kind, first, last)]
    if len({row["record_id"] for row in notices}) != len(notices):
        raise SourceError(provider.name, "invalid_data", "不同公告类型出现重复编号，未发布本批公告")
    for row in notices:
        product_code = row["source_product_code"]
        registered = shares.get(product_code, set())
        if len(registered) != 1:
            missing.add(product_code)
            unlinked.append({key: row[key] for key in ("source_product_code", "source_fund_id", "source_document_id",
                                                      "announcement_date", "title", "source_url")})
            continue
        rows.append({**row, "symbol": next(iter(registered))})
    failures = [{"symbol": product_code, "category": "identity", "message": "基金主代码在本机目录缺失或登记不唯一"}
                for product_code in sorted(missing)]
    return FetchResult(rows, provider.name, {
        "raw_record_count": len(notices), "unmatched_product_codes": len(missing),
        "unlinked_fund_notices": unlinked,
        "first_notice_date": first.isoformat(), "last_notice_date": last.isoformat(),
        "no_new_fund_notices": not notices, "partial": bool(failures), "failed_symbols": failures,
    })
