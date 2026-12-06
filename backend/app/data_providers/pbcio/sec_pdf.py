"""Fail-closed extraction of TSMC's issuer-hosted, IASB IFRS Form 20-F tables.

This is a document-derived fallback, not an XBRL feed. Only the original TWD
column is normalized; the report's USD convenience translation stays in provenance.
"""

from __future__ import annotations

import hashlib
import io
import re
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from typing import Any
from urllib.parse import unquote, urljoin, urlparse
from zoneinfo import ZoneInfo

from .base import SourceError

ISSUER_PAGE = "https://investor.tsmc.com/english/annual-reports"
_ISSUER = "taiwan semiconductor manufacturing company limited"
_HEADINGS = {
    "balance_sheet": "CONSOLIDATED STATEMENTS OF FINANCIAL POSITION",
    "income": "CONSOLIDATED STATEMENTS OF PROFIT OR LOSS AND OTHER COMPREHENSIVE INCOME",
    "cash_flow": "CONSOLIDATED STATEMENTS OF CASH FLOWS",
}
_FOOTERS = {"balance_sheet": {4, 5}, "income": {6, 7}, "cash_flow": {10, 11, 12}}
_AMOUNT = r"(?:\d{1,3}(?:,\d{3})+|\d+)\.\d+"
_NUMBER = re.compile(rf"(?<![\w.,])(?:\({_AMOUNT}\)|{_AMOUNT}|(?<!\S)-(?!\S))(?![\w.,])")
_MILLION = Decimal(1_000_000)
_QUANTUM = Decimal("0.1")


def _reject(message: str) -> None:
    raise SourceError("sec", "document_validation", message)


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self.href = ""
        self.label: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.href = dict(attrs).get("href") or ""
            self.label = []

    def handle_data(self, data: str) -> None:
        if self.href:
            self.label.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self.href:
            self.links.append((" ".join(self.label), self.href))
            self.href = ""


def discover_tsmc_pdf(html: str, year: int) -> str:
    """Follow the issuer's actual annual-report link, without guessing file names."""
    parser = _Links()
    parser.feed(html)
    candidates = set()
    for label, href in parser.links:
        url = urljoin(ISSUER_PAGE, href)
        parsed = urlparse(url)
        path = unquote(parsed.path)
        if (re.search(r"form\s+20\s*-\s*f", label, re.I)
                and parsed.scheme == "https" and parsed.netloc == "investor.tsmc.com"
                and path.startswith("/sites/ir/sec-filings/") and path.lower().endswith(".pdf")
                and re.search(rf"(?<!\d){year}(?!\d)", path)):
            candidates.add(url)
    if len(candidates) != 1:
        _reject("台积电官网未提供唯一匹配年度的 Form 20-F PDF，未补写三表")
    return candidates.pop()


def _columns(text: str, year: int, table: str) -> list[tuple[int, str]]:
    header = [line for line in text.splitlines() if line.strip()][:12]
    for index, line in enumerate(header):
        currencies = re.findall(r"NT\$|US\$", line)
        if not currencies:
            continue
        years = [int(v) for v in re.findall(r"\b20\d{2}\b", " ".join(header[max(0, index - 2):index]))]
        expected = [year - 1, year] if table == "balance_sheet" else [year - 2, year - 1, year]
        if years != expected or currencies != ["NT$"] * len(expected) + ["US$"]:
            _reject("台积电三表年度或原币与美元便利折算列发生变化，未补写三表")
        return [(value, "TWD") for value in years] + [(year, "USD")]
    _reject("台积电三表缺少明确的年度与币种表头，未补写三表")


def _values(line: str, columns: list[tuple[int, str]]) -> list[tuple[str, Decimal]]:
    raw = _NUMBER.findall(line)
    if len(raw) != len(columns):
        _reject("台积电三表金额列不完整或版式已变化，未补写三表")
    return [(value, Decimal(0) if value == "-" else Decimal(value.replace(",", "").replace("(", "-").replace(")", "")))
            for value in raw]


def normalize_tsmc_pages(
    pages: list[tuple[int, str]], filing: dict[str, Any], *, pdf_url: str, pdf_sha256: str,
    symbol: str = "TSM.US",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Normalize only after identity, column, precision and accounting checks pass."""
    period = str(filing.get("period_end") or "")
    if not re.fullmatch(r"20\d{2}-12-31", period) or filing.get("form") != "20-F":
        _reject("台积电 PDF 回退只接受明确年末报告期的同份 Form 20-F")
    year = int(period[:4])
    if year != 2025:
        _reject("该年度台积电 PDF 模板尚未验收，需人工维护；未自动扩展已验证年度")
    combined = re.sub(r"\s+", " ", " ".join(text for _, text in pages)).casefold()
    cover = re.sub(r"\s+", " ", " ".join(text for page, text in pages if page <= 3)).casefold()
    if (_ISSUER not in cover or not re.search(r"form\s+20\s*-\s*f", cover)
            or not re.search(rf"for the fiscal year ended december\s+31,?\s+{year}\b", cover)):
        _reject("台积电 PDF 发行人、表格种类或财政年度与 SEC 同份备案不符")
    if "ifrs accounting standards as issued by the international accounting standards board (iasb)" not in combined:
        _reject("台积电 PDF 未核实为 IASB IFRS，不能用台湾版准则替代 SEC 三表")
    filed = date.fromisoformat(str(filing["date"]))
    audit_date = f"{filed.strftime('%B')} {filed.day}, {filed.year}".casefold()
    if audit_date not in combined:
        _reject("台积电 PDF 审计日期与所选 SEC 年度备案尚未匹配")

    mappings = {
        "balance_sheet": {
            "Cash and cash equivalents": "cash", "Inventories": "inventories",
            "Total current assets": "current_assets", "Total noncurrent assets": "noncurrent_assets",
            "Total current liabilities": "current_liabilities", "Total noncurrent liabilities": "noncurrent_liabilities",
            "Total liabilities": "total_liabilities", "Total equity": "total_equity",
            "Equity attributable to shareholders of the parent": "equity_parent",
        },
        "income": {
            "NET REVENUE": "revenue", "COST OF REVENUE": "operating_cost",
            "GROSS PROFIT": "gross_profit", "INCOME FROM OPERATIONS": "operating_profit",
            "INCOME BEFORE INCOME TAX": "profit_before_tax", "INCOME TAX EXPENSE": "income_tax",
            "NET INCOME": "net_profit", "Research and development": "research_expense",
            "General and administrative": "general_admin_expense", "Marketing": "marketing_expense",
        },
        "cash_flow": {
            "Net cash generated by operating activities": "net_operating_cash_flow",
            "Net cash used in investing activities": "net_investing_cash_flow",
            "Net cash used in financing activities": "net_financing_cash_flow",
            "NET INCREASE IN CASH AND CASH EQUIVALENTS": "net_change_cash",
            "CASH AND CASH EQUIVALENTS, BEGINNING OF YEAR": "cash_begin",
            "CASH AND CASH EQUIVALENTS, END OF YEAR": "cash_end",
        },
    }
    found: dict[str, dict[str, dict]] = {table: {} for table in _HEADINGS}
    footers: dict[str, set[int]] = {table: set() for table in _HEADINGS}
    page_numbers: dict[str, list[int]] = {table: [] for table in _HEADINGS}
    for page_number, text in pages:
        lines = [line for line in text.splitlines() if line.strip()]
        if not lines or not lines[0].casefold().startswith(_ISSUER):
            continue
        table = next((key for key, heading in _HEADINGS.items() if len(lines) > 1 and lines[1].strip() == heading), None)
        if table is None:
            continue
        if "(In Millions of New Taiwan Dollars or U.S. Dollars" not in text:
            _reject("台积电原表披露单位发生变化，未将其他单位当百万金额")
        footer = re.search(r"\bF\s*-\s*(\d+)\s*$", text)
        if not footer:
            _reject("台积电原表缺少可核对的 F 页码")
        printed_page = int(footer.group(1))
        if printed_page in footers[table]:
            _reject("台积电原表页码重复，未补写三表")
        footers[table].add(printed_page)
        page_numbers[table].append(page_number)
        columns = _columns(text, year, table)
        section = ""
        for index, line in enumerate(lines):
            stripped = line.strip()
            label = re.split(r"\s{2,}", stripped, maxsplit=1)[0]
            if label in {"NET INCOME (LOSS) ATTRIBUTABLE TO:", "TOTAL COMPREHENSIVE INCOME (LOSS) ATTRIBUTABLE TO:", "EARNINGS PER SHARE", "EARNINGS PER EQUIVALENT ADS"}:
                section = label
            field = mappings[table].get(label)
            if table == "balance_sheet" and label == "TOTAL":
                field = "total_assets"
            if table == "income" and label == "Shareholders of the parent" and section == "NET INCOME (LOSS) ATTRIBUTABLE TO:":
                field = "net_profit_parent"
            if table == "income" and label in {"Basic earnings per share", "Diluted earnings per share"}:
                if section == "EARNINGS PER SHARE":
                    field = "eps" if label.startswith("Basic") else "diluted_eps"
                elif section == "EARNINGS PER EQUIVALENT ADS":
                    field = "eps_ads" if label.startswith("Basic") else "diluted_eps_ads"
            if table == "cash_flow" and label == "EQUIVALENTS" and index and lines[index - 1].strip() == "EFFECT OF EXCHANGE RATE CHANGES ON CASH AND CASH":
                field = "effect_fx_on_cash"
            if not field:
                continue
            values = _values(stripped, columns)
            eps_field = field in {"eps", "diluted_eps", "eps_ads", "diluted_eps_ads"}
            decimals = 2 if eps_field else 1
            if any(raw != "-" and len(raw.rstrip(")").split(".")[-1]) != decimals for raw, _ in values):
                _reject("台积电原表披露精度发生变化，未沿用旧精度补写")
            value = values[columns.index((year, "TWD"))]
            item = {"raw": value[0], "value": value[1], "source_label": label,
                    "pdf_page": page_number, "source_page": f"F-{printed_page}",
                    "columns": [{"year": stamp, "currency": currency, "raw_value": raw,
                                 "unit": (f"{currency}/ADS" if field.endswith("_ads") else f"{currency}/share" if eps_field else f"million {currency}"),
                                 "role": "convenience_translation" if currency == "USD" else "reporting_currency"}
                                for (stamp, currency), (raw, _) in zip(columns, values, strict=True)]}
            previous = found[table].get(field)
            if previous and previous["value"] != item["value"]:
                _reject("台积电原表同名字段不一致，未补写三表")
            found[table][field] = previous or item
    if footers != _FOOTERS:
        _reject("台积电原始三表页集缺失或版式已变化，未补写三表")

    required = {
        "balance_sheet": {"total_assets", "total_liabilities", "total_equity", "current_assets", "noncurrent_assets", "current_liabilities", "noncurrent_liabilities", "cash"},
        "income": {"revenue", "operating_cost", "gross_profit", "operating_profit", "profit_before_tax", "income_tax", "net_profit", "net_profit_parent", "eps", "diluted_eps", "eps_ads", "diluted_eps_ads"},
        "cash_flow": {"net_operating_cash_flow", "net_investing_cash_flow", "net_financing_cash_flow", "effect_fx_on_cash", "net_change_cash", "cash_begin", "cash_end"},
    }
    for table, fields in required.items():
        if fields - found[table].keys():
            _reject("台积电原始三表缺少校验必需字段，未补写三表")
    b, i, c = ({key: item["value"] for key, item in found[table].items()} for table in _HEADINGS)
    equations = {
        "assets_liabilities_equity": ([b["total_assets"], -b["total_liabilities"], -b["total_equity"]]),
        "assets_current_noncurrent": ([b["total_assets"], -b["current_assets"], -b["noncurrent_assets"]]),
        "liabilities_current_noncurrent": ([b["total_liabilities"], -b["current_liabilities"], -b["noncurrent_liabilities"]]),
        "gross_profit": ([i["revenue"], -i["operating_cost"], -i["gross_profit"]]),
        "net_income": ([i["profit_before_tax"], -i["income_tax"], -i["net_profit"]]),
        "cash_flow_bridge": ([c["net_operating_cash_flow"], c["net_investing_cash_flow"], c["net_financing_cash_flow"], c["effect_fx_on_cash"], -c["net_change_cash"]]),
        "cash_begin_end": ([c["cash_end"], -c["cash_begin"], -c["net_change_cash"]]),
        "cash_to_balance": ([c["cash_end"], -b["cash"]]),
    }
    checks = {}
    for name, terms in equations.items():
        residual = abs(sum(terms))
        tolerance = _QUANTUM * Decimal("0.5") * len(terms)
        checks[name] = {"residual_TWD": float(residual * _MILLION), "tolerance_TWD": float(tolerance * _MILLION)}
        if residual > tolerance:
            _reject("台积电原始三表财务勾稽未通过，未补写三表")

    rows = []
    for table, fields in found.items():
        start = None if table == "balance_sheet" else f"{year}-01-01"
        row: dict[str, Any] = {
            "symbol": symbol, "cik": "1046179", "name": "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD",
            "date": period, "period_start": start, "period_end": period,
            "filing_date": filing["date"], "announcement_date": filing["date"],
            "form": "20-F", "accession": filing["accession"], "fiscal_year": year, "fiscal_period": "FY",
            "currency": "TWD", "unit": "TWD", "accounting_standard": "IFRS",
            "reporting_currency": "TWD", "usd_column_role": "convenience_translation",
            "accounting_standard_detail": "IASB IFRS", "table": table, "market": "US", "source": "sec",
            "source_url": pdf_url, "document_source_url": pdf_url, "sec_filing_url": filing["source_url"],
            "data_origin": "document_derived", "extraction_method": "issuer_20f_pdf_layout",
            "reported_unit": "million TWD", "source_precision": "0.1 million TWD", "rounding_quantum": 100000,
            "source_page": ", ".join(f"F-{value}" for value in sorted(footers[table])),
            "pdf_pages": page_numbers[table], "document_sha256": pdf_sha256,
            "original_concepts": {}, "original_units": {}, "original_values": {},
            "original_columns": {}, "field_provenance": {},
        }
        for field, item in fields.items():
            eps = field in {"eps", "diluted_eps", "eps_ads", "diluted_eps_ads"}
            unit = "TWD/ADS" if field.endswith("_ads") else "TWD/share" if eps else "million TWD"
            row[field] = float(item["value"] * (1 if eps else _MILLION))
            row["original_concepts"][field] = f"issuer_pdf:{item['source_label']}"
            row["original_units"][field] = unit
            row["original_values"][field] = item["raw"]
            row["original_columns"][field] = item["columns"]
            row["field_provenance"][field] = {
                key: item[key] for key in ("source_label", "pdf_page", "source_page")
            } | {"raw_value": item["raw"], "unit": unit, "precision": f"0.01 {unit}" if eps else "0.1 million TWD",
                 "scale": 1 if eps else 1000000, "rounding_quantum": 0.01 if eps else 100000}
        row["record_id"] = "|".join((symbol, table, filing["accession"], start or "instant", period, "TWD"))
        rows.append(row)
    return rows, {"validation": checks, "document_sha256": pdf_sha256,
                  "document_source_url": pdf_url, "extraction_method": "issuer_20f_pdf_layout",
                  "reported_unit": "million TWD", "source_precision": "0.1 million TWD"}


def parse_tsmc_pdf(payload: bytes, filing: dict[str, Any], *, pdf_url: str) -> tuple[list[dict], dict]:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    if not payload.startswith(b"%PDF-") or len(payload) > 15_000_000:
        _reject("台积电官方 PDF 格式无效或超出受控大小")
    try:
        reader = PdfReader(io.BytesIO(payload), strict=True)
        if reader.is_encrypted or not 20 <= len(reader.pages) <= 400:
            _reject("台积电官方 PDF 加密或页数异常，未补写三表")
        metadata = reader.metadata
        timestamps = [metadata.creation_date, metadata.modification_date] if metadata else []
        if (len(timestamps) != 2 or any(stamp is None or stamp.tzinfo is None
                                       or stamp.astimezone(ZoneInfo("America/New_York")).date().isoformat() != filing["date"]
                                       for stamp in timestamps)):
            _reject("台积电 PDF 创建或修改日期与同份 SEC 年度备案未匹配，未补写三表")
        pages = []
        total_content = 0
        seen_statements = False
        for index, page in enumerate(reader.pages):
            contents = page.get_contents()
            size = len(contents.get_data()) if contents else 0
            total_content += size
            if size > 4_000_000 or total_content > 60_000_000:
                _reject("台积电官方 PDF 内容流超出受控解析大小")
            plain = page.extract_text()
            compact = re.sub(r"\s+", " ", plain)
            printed = re.search(r"F\s*-\s*(\d+)\s*$", plain)
            statement = (printed and int(printed.group(1)) in {4, 5, 6, 7, 10, 11, 12}
                         and _ISSUER in compact.casefold()
                         and any(heading in compact for heading in _HEADINGS.values()))
            if statement:
                pages.append((index + 1, page.extract_text(extraction_mode="layout")))
                seen_statements = True
            # The audit signature can fall on the page following its heading.
            elif (index < 3 or "REPORT OF INDEPENDENT REGISTERED PUBLIC ACCOUNTING FIRM" in plain
                  or re.search(r"F\s*-\s*3\s*$", plain)):
                pages.append((index + 1, plain))
            if seen_statements and "NOTES TO CONSOLIDATED FINANCIAL STATEMENTS" in compact:
                break
    except (PyPdfError, ValueError, KeyError, TypeError, OSError):
        raise SourceError("sec", "document_validation", "台积电官方 PDF 未通过可重复解析校验，未补写三表") from None
    rows, verification = normalize_tsmc_pages(pages, filing, pdf_url=pdf_url, pdf_sha256=hashlib.sha256(payload).hexdigest())
    verification["document_created_at"] = timestamps[0].isoformat()
    verification["document_modified_at"] = timestamps[1].isoformat()
    return rows, verification
