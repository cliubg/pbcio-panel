"""SEC EDGAR filing catalog and normalized US GAAP/IFRS financial statements."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any

from .base import FetchResult, ResearchProvider, SourceError
from .sec_bulk import SecBulkArchive
from .sec_pdf import ISSUER_PAGE, discover_tsmc_pdf, parse_tsmc_pdf

_PAUSE_BATCH = {"network", "permission", "rate_limit", "timeout", "archive_configuration", "archive_invalid"}

# Preference order is explicit because issuers use different valid XBRL concepts.
FINANCIAL_FIELDS = {
    "us-gaap": {
        "income": {
            "revenue": [
                "RevenuesNetOfInterestExpense",
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax",
                "Revenues", "SalesRevenueNet",
            ],
            "operating_cost": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
            "gross_profit": ["GrossProfit"],
            "operating_profit": ["OperatingIncomeLoss"],
            "net_profit": ["NetIncomeLoss", "ProfitLoss"],
            "net_profit_parent": ["NetIncomeLossAvailableToCommonStockholdersBasic", "NetIncomeLoss"],
            "selling_expense": ["SellingGeneralAndAdministrativeExpense"],
            "research_expense": ["ResearchAndDevelopmentExpense"],
            "income_tax": ["IncomeTaxExpenseBenefit"],
            "eps": ["EarningsPerShareBasic"],
            "diluted_eps": ["EarningsPerShareDiluted"],
            "net_interest_income": ["InterestIncomeExpenseNet"],
            "gross_interest_income": ["InterestAndDividendIncomeOperating"],
        },
        "balance_sheet": {
            "total_assets": ["Assets"],
            "total_liabilities": ["Liabilities"],
            "total_equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
            "current_assets": ["AssetsCurrent"],
            "current_liabilities": ["LiabilitiesCurrent"],
            "cash": ["CashAndCashEquivalentsAtCarryingValue"],
            "inventories": ["InventoryNet"],
            "long_term_debt": ["LongTermDebtNoncurrent", "LongTermDebt"],
            "short_term_debt": ["ShortTermBorrowings"],
        },
        "cash_flow": {
            "net_operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
            "net_investing_cash_flow": ["NetCashProvidedByUsedInInvestingActivities"],
            "net_financing_cash_flow": ["NetCashProvidedByUsedInFinancingActivities"],
            "capital_expenditure": [
                "PaymentsToAcquirePropertyPlantAndEquipment",
                "PaymentsToAcquireProductiveAssets",
            ],
        },
        "shares": {
            "total_shares": ["CommonStockSharesOutstanding"],
        },
    },
    "ifrs-full": {
        "income": {
            "revenue": ["Revenue"],
            "operating_cost": ["CostOfSales"],
            "gross_profit": ["GrossProfit"],
            "operating_profit": ["ProfitLossFromOperatingActivities"],
            "net_profit": ["ProfitLoss"],
            "net_profit_parent": ["ProfitLossAttributableToOwnersOfParent"],
            "income_tax": ["IncomeTaxExpenseContinuingOperations"],
            "eps": ["BasicEarningsLossPerShare"],
            "diluted_eps": ["DilutedEarningsLossPerShare"],
        },
        "balance_sheet": {
            "total_assets": ["Assets"],
            "total_liabilities": ["Liabilities"],
            "total_equity": ["Equity", "EquityAttributableToOwnersOfParent"],
            "current_assets": ["CurrentAssets"],
            "current_liabilities": ["CurrentLiabilities"],
            "cash": ["CashAndCashEquivalents"],
            "inventories": ["Inventories"],
        },
        "cash_flow": {
            "net_operating_cash_flow": ["CashFlowsFromUsedInOperatingActivities"],
            "net_investing_cash_flow": ["CashFlowsFromUsedInInvestingActivities"],
            "net_financing_cash_flow": ["CashFlowsFromUsedInFinancingActivities"],
            "capital_expenditure": ["PurchaseOfPropertyPlantAndEquipment"],
        },
        "shares": {
            "total_shares": ["NumberOfSharesOutstanding"],
        },
    },
}
FORMS = {"10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A", "6-K"}


def normalize_companyfacts(
    data: dict[str, Any], symbol: str, *, as_of: str | None = None,
) -> list[dict[str, Any]]:
    """Keep every filing and accounting period; later comparison facts do not overwrite history."""
    output = []
    cik = str(data.get("cik") or "").lstrip("0")
    facts = data.get("facts", {})
    for taxonomy, tables in FINANCIAL_FIELDS.items():
        concepts = facts.get(taxonomy, {})
        if not concepts:
            continue
        for table, fields in tables.items():
            grouped: dict[tuple, dict[str, Any]] = {}
            used_ranks: dict[tuple, dict[str, int]] = defaultdict(dict)
            for field_name, tags in fields.items():
                tag_sources = [(taxonomy, tag, rank) for rank, tag in enumerate(tags)]
                if table == "shares":
                    tag_sources.append(("dei", "EntityCommonStockSharesOutstanding", -1))
                for fact_taxonomy, tag, rank in tag_sources:
                    fact = facts.get(fact_taxonomy, {}).get(tag, {})
                    for unit, observations in fact.get("units", {}).items():
                        currency = unit.split("/")[0] if unit != "shares" else None
                        for item in observations:
                            form = item.get("form")
                            filed = item.get("filed")
                            end = item.get("end")
                            if form not in FORMS or not end or not filed:
                                continue
                            if as_of and filed > as_of:
                                continue
                            accession = str(item.get("accn") or "")
                            start = item.get("start")
                            identity = (accession, start, end, currency)
                            existing_rank = used_ranks[identity].get(field_name)
                            if existing_rank is not None and existing_rank <= rank:
                                continue
                            row = grouped.setdefault(identity, {
                                "symbol": symbol, "cik": cik,
                                "name": data.get("entityName"),
                                "date": end, "period_start": start, "period_end": end,
                                "filing_date": filed, "announcement_date": filed,
                                "form": form, "accession": accession,
                                "fiscal_year": item.get("fy"), "fiscal_period": item.get("fp"),
                                "currency": currency, "unit": "shares" if table == "shares" else currency,
                                "accounting_standard": "US GAAP" if taxonomy == "us-gaap" else "IFRS",
                                "table": table, "market": "US", "source": "sec",
                                "source_url": (
                                    f"https://www.sec.gov/Archives/edgar/data/{cik}/"
                                    f"{accession.replace('-', '')}/"
                                ),
                                "original_concepts": {},
                                "original_units": {},
                            })
                            row[field_name] = item.get("val")
                            row["original_concepts"][field_name] = f"{fact_taxonomy}:{tag}"
                            row["original_units"][field_name] = unit
                            used_ranks[identity][field_name] = rank
            for (accession, start, end, currency), row in grouped.items():
                row["record_id"] = "|".join((
                    symbol, table, accession, str(start or "instant"), end, str(currency or "shares"),
                ))
                output.append(row)
    return sorted(output, key=lambda row: (
        row["period_end"], row["filing_date"], row["table"], row.get("period_start") or "",
    ))


def financial_statement_coverage(
    rows: list[dict[str, Any]], submissions: dict[str, Any], *, as_of: str | None = None,
) -> dict[str, Any]:
    """Share counts and EPS alone cannot establish three-statement coverage.

    Coverage describes the full CompanyFacts response at ``as_of``, before the
    caller's table/date view filters. A common period requires the same filing
    and currency; historical comparable facts retain their original accessions.
    """
    anchors = {
        "income": ("revenue", "net_profit"),
        "balance_sheet": ("total_assets", "total_liabilities"),
        "cash_flow": ("net_operating_cash_flow",),
    }
    available = {
        table: {(row["period_end"], row.get("currency"), row.get("accession")) for row in rows
                if row.get("table") == table and row.get("currency")
                and any(row.get(field) is not None for field in fields)}
        for table, fields in anchors.items()
    }
    common = set.intersection(*available.values())
    metadata = {
        "structured_through": max((period for period, _, _ in common), default=None),
        "structured_table_periods": {
            table: max((period for period, _, _ in periods), default=None)
            for table, periods in available.items()
        },
        "coverage_scope": "full_companyfacts_as_of",
        "latest_annual_filing_period": None,
        "latest_annual_filing_date": None,
        "latest_annual_filing_url": None,
        "financial_gap": None,
    }
    recent = submissions.get("filings", {}).get("recent", {})
    annual = []
    for index, form in enumerate(recent.get("form") or []):
        if form not in {"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"}:
            continue
        filed = recent["filingDate"][index]
        period = recent["reportDate"][index]
        if period and (not as_of or filed <= as_of):
            annual.append((period, filed, index))
    if annual:
        period, filed, index = max(annual)
        accession = recent["accessionNumber"][index].replace("-", "")
        cik = str(submissions.get("cik") or "").lstrip("0")
        primary = (recent.get("primaryDocument") or [""] * len(recent["form"]))[index]
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{primary}"
        metadata.update(latest_annual_filing_period=period, latest_annual_filing_date=filed,
                        latest_annual_filing_url=url)
        missing = [table for table, periods in available.items()
                   if not any(stamp == period for stamp, _, _ in periods)]
        if missing or not any(stamp == period for stamp, _, _ in common):
            metadata["financial_gap"] = {
                "period_end": period, "missing_tables": missing,
                "reason": ("companyfacts_missing_standard_statements" if missing
                           else "companyfacts_incompatible_statement_groups"),
                "message": ("最新年度备案已发布，SEC CompanyFacts 尚无该年度完整标准三表；原始 XBRL 尚待解析。"
                            if missing else "该年度三表尚未匹配到同一备案和币种，保留原字段并等待核验。"),
                "source_url": url,
            }
    return metadata


class SecProvider(ResearchProvider):
    name = "sec"
    datasets = ("catalog", "company_profiles", "financials", "filings")
    minimum_interval = 0.2
    http_backend = "urllib"

    def __init__(self, config: dict[str, Any] | None = None, **kwargs: Any) -> None:
        super().__init__(config, **kwargs)
        self._issuers: list[dict[str, Any]] | None = None
        self._submissions: dict[str, dict[str, Any]] = {}
        self._mapping_source = "https://www.sec.gov/files/company_tickers_exchange.json"
        self._mapping_status = "official"
        directory = str(self.config.get("bulk_archive_dir") or "").strip()
        self._bulk_archive = SecBulkArchive(directory) if directory else None

    def request(self, method: str, url: str, **kwargs: Any):
        if self._bulk_archive is not None:
            raise SourceError(self.name, "archive_configuration", "当前 SEC 连接为本地归档，请在卡片切换到在线连接后取数")
        return super().request(method, url, **kwargs)

    def get_json(self, url: str, **kwargs: Any) -> Any:
        headers = {"Accept": "application/json", **kwargs.pop("headers", {})}
        return super().get_json(url, headers=headers, **kwargs)

    def _catalog(self) -> list[dict[str, Any]]:
        if self._issuers is not None:
            return self._issuers
        url = "https://www.sec.gov/files/company_tickers_exchange.json"
        try:
            if self._bulk_archive is not None:
                data = self._bulk_archive.ticker_directory()
                self._mapping_status = "local_archive_requires_issuer_verification"
            else:
                data = self.get_json(url)
        except SourceError as exc:
            if self._bulk_archive is not None or exc.category == "rate_limit" or not self.config.get("allow_identifier_mirror", True):
                raise
            # This archived snapshot is a locator only. Each current ticker is
            # verified against the official issuer submission before use.
            mirror = (
                "https://raw.githubusercontent.com/jadchaar/sec-cik-mapper/"
                "master/mappings/stocks/"
            )
            identifiers = self.get_json(mirror + "ticker_to_cik.json")
            names = self.get_json(mirror + "ticker_to_company_name.json")
            exchanges = self.get_json(mirror + "ticker_to_exchange.json")
            data = {
                "fields": ["cik", "name", "ticker", "exchange"],
                "data": [[cik, names.get(ticker, ticker), ticker, exchanges.get(ticker)]
                         for ticker, cik in identifiers.items()],
            }
            self._mapping_source = mirror
            self._mapping_status = "archived_locator_requires_official_verification"
        fields = data.get("fields") or []
        rows = []
        for values in data.get("data") or []:
            raw = dict(zip(fields, values, strict=True))
            symbol = raw.get("ticker")
            if not symbol:
                continue
            if str(raw.get("exchange") or "").upper() in ("OTC", "OTC MARKETS"):
                continue
            rows.append({
                "symbol": f"{symbol}.US", "native_symbol": symbol,
                "name": raw.get("name"), "cik": str(raw.get("cik")).zfill(10),
                "exchange": raw.get("exchange"), "market": "US",
                "asset_type": "stock", "currency": "USD", "source": "sec",
                "cik_mapping_source": self._mapping_source,
                "identifier_status": self._mapping_status,
                "catalog_role": "issuer_reference",
            })
        self._issuers = rows
        return rows

    def _cik(self, params: dict[str, Any]) -> str:
        cik = str(params.get("cik") or "")
        symbol = str(params.get("symbol") or "").removesuffix(".US")
        if not cik:
            configured = self.config.get("cik_map") or {}
            cik = str(configured.get(symbol) or "")
            if not cik:
                hint = str((self.config.get("cik_hints") or {}).get(symbol.replace("-", ".").upper()) or "")
                if hint.isdigit():
                    try:
                        candidate = self._submission(hint.zfill(10))
                    except SourceError as exc:
                        if exc.category in _PAUSE_BATCH:
                            raise
                        candidate = {}
                    current = {str(item).replace("-", ".").upper() for item in candidate.get("tickers") or []}
                    if symbol.replace("-", ".").upper() in current:
                        return hint.zfill(10)
                try:
                    catalog = self._catalog()
                except SourceError as exc:
                    if self._bulk_archive is not None or exc.category == "rate_limit":
                        raise
                    catalog = []
                lookup = {row["native_symbol"].replace("-", "."): row["cik"] for row in catalog}
                cik = lookup.get(symbol.replace("-", "."), "")
            if not cik:
                if self._bulk_archive is not None:
                    raise SourceError(self.name, "not_found", "该证券在本机 SEC 归档中尚未匹配到发行人")
                cik = self._search_cik(symbol)
        if not cik.isdigit():
            raise SourceError(self.name, "not_found", "该证券尚未匹配到 SEC 发行人代码")
        if symbol:
            issuer = self._submission(cik.zfill(10))
            current = {str(item).replace("-", ".").upper() for item in issuer.get("tickers") or []}
            if symbol.replace("-", ".").upper() not in current:
                raise SourceError(self.name, "identity", "证券代码与 SEC 当前发行人记录不一致")
        return cik.zfill(10)

    def _search_cik(self, symbol: str) -> str:
        data = self.get_json("https://efts.sec.gov/LATEST/search-index", params={
            "entityName": symbol, "dateRange": "all", "from": 0, "size": 100,
        })
        requested = symbol.replace("-", ".").upper()
        for hit in data.get("hits", {}).get("hits", []):
            for label in hit.get("_source", {}).get("display_names") or []:
                groups = re.findall(r"\(([^()]*)\)", str(label).replace("-", "."))
                tickers = {item.strip().upper() for group in groups for item in group.split(",")}
                match = re.search(r"CIK\s+(\d{10})", str(label))
                if requested in tickers and match:
                    return match.group(1)
        return ""

    def _edgar_document(self, path: str, label: str) -> dict[str, Any]:
        try:
            document = self._bulk_archive.document(path) if self._bulk_archive is not None else self.get_json(f"https://data.sec.gov/{path}")
            if not isinstance(document, dict):
                raise SourceError(self.name, "invalid_data", "返回格式不正确")
        except SourceError as exc:
            raise SourceError(self.name, exc.category, f"{label}读取失败，{exc}", retry_after=exc.retry_after,
                              details={**(exc.details or {}), "access_stage": label}) from None
        return document

    def _submission(self, cik: str) -> dict[str, Any]:
        if cik not in self._submissions:
            self._submissions[cik] = self._edgar_document(f"submissions/CIK{cik}.json", "发行人档案")
        return self._submissions[cik]

    def _has_recent_financial_filing(self, cik: str, start: str, end: str) -> bool:
        filings = self._submission(cik).get("filings")
        recent = filings.get("recent") if isinstance(filings, dict) else None
        if not isinstance(recent, dict):
            raise SourceError(self.name, "invalid_data", "发行人档案缺少近期申报清单")
        forms, dates = recent.get("form"), recent.get("filingDate")
        if (not isinstance(forms, list) or not isinstance(dates, list) or len(forms) != len(dates)
                or any(not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) for day in dates)):
            raise SourceError(self.name, "invalid_data", "发行人档案缺少可核验的近期申报日期")
        return any(form in FORMS and start <= filed <= end for form, filed in zip(forms, dates, strict=True))

    def _fetch_batch(self, dataset: str, params: dict[str, Any]) -> FetchResult:
        symbols = params.pop("symbols")
        if (not isinstance(symbols, list) or not 1 <= len(symbols) <= 25
                or any(not isinstance(symbol, str) or not symbol.strip() or len(symbol) > 80 for symbol in symbols)):
            raise SourceError(self.name, "input", "SEC 每批请选择一至二十五个代码")
        symbols = list(dict.fromkeys(symbols))
        if params.get("cik") and len(symbols) != 1:
            raise SourceError(self.name, "input", "指定发行人 CIK 时每次只查询一个代码")

        rows, failures = [], []
        entity_metadata = {}
        deferred = []
        unchanged = []
        filing_window = None
        for index, symbol in enumerate(symbols):
            try:
                selected = self.fetch(dataset, {**params, "symbol": symbol})
            except SourceError as exc:
                failure = {"symbol": symbol, "category": exc.category}
                if stage := (exc.details or {}).get("access_stage"):
                    failure["access_stage"] = stage
                failures.append(failure)
                if exc.category in _PAUSE_BATCH:
                    deferred = symbols[index + 1:]
                    if not rows:
                        raise SourceError(self.name, exc.category, str(exc), retry_after=exc.retry_after,
                                          details={"failed_symbols": failures, "deferred_symbols": deferred}) from None
                    break
                continue
            filing_window = selected.metadata.get("filing_window") or filing_window
            if not selected.rows:
                if selected.metadata.get("no_new_filings"):
                    unchanged.append(symbol)
                else:
                    failures.append({"symbol": symbol, "category": "empty"})
                continue
            rows.extend(selected.rows)
            entity_metadata[symbol] = selected.metadata
        result = self.result(
            rows, failed_symbols=failures, deferred_symbols=deferred, partial=bool(failures) or any(
                metadata.get("partial") for metadata in entity_metadata.values()
            ), count_basis={"company_profiles": "official_ticker_verified_issuer_profiles",
                            "financials": "statement_period_and_accession", "filings": "filing"}[dataset],
        )
        if filing_window:
            result.metadata.update(filing_window=filing_window, unchanged_symbols=unchanged,
                                   no_new_filings=len(unchanged) == len(symbols))
        result.entity_metadata = entity_metadata
        return result

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        archive = self._bulk_archive
        if archive is None:
            return self._fetch(dataset, params)
        if archive.active:
            return self._describe_archive(self._fetch(dataset, params))
        with archive:
            self._issuers = None
            self._submissions.clear()
            result = self._describe_archive(self._fetch(dataset, params))
            archive.verify_unchanged()
            return result

    def _describe_archive(self, result: FetchResult) -> FetchResult:
        result.metadata["source_transport"] = "sec_local_bulk"
        cik = str(result.metadata.get("cik") or "").zfill(10)
        issuer = self._submissions.get(cik)
        if issuer is not None:
            recent = issuer.get("filings", {}).get("recent", {})
            observed = [(stamp, form) for form, stamp in zip(recent.get("form") or [], recent.get("filingDate") or [], strict=False)
                        if isinstance(form, str) and form and isinstance(stamp, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp)]
            latest_date, latest_form = max(observed, default=(None, None))
            result.metadata.update(archive_latest_filing_date=latest_date, archive_latest_filing_form=latest_form)
            if self._bulk_archive:
                for role, filename in (("submission", f"submissions/CIK{cik}.json"),
                                       ("companyfacts", f"api/xbrl/companyfacts/CIK{cik}.json")):
                    if digest := self._bulk_archive.digests.get(filename):
                        result.metadata[f"{role}_sha256"] = digest
        return result

    def _match_archive_filings(self, rows: list[dict[str, Any]], symbol: str, cik: str, as_of: str | None) -> list[dict]:
        if not rows:
            return []
        params = {"symbol": symbol, "cik": cik, "forms": sorted(FORMS), "as_of": as_of,
                  "start_date": min(row["filing_date"] for row in rows)}
        indexed = self._fetch("filings", params).rows
        known = {filing["accession"]: (filing["form"], filing["date"]) for filing in indexed}
        if any(row["accession"] not in known for row in rows):
            try:
                history = self._fetch("filings", {**params, "include_history": True}).rows
            except SourceError as exc:
                if exc.category != "archive_missing_issuer":
                    raise
            else:
                known.update({filing["accession"]: (filing["form"], filing["date"]) for filing in history})
        return [row for row in rows if known.get(row["accession"]) == (row["form"], row["filing_date"])]

    def _fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = dict(params or {})
        if dataset in {"company_profiles", "financials", "filings"} and "symbols" in params:
            return self._fetch_batch(dataset, params)
        if dataset == "catalog":
            rows = self._catalog()
            if params.get("symbols"):
                symbols = set(params["symbols"])
                rows = [row for row in rows if row["symbol"] in symbols]
            return self.result(
                rows, count_basis="ticker_to_issuer", catalog_role="issuer_reference",
                mapping_source=self._mapping_source, mapping_status=self._mapping_status,
            )
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", "SEC 未声明该数据集")
        cik = self._cik(params)
        symbol = str(params.get("symbol") or f"CIK{cik}.US")
        if dataset == "company_profiles":
            profile = self._submission(cik)
            return self.result([{
                "symbol": symbol, "cik": cik, "name": profile.get("name"),
                "sic": profile.get("sic"), "industry": profile.get("sicDescription"),
                "entity_type": profile.get("entityType"),
                "tickers": profile.get("tickers"), "exchanges": profile.get("exchanges"),
                "fiscal_year_end": profile.get("fiscalYearEnd"), "market": "US",
                "observed_at": datetime.now(UTC).isoformat(),
                "source_url": f"https://data.sec.gov/submissions/CIK{cik}.json",
                "record_id": f"{symbol}|profile|{cik}",
            }], cik=cik, identifier_verified=True)
        if dataset == "financials":
            filing_window = None
            if params.get("filed_since"):
                try:
                    filed_since = date.fromisoformat(str(params["filed_since"])).isoformat()
                    filed_through = date.fromisoformat(str(params.get("as_of") or datetime.now(UTC).date())).isoformat()
                except ValueError:
                    raise SourceError(self.name, "input", "财报申报区间须使用有效日期") from None
                if filed_since > filed_through:
                    raise SourceError(self.name, "input", "财报申报区间的起止日期无效")
                filing_window = {"start_date": filed_since, "end_date": filed_through}
                if not self._has_recent_financial_filing(cik, filed_since, filed_through):
                    return self.result([], cik=cik, no_new_filings=True, filing_window=filing_window)
                params["as_of"] = filed_through
            data = self._edgar_document(f"api/xbrl/companyfacts/CIK{cik}.json", "结构化财务数据")
            if str(data.get("cik") or "").lstrip("0") != cik.lstrip("0"):
                raise SourceError(self.name, "identity", "SEC 财务响应与请求发行人不一致")
            rows = normalize_companyfacts(data, symbol, as_of=params.get("as_of"))
            unmatched = 0
            if self._bulk_archive is not None:
                matched = self._match_archive_filings(rows, symbol, cik, params.get("as_of"))
                unmatched = len(rows) - len(matched)
                rows = matched
            coverage = financial_statement_coverage(rows, self._submission(cik), as_of=params.get("as_of"))
            if self._bulk_archive is not None:
                coverage.update(coverage_scope="local_companyfacts_checked_against_submissions", archive_unmatched_financial_rows=unmatched)
                if unmatched:
                    coverage.update(partial=True, failed_symbols=[{
                        "symbol": symbol, "category": "archive_identity", "message": "部分归档财务事实未匹配到同日同表单申报",
                    }])
            if cik == "0001046179" and coverage["financial_gap"]:
                original_coverage = coverage["structured_through"]
                fallback = {"status": "disabled"}
                if self._bulk_archive is None and self.config.get("issuer_pdf_fallback", False):
                    try:
                        if coverage["latest_annual_filing_period"] != "2025-12-31":
                            raise SourceError(self.name, "document_maintenance", "该年度台积电 PDF 模板尚未验收，需人工核对与维护；保留 API 三表")
                        filings = self.fetch("filings", {
                            "symbol": symbol, "cik": cik, "forms": ["20-F"], "as_of": params.get("as_of"),
                        }).rows
                        annual = next((filing for filing in filings if (
                            filing["period_end"] == coverage["latest_annual_filing_period"]
                            and filing["date"] == coverage["latest_annual_filing_date"]
                        )), None)
                        if annual is None:
                            raise SourceError(self.name, "document_validation", "未匹配到同份台积电年度 20-F 备案，未补写三表")
                        html = self.request("GET", ISSUER_PAGE).text
                        pdf_url = discover_tsmc_pdf(html, int(annual["period_end"][:4]))
                        payload = self.request("GET", pdf_url).content
                        supplements, verification = parse_tsmc_pdf(payload, annual, pdf_url=pdf_url)
                        missing = set(coverage["financial_gap"]["missing_tables"])
                        added = []
                        for supplement in supplements:
                            if supplement["table"] not in missing:
                                continue
                            existing = next((row for row in rows if row["record_id"] == supplement["record_id"]), None)
                            if existing:
                                # Do not replace precise XBRL facts with rounded PDF values.
                                raise SourceError(self.name, "document_validation", "同份备案已有精确字段，未以 PDF 舍入值覆盖，等待逐字段核验")
                            added.append(supplement)
                        if not added:
                            raise SourceError(self.name, "document_validation", "原三表存在未核对的备案分组，未以 PDF 覆写")
                        rows.extend(added)
                        coverage = financial_statement_coverage(rows, self._submission(cik), as_of=params.get("as_of"))
                        coverage["coverage_scope"] = "companyfacts_with_verified_issuer_document_as_of"
                        fallback = {"status": "succeeded", "rows_added": len(added), **verification}
                    except SourceError as exc:
                        fallback = {"status": "failed", "error_category": exc.category, "message": str(exc)[:300]}
                coverage.update(companyfacts_structured_through=original_coverage, document_fallback=fallback)
                if fallback.get("status") == "failed":
                    coverage["partial"] = True
            if params.get("table"):
                rows = [row for row in rows if row["table"] == params["table"]]
            rows = [row for row in rows if (
                (not params.get("start_date") or row["period_end"] >= params["start_date"])
                and (not params.get("end_date") or row["period_end"] <= params["end_date"])
            )]
            if filing_window:
                rows = [row for row in rows if row["filing_date"] >= filing_window["start_date"]]
                if not rows:
                    raise SourceError(self.name, "pending_financial_facts", "区间内已发现申报，暂无符合范围的标准财务字段",
                                      details={"filing_window": filing_window})
                coverage["filing_window"] = filing_window
            return self.result(
                rows, cik=cik, count_basis="statement_period_and_accession",
                newest_filing=max((row["filing_date"] for row in rows), default=None),
                **coverage,
            )
        data = self._submission(cik)
        recent = data.get("filings", {}).get("recent", {})
        pages = [recent]
        if params.get("include_history", False):
            for entry in data.get("filings", {}).get("files", [])[:30]:
                filename = str(entry.get("name") or "")
                if not filename or "/" in filename or ".." in filename:
                    continue
                if params.get("start_date") and entry.get("filingTo", "") < params["start_date"]:
                    continue
                pages.append(self._edgar_document(f"submissions/{filename}", "历史申报目录"))
        rows = []
        requested_forms = set(params.get("forms") or FORMS | {"8-K"})
        for page in pages:
            length = len(page.get("accessionNumber") or [])
            for index in range(length):
                form = page["form"][index]
                filed = page["filingDate"][index]
                if form not in requested_forms:
                    continue
                if params.get("as_of") and filed > params["as_of"]:
                    continue
                if params.get("start_date") and filed < params["start_date"]:
                    continue
                if params.get("end_date") and filed > params["end_date"]:
                    continue
                accession = page["accessionNumber"][index]
                primary = page.get("primaryDocument", [""] * length)[index]
                rows.append({
                    "symbol": symbol, "cik": cik.lstrip("0"), "date": filed,
                    "announcement_date": filed, "period_end": page["reportDate"][index] or None,
                    "form": form, "accession": accession, "primary_document": primary,
                    "record_id": accession, "name": data.get("name"), "market": "US",
                    "source_url": (
                        f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
                        f"{accession.replace('-', '')}/{primary}"
                    ),
                })
        unique = {row["record_id"]: row for row in rows}
        return self.result(
            sorted(unique.values(), key=lambda row: row["date"], reverse=True),
            cik=cik, count_basis="filing",
        )
