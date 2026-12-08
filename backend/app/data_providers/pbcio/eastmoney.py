"""Published Eastmoney fund-share classification directory, without name inference."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime, timedelta
from html import unescape
from typing import Any

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric
from .macro import TableParser


def parse_fund_classifications(content: str) -> list[dict[str, Any]]:
    start, end = content.find("["), content.rfind("]")
    if start < 0 or end < start:
        raise SourceError("eastmoney", "invalid_data", "基金分类目录缺少数据列表")
    try:
        records = json.loads(content[start:end + 1])
    except ValueError:
        raise SourceError("eastmoney", "invalid_data", "基金分类目录格式无效") from None
    rows = []
    for record in records:
        if not isinstance(record, list) or len(record) < 5:
            raise SourceError("eastmoney", "invalid_data", "基金分类目录字段不完整")
        code, abbreviation, name, category, pinyin = record[:5]
        if not isinstance(code, str) or not code.isdigit() or len(code) != 6:
            raise SourceError("eastmoney", "invalid_data", "基金分类目录包含无效代码")
        rows.append({
            "symbol": f"{code}.OF", "fund_code": code, "native_symbol": code,
            "name": name, "category": category or None,
            "category_original": category or None,
            "abbreviation": abbreviation, "pinyin": pinyin,
            "classification_provider": "东方财富基金分类",
            "classification_basis": "published_directory_field",
            "market": "CN", "asset_type": "fund",
            "record_id": f"fund_classification|{code}", "source": "eastmoney",
        })
    return rows


_INDEX_MARKETS = {".SH": 1, ".SZ": 0, ".BJ": 0, ".HK": 100, ".US": 100}
_INDEX_CURRENCIES = {"CN": "CNY", "HK": "HKD", "US": "USD"}


def eastmoney_index_secid(symbol: str) -> tuple[str, str, str]:
    """Map an internal index symbol to the Eastmoney secid, market and native code."""
    text = str(symbol or "").strip().upper()
    code, _, suffix = text.partition(".")
    market_code = _INDEX_MARKETS.get("." + suffix)
    if not code or market_code is None:
        raise SourceError("eastmoney", "input", "该指数代码没有对应的东方财富市场标识")
    market = "CN" if market_code in (0, 1) else suffix
    return f"{market_code}.{code}", market, code


def normalize_eastmoney_index_kline(
    symbol: str, payload: dict[str, Any], start: date, end: date
) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or payload.get("rc") != 0 or not isinstance(payload.get("data"), dict):
        raise SourceError("eastmoney", "invalid_data", "东方财富指数日线返回格式无效")
    data = payload["data"]
    klines = data.get("klines")
    if not isinstance(klines, list):
        raise SourceError("eastmoney", "invalid_data", "东方财富指数日线缺少数据列表")
    _, market, native_code = eastmoney_index_secid(symbol)
    rows, seen = [], set()
    for line in klines:
        fields = str(line or "").split(",")
        if len(fields) < 8:
            raise SourceError("eastmoney", "invalid_data", "东方财富指数日线字段不完整")
        stamp = iso_date(fields[0])
        values = [numeric(value) for value in fields[1:7]]
        if not stamp or any(value is None for value in values):
            raise SourceError("eastmoney", "invalid_data", "东方财富指数日线数值无法解析")
        day = date.fromisoformat(stamp)
        if day < start or day > end:
            raise SourceError("eastmoney", "date_mismatch", "东方财富指数日线超出请求区间")
        open_price, close_price, high, low, volume, amount = values
        if close_price <= 0 or high < low or open_price <= 0:
            raise SourceError("eastmoney", "invalid_data", "东方财富指数日线价格无效")
        if stamp in seen:
            raise SourceError("eastmoney", "invalid_data", "东方财富指数日线包含重复日期")
        seen.add(stamp)
        rows.append({
            "symbol": symbol.upper(), "native_symbol": native_code, "date": stamp,
            "open": open_price, "high": high, "low": low, "close": close_price,
            "volume": volume, "amount": amount, "market": market,
            "asset_type": "index", "currency": _INDEX_CURRENCIES[market],
            "price_basis": "price_index", "source": "eastmoney",
            "record_id": f"{symbol.upper()}|{stamp}",
        })
    rows.sort(key=lambda row: row["date"])
    return rows


class EastmoneyProvider(ResearchProvider):
    name = "eastmoney"
    datasets = ("fund_classifications", "fund_holdings", "fund_assets", "fund_filings", "daily")

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        if dataset == "daily":
            return self._index_daily(dict(params or {}))
        if dataset == "fund_holdings":
            return self._holdings(dict(params or {}))
        if dataset == "fund_assets":
            return self._assets(dict(params or {}))
        if dataset == "fund_filings":
            return self._filings(dict(params or {}))
        if dataset != "fund_classifications":
            raise SourceError(self.name, "unsupported", "该来源提供公募基金公开细分类")
        url = "https://fund.eastmoney.com/js/fundcode_search.js"
        response = self.request("GET", url)
        response.encoding = "utf-8-sig"
        rows = parse_fund_classifications(response.text)
        params = params or {}
        if params.get("symbols") or params.get("symbol"):
            wanted = {
                str(code).split(".")[0]
                for code in params.get("symbols") or [params["symbol"]]
            }
            rows = [row for row in rows if row["fund_code"] in wanted]
        return self.result(
            rows, classification_provider="东方财富基金分类",
            source_url=url, directory_last_modified=response.headers.get("Last-Modified"),
            retrieved_at=datetime.now(UTC).isoformat(),
        )

    def _index_daily(self, params: dict[str, Any]) -> FetchResult:
        symbol = str(params.get("symbol") or "").strip().upper()
        end = date.fromisoformat(str(params.get("end_date") or params.get("date") or date.today()))
        start_text = params.get("start_date")
        start = date.fromisoformat(str(start_text)) if start_text else end - timedelta(days=365 * 3)
        if start > end:
            raise SourceError(self.name, "input", "指数日线起止日期无效")
        secid, _, _ = eastmoney_index_secid(symbol)
        url = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
        payload = self.get_json(url, params={
            "secid": secid, "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58", "klt": 101, "fqt": 1,
            "beg": start.strftime("%Y%m%d"), "end": end.strftime("%Y%m%d"),
        }, headers={"Referer": "https://quote.eastmoney.com/"})
        rows = normalize_eastmoney_index_kline(symbol, payload, start, end)
        return self.result(rows, source_url=url, secid=secid,
                           index_name=(payload.get("data") or {}).get("name"), frequency="daily")

    def _holdings(self, params: dict[str, Any]) -> FetchResult:
        symbol = str(params.get("symbol") or "")
        code = symbol.split(".")[0]
        if not code.isdigit() or len(code) != 6:
            raise SourceError(self.name, "input", "请选择有效的六位公募代码")
        period = str(params.get("period") or params.get("period_end") or "").replace("-", "")
        year = int(period[:4]) if len(period) == 8 else datetime.now().year
        url = "https://fundf10.eastmoney.com/FundArchivesDatas.aspx"
        response = self.request("GET", url, params={
            "type": "jjcc", "code": code, "topline": 10, "year": year,
        }, headers={"Referer": "https://fundf10.eastmoney.com/"})
        rows = parse_fund_holdings(response.text, symbol, period=iso_date(period) if period else None)
        return self.result(
            rows, holdings_scope="published_top_equity_holdings",
            source_url=url, publication_date_available=False,
            **({"snapshot_scopes": [{"symbol": symbol, "period_end": value} for value in sorted({row["period_end"] for row in rows if row.get("period_end")})]} if not params.get("limit") and not params.get("offset") else {}),
        )

    def _filings(self, params: dict[str, Any]) -> FetchResult:
        symbol = str(params.get("symbol") or "")
        code = symbol.split(".")[0]
        if not code.isdigit() or len(code) != 6:
            raise SourceError(self.name, "input", "请选择有效的六位公募代码")
        categories = {"all": 0, "operation": 1, "dividend": 2, "report": 3, "manager": 4, "sales": 5, "other": 6}
        category = str(params.get("category") or "manager")
        if category not in categories:
            raise SourceError(self.name, "input", "基金公告分类无效")
        url = "https://api.fund.eastmoney.com/f10/JJGG"
        page_size = max(1, min(100, int(params.get("page_size", 20))))
        max_pages = max(1, min(100, int(self.config.get("max_pages", 50))))
        limit = max(1, int(params["limit"])) if params.get("limit") is not None else None
        start, end = iso_date(params.get("start_date")), iso_date(params.get("end_date"))
        rows, seen = [], set()
        total = 0
        downloaded = 0
        for page in range(1, max_pages + 1):
            payload = self.get_json(url, params={
                "fundcode": code, "pageIndex": page, "pageSize": page_size,
                "type": categories[category],
            }, headers={"Referer": "https://fundf10.eastmoney.com/"})
            if payload.get("ErrCode") != 0 or not isinstance(payload.get("Data"), list):
                raise SourceError(self.name, "invalid_data", "基金公告列表暂不可用")
            items = payload["Data"]
            total = int(payload.get("TotalCount") or 0)
            if not items and downloaded < total:
                raise SourceError(self.name, "pagination", "基金公告分页提前结束")
            for item in items:
                identifier = str(item.get("ID") or "")
                if not re.fullmatch(r"AN\d+", identifier) or str(item.get("FUNDCODE")) != code:
                    raise SourceError(self.name, "identity", "基金公告原文标识与所选基金不一致")
                if identifier in seen:
                    raise SourceError(self.name, "pagination", "基金公告分页重复")
                seen.add(identifier)
                stamp = iso_date(item.get("PUBLISHDATEDesc") or item.get("PUBLISHDATE"))
                if stamp is None:
                    continue
                if (start and stamp < start) or (end and stamp > end):
                    continue
                rows.append({
                    "symbol": symbol, "date": stamp, "announcement_date": stamp,
                    "title": item.get("TITLE"), "category": category,
                    "source_category": item.get("NEWCATEGORY"), "announcement_id": identifier,
                    "source_url": f"https://fund.eastmoney.com/gonggao/{code},{identifier}.html",
                    "pdf_url": f"https://pdf.dfcfw.com/pdf/H2_{identifier}_1.pdf"
                    if str(item.get("ATTACHTYPE")) == "0" else None,
                    "market": "CN", "asset_type": "fund", "source": self.name,
                    "record_id": f"{symbol}|{identifier}",
                    "manager_record_linkage": "fund_level_notice_not_person_identity_match",
                })
                if limit is not None and len(rows) >= limit:
                    return self.result(rows, source_total=total, retrieved_count=len(seen),
                                       limited=True, category=category, source_url=url)
            downloaded += len(items)
            if downloaded >= total:
                return self.result(rows, source_total=total, retrieved_count=downloaded,
                                   limited=False, category=category, source_url=url)
        raise SourceError(self.name, "pagination", "基金公告达到有界分页限制，请缩小查询或提高限额")

    def _assets(self, params: dict[str, Any]) -> FetchResult:
        symbol = str(params.get("symbol") or "")
        code = symbol.split(".")[0]
        if not code.isdigit() or len(code) != 6:
            raise SourceError(self.name, "input", "请选择有效的六位公募代码")
        url = f"https://fundf10.eastmoney.com/jbgk_{code}.html"
        response = self.request("GET", url, headers={"Referer": "https://fundf10.eastmoney.com/"})
        response.encoding = "utf-8"
        match = re.search(r"净资产规模[：:]\s*<span[^>]*>(.*?)</span>", response.text, re.DOTALL)
        if not match:
            return self.result([], source_url=url)
        raw = unescape(re.sub(r"<[^>]+>", "", match.group(1)))
        amount = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*亿元", raw)
        stamp = re.search(r"\d{4}-\d{2}-\d{2}", raw)
        if not amount or not stamp:
            raise SourceError(self.name, "invalid_data", "基金披露规模缺少明确的单位或报告期")
        value = float(amount.group(1)) * 100_000_000
        rows = [{
            "symbol": symbol, "date": stamp.group(), "period_end": stamp.group(),
            "value": value, "net_asset": value, "unit": "CNY", "currency": "CNY",
            "asset_data_kind": "net_asset_value", "market": "CN",
            "reported_value_text": raw.strip(), "announcement_date": None,
            "scope": "source_reported_fund_scale", "source_url": url,
            "record_id": f"{symbol}|{stamp.group()}|net_asset",
        }]
        return self.result(rows, source_url=url, publication_date_available=False)


def parse_fund_holdings(
    content: str, fund_symbol: str, *, period: str | None = None,
) -> list[dict[str, Any]]:
    match = re.search(r'content\s*:\s*("(?:\\.|[^"\\])*")', content)
    if match:
        try:
            content = json.loads(match.group(1))
        except ValueError:
            raise SourceError("eastmoney", "invalid_data", "基金持仓内容格式无效") from None
    output = []
    previous_end = 0
    for section in re.finditer(r"<table\b[^>]*>.*?</table>", content, re.DOTALL | re.IGNORECASE):
        prefix = content[previous_end:section.start()]
        previous_end = section.end()
        dates = re.findall(r"\d{4}-\d{2}-\d{2}", prefix)
        if not dates:
            continue
        end_date = iso_date(dates[-1])
        if period and end_date != period:
            continue
        parser = TableParser()
        parser.feed(section.group())
        header = next((row for row in parser.rows if "股票代码" in row), None)
        if header is None:
            continue
        columns = {
            "code": header.index("股票代码"), "name": header.index("股票名称"),
            "weight": next((i for i, cell in enumerate(header) if "占净值" in cell), None),
            "shares": next((i for i, cell in enumerate(header) if "持股数" in cell), None),
            "value": next((i for i, cell in enumerate(header) if "持仓市值" in cell), None),
        }
        for values in parser.rows:
            if len(values) != len(header):
                continue
            security = values[columns["code"]].strip()
            if not security.isdigit():
                continue
            numbers = {
                field: numeric(values[index].replace(",", "").removesuffix("%"))
                if index is not None else None
                for field, index in columns.items() if field in ("weight", "shares", "value")
            }
            weight, shares, value = (numbers[field] for field in ("weight", "shares", "value"))
            shares_are_wan = columns["shares"] is not None and "万股" in header[columns["shares"]]
            value_is_wan = columns["value"] is not None and "万元" in header[columns["value"]]
            output.append({
                "symbol": fund_symbol, "date": end_date, "period_end": end_date,
                "announcement_date": None, "holding_code": security,
                "holding_name": values[columns["name"]], "market": "CN",
                "weight_nav_ratio": weight / 100 if weight is not None else None,
                "holding_shares": shares * 10_000 if shares is not None and shares_are_wan else None,
                "market_value": value * 10_000 if value is not None and value_is_wan else None,
                "market_value_currency": "CNY", "shares_unit": "shares",
                "holdings_scope": "published_top_equity_holdings",
                "source": "eastmoney",
                "record_id": f"{fund_symbol}|{end_date}|{security}",
            })
    return output
