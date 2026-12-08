"""ChinaBond's publicly listed annual standard-term workbook for CDB YTM."""

from __future__ import annotations

from collections.abc import Iterable
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric

CDB_SYMBOL = "CHINABOND_CDB.CN"
CDB_NAME = "中债国开债收益率曲线"
CDB_CURVE_ID = "8a8b2ca037a7ca910137bfaa94fa5057"
CDB_ORIGIN = "https://yield.chinabond.com.cn"
CDB_ANNUAL_PATH = "/cbweb-mn/yc/downYearBzqx"
CDB_LIST_URL = CDB_ORIGIN + CDB_ANNUAL_PATH + "List"
_CDB_QUERY = {"locale": "zh_CN", "wrjxCBFlag": "0", "ycDefId": CDB_CURVE_ID, "zblx": "txy"}
_WORKBOOK_COLUMNS = ("日期", "标准期限说明", "标准期限(年)", "收益率(%)")


class _AnnualMenu(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.heading = False
        self.heading_text: list[str] = []
        self.years: set[int] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "h4":
            self.heading = True
        if tag != "a":
            return
        link = urlsplit(dict(attrs).get("href") or "")
        if link.path != CDB_ANNUAL_PATH or link.netloc not in ("", "yield.chinabond.com.cn"):
            return
        if link.scheme not in ("", "https"):
            return
        query = parse_qs(link.query)
        if any(query.get(key) != [_CDB_QUERY[key]] for key in ("ycDefId", "wrjxCBFlag", "zblx")):
            return
        years = query.get("year", [])
        if len(years) == 1 and len(years[0]) == 4 and years[0].isdigit():
            self.years.add(int(years[0]))

    def handle_endtag(self, tag: str) -> None:
        if tag == "h4":
            self.heading = False

    def handle_data(self, data: str) -> None:
        if self.heading:
            self.heading_text.append(data)


def _annual_years(html: str) -> set[int]:
    menu = _AnnualMenu()
    menu.feed(html)
    title = "".join(menu.heading_text).replace("（", "(").replace("）", ")")
    if CDB_NAME + "(到期)" not in title or not menu.years:
        raise SourceError("chinabond", "invalid_data", "中债未返回可核对的国开债到期曲线年度文件清单")
    return menu.years


def _workbook_rows(raw: bytes) -> list[tuple]:
    import fastexcel

    try:
        workbook = fastexcel.read_excel(raw)
        return workbook.load_sheet(0, header_row=None).to_polars().rows()
    except (fastexcel.FastExcelError, ValueError, TypeError):
        raise SourceError("chinabond", "invalid_data", "中债国开债年度文件不是可识别的标准期限工作簿") from None


def _annual_rows(rows: Iterable[tuple], year: int) -> list[dict[str, Any]]:
    iterator = iter(rows)
    header = next(iterator, ())
    if tuple(header) != _WORKBOOK_COLUMNS:
        raise SourceError("chinabond", "invalid_data", "中债国开债年度文件缺少可验证的日期、期限或收益率单位")
    seen: set[tuple[str, float]] = set()
    result = []
    for row in iterator:
        if not any(cell is not None and cell != "" for cell in row):
            continue
        if len(row) != 4:
            raise SourceError("chinabond", "invalid_data", "中债国开债年度文件列数不符")
        raw_date, tenor, raw_term, raw_rate = row
        try:
            stamp = iso_date(str(raw_date).replace("/", "-"))
        except ValueError:
            raise SourceError("chinabond", "invalid_data", "中债国开债年度文件含无效观察日") from None
        if not stamp or int(stamp[:4]) != year:
            raise SourceError("chinabond", "date_mismatch", "中债国开债年度文件含其他年度的观察日")
        term, value = numeric(raw_term), numeric(raw_rate)
        if term is None or term < 0 or not isinstance(tenor, str) or not tenor.strip():
            raise SourceError("chinabond", "invalid_data", "中债国开债年度文件含无法核对的期限")
        if value is None:
            if raw_rate not in (None, "", "-", "--"):
                raise SourceError("chinabond", "invalid_data", "中债国开债年度文件含非数字收益率")
            continue
        if (stamp, term) in seen:
            raise SourceError("chinabond", "invalid_data", "中债国开债年度文件含重复的同日期限记录")
        seen.add((stamp, term))
        result.append({
            "symbol": CDB_SYMBOL, "date": stamp, "value": value / 100,
            "raw_value_percent": value, "unit": "ratio", "frequency": "daily",
            "name": f"{CDB_NAME} {tenor}", "curve": CDB_SYMBOL, "category": "国开债",
            "term_years": term, "tenor": tenor, "yield_type": "ytm", "curve_provider": "ChinaBond",
            "currency": "CNY", "market": "CN", "source": "chinabond",
            "record_id": f"{CDB_SYMBOL}|{stamp}|{term:g}",
        })
    return result


def fetch_cdb_annual(provider: ResearchProvider, params: dict[str, Any]) -> FetchResult:
    try:
        end = iso_date(params.get("date") or params.get("end_date"))
        start = end if params.get("date") else iso_date(params.get("start_date")) or end
    except ValueError:
        raise SourceError("chinabond", "input", "中债国开债查询需要有效的起止日期") from None
    if start and (not end or start > end):
        raise SourceError("chinabond", "input", "中债国开债查询需要有效的起止日期")

    years = _annual_years(provider.request("GET", CDB_LIST_URL, params=_CDB_QUERY).text)
    wanted = set(range(int(start[:4]), int(end[:4]) + 1)) if start and end else {max(years)}
    selected_years = sorted(wanted & years)
    unavailable = sorted(wanted - years)
    if not selected_years:
        raise SourceError("chinabond", "history_unavailable", "请求年度暂无公开国开债年度文件",
                          details={"unavailable_years": unavailable})
    rows = []
    for year in selected_years:
        url = CDB_ORIGIN + CDB_ANNUAL_PATH
        data = provider.request("GET", url, params={**_CDB_QUERY, "year": year}).content
        published = _annual_rows(_workbook_rows(data), year)
        rows.extend(row for row in published if (not start or row["date"] >= start) and (not end or row["date"] <= end))
    if rows and not end:
        latest = max(row["date"] for row in rows)
        rows = [row for row in rows if row["date"] == latest]
    rows.sort(key=lambda row: (row["date"], row["term_years"]))
    observed = {row["date"] for row in rows}
    return provider.result(
        rows, source_url=CDB_LIST_URL, historical_mode="published_annual_workbook",
        requested_start=start, requested_end=end,
        observed_start=min(observed, default=None), observed_end=max(observed, default=None),
        observed_days=len(observed), coverage_scope="publisher_observations",
        available_years=sorted(years), unavailable_years=unavailable, partial=bool(unavailable),
    )
