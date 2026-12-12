"""Tushare research adapters with pagination, units and explicit publication dates."""

from __future__ import annotations

from datetime import date
from typing import Any

from .base import (
    FetchResult,
    ResearchProvider,
    SourceError,
    fund_operation_type,
    iso_date,
    numeric,
    resolve_secret,
)


def _request_params(params: dict[str, Any]) -> dict[str, Any]:
    values = {}
    mapping = {
        "symbol": "ts_code", "date": "trade_date", "start_date": "start_date",
        "end_date": "end_date", "exchange": "exchange", "period": "period",
        "name": "name", "ann_date": "ann_date", "level": "level",
        "ex_date": "ex_date", "pay_date": "pay_date",
        "src": "src", "market": "market", "status": "status",
        "fut_type": "fut_type", "fut_code": "fut_code",
        "curve_type": "curve_type", "curve_term": "curve_term",
    }
    for key, target in mapping.items():
        value = params.get(key)
        if value is not None and value != "":
            if key.endswith("date") or key == "date":
                value = str(value).replace("-", "")
            values[target] = value
    if params.get("symbols"):
        values["ts_code"] = ",".join(str(item) for item in params["symbols"])
    return values


def normalize_fund(row: dict[str, Any], *, as_of: str | None = None) -> dict[str, Any]:
    code = str(row.get("ts_code") or "")
    cutoff = as_of or date.today().isoformat()
    inception = iso_date(row.get("found_date"))
    reported_type = row.get("source_reported_type", row.get("type"))
    operation = fund_operation_type(reported_type)
    return {
        **row,
        "symbol": code,
        "native_symbol": code,
        "market": "CN",
        "fund_market": row.get("market"), "source_market": row.get("market"),
        "asset_type": "fund",
        "currency": row.get("currency"),
        "currency_basis": "source_field" if row.get("currency") else "not_reported",
        "type": row.get("fund_type"),
        "manager_company": row.get("management"),
        "source_reported_type": reported_type,
        "operation_type": operation,
        "operation_type_basis": "Tushare fund_basic type field" if operation else None,
        "investment_type": row.get("invest_type"),
        "investment_channel": "QDII" if row.get("fund_type") == "QDII" else None,
        "investment_channel_basis": "Tushare fund_type field" if row.get("fund_type") == "QDII" else None,
        "custodian": row.get("custodian"),
        "inception_date": inception,
        "listed_date": iso_date(row.get("list_date")),
        "date": iso_date(row.get("found_date")),
        "source": "tushare",
        "temporal_status": "future_inception_unverified" if inception and inception > cutoff else "effective_or_historical",
        "temporal_as_of": cutoff, "source_reported_status": row.get("status"),
    }


def _fund_snapshot(params: dict[str, Any], markets: list[str] | None = None) -> dict:
    if any(params.get(key) is not None for key in ("limit", "offset")) or any(params.get(key) for key in ("symbols", "name", "q", "date", "start_date", "end_date", "ann_date", "as_of")):
        return {}
    if params.get("symbol"):
        return {"snapshot_scope": {"symbol": str(params["symbol"])}}
    scope = {}
    if markets is not None:
        scope["source_reported_status"] = str(params.get("status") or "L")
        if len(markets) == 1:
            scope["fund_market"] = markets[0]
    return {"snapshot_scope": scope}


def normalize_daily(
    row: dict[str, Any], *, asset_type: str = "stock", api_name: str = "daily",
) -> dict[str, Any]:
    if api_name == "sw_daily":
        volume_multiple, amount_multiple = 10_000, 10_000
    elif asset_type == "future":
        volume_multiple, amount_multiple = 1, 10_000
    else:
        volume_multiple, amount_multiple = 100, 1_000
    volume = numeric(row.get("vol"))
    amount = numeric(row.get("amount"))
    return {
        **row,
        "symbol": str(row.get("ts_code") or ""),
        "date": iso_date(row.get("trade_date")),
        "market": "CN",
        "asset_type": asset_type,
        "currency": "CNY",
        **{key: numeric(row.get(key)) for key in ("open", "high", "low", "close")},
        "volume": volume * volume_multiple if volume is not None else None,
        "amount": amount * amount_multiple if amount is not None else None,
        "volume_unit": "contracts" if asset_type == "future" else "shares",
        "amount_unit": "CNY",
        "price_basis": "raw",
        "source": "tushare",
    }


# CMD-DATA-01: 金银现货买入报价目录身份。报价口径是 FXCM 报告的 bid 现货，
# 不是 LBMA 定盘价，也不是期货结算价；单位按 XAU/XAG 的美元每盎司惯例登记。
FX_SPOT_SERIES = {
    "XAUUSD.FXCM": {"name": "黄金现货买入报价", "unit": "USD/oz"},
    "XAGUSD.FXCM": {"name": "白银现货买入报价", "unit": "USD/oz"},
}


class TushareProvider(ResearchProvider):
    name = "tushare"
    minimum_interval = 0.35
    datasets = (
        "catalog", "daily", "fund_profiles", "fund_managers", "fund_nav",
        "fund_dividends", "fund_holdings", "fund_assets", "adj_factor",
        "futures_contracts", "futures_daily", "price_limits", "yield_curve", "series",
        "etf_profiles",
    )

    def call(
        self,
        api_name: str,
        params: dict[str, Any],
        *,
        fields: str = "",
        page_size: int = 2_000,
        offset: int = 0,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        token = resolve_secret(self.config, "token")
        if not token:
            raise SourceError(self.name, "credential", "请配置已有 Tushare Token 或密钥引用")
        rows: list[dict[str, Any]] = []
        endpoint = str(self.config.get("endpoint") or "https://api.tushare.pro").rstrip("/")
        max_pages = min(500, max(1, int(self.config.get("max_pages", 150))))
        previous_page: tuple | None = None
        for _ in range(max_pages):
            count = page_size if limit is None else min(page_size, limit - len(rows))
            if count <= 0:
                return rows
            body = {
                "api_name": api_name, "token": token,
                "params": {**params, "limit": count, "offset": offset},
                "fields": fields,
            }
            response = self.request("POST", endpoint, json=body)
            try:
                payload = response.json()
            except ValueError as exc:
                raise SourceError(self.name, "invalid_data", "Tushare 返回格式不正确") from exc
            code = payload.get("code")
            if code != 0:
                message = str(payload.get("msg") or "")
                category = "permission"
                if "每分钟" in message or "频" in message:
                    category = "rate_limit"
                raise SourceError(
                    self.name, category, f"Tushare {api_name} 未获可用数据（代码 {code}）",
                )
            data = payload.get("data") or {}
            columns = data.get("fields") or []
            items = data.get("items") or []
            if not isinstance(columns, list) or not isinstance(items, list):
                raise SourceError(self.name, "invalid_data", "Tushare 表格结构无效")
            page = [dict(zip(columns, item, strict=True)) for item in items]
            fingerprint = tuple(str(item) for item in items)
            if page and fingerprint == previous_page:
                raise SourceError(self.name, "pagination", "Tushare 分页重复，保留已完成检查点后重试")
            previous_page = fingerprint
            rows.extend(page)
            if len(page) < count:
                return rows
            offset += len(page)
            if limit is not None and len(rows) >= limit:
                return rows
        raise SourceError(self.name, "pagination", "Tushare 达到有界分页限制，请缩小日期区间")

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = dict(params or {})
        if dataset in ("daily", "futures_daily") and params.get("symbols"):
            symbols = params.pop("symbols")
            if not isinstance(symbols, list) or len(symbols) > 25:
                raise SourceError(self.name, "input", "Tushare 日线每批最多二十五个明确代码")
            rows, failures = [], []
            for symbol in dict.fromkeys(str(value) for value in symbols):
                try:
                    fetched = self.fetch(dataset, {**params, "symbol": symbol})
                    rows.extend(fetched.rows)
                    if not fetched.rows:
                        failures.append({"symbol": symbol, "category": "empty"})
                except SourceError as error:
                    failures.append({"symbol": symbol, "category": error.category})
            return self.result(rows, failed_symbols=failures, partial=bool(failures),
                               batch_mode="bounded_single_security_requests")
        values = _request_params(params)
        limit = int(params["limit"]) if params.get("limit") is not None else None
        offset = max(0, int(params.get("offset", 0)))
        if dataset == "fund_profiles":
            rows = []
            markets = [params["market"]] if params.get("market") in ("E", "O") else ["E", "O"]
            for market in markets:
                query = {**values, "market": market}
                query.setdefault("status", "L")
                raw = self.call("fund_basic", query, limit=limit, offset=offset)
                rows.extend(normalize_fund(row, as_of=params.get("as_of")) for row in raw)
            return self.result(
                rows, count_basis="fund_share_classes",
                **_fund_snapshot(params, markets),
                future_record_count=sum(row["temporal_status"] == "future_inception_unverified" for row in rows),
                source_max_date=max((row["date"] for row in rows if row.get("date")), default=None),
                observed_until=max((row["date"] for row in rows
                                    if row.get("date") and row["date"] <= row["temporal_as_of"]), default=None),
            )
        if dataset == "etf_profiles":
            values.pop("status", None)
            values["list_status"] = str(params.get("list_status") or "L")
            raw = self.call("etf_basic", values, page_size=5000, limit=limit, offset=offset)
            return self.result([{
                **row, "symbol": row.get("ts_code"), "native_symbol": row.get("ts_code"),
                "name": row.get("csname"), "full_name": row.get("cname"),
                "asset_type": "fund", "market": "CN", "operation_type": "ETF",
                "investment_channel": row.get("etf_type"),
                "operation_type_basis": "Tushare etf_basic published ETF universe",
                "investment_channel_basis": "Tushare etf_type field",
                "inception_date": iso_date(row.get("setup_date")),
                "listed_date": iso_date(row.get("list_date")),
                "date": iso_date(row.get("list_date")),
                "benchmark_symbol": row.get("index_code"), "benchmark_name": row.get("index_name"),
                "source_url": "https://tushare.pro/document/2?doc_id=385",
                "record_id": f"etf_profile|{row.get('ts_code')}",
            } for row in raw], profile_scope="published_ETF_universe_not_all_funds")
        if dataset == "fund_managers":
            raw = self.call("fund_manager", values, page_size=5_000, limit=limit, offset=offset)
            rows = [{
                **row, "symbol": row.get("ts_code"), "market": "CN",
                "asset_type": "fund", "date": iso_date(row.get("ann_date")),
                "begin_date": iso_date(row.get("begin_date")),
                "end_date": iso_date(row.get("end_date")),
                "announcement_date": iso_date(row.get("ann_date")),
                "record_id": "|".join(str(row.get(key) or "") for key in (
                    "ts_code", "name", "begin_date", "ann_date",
                )),
            } for row in raw]
            cutoff = str(params.get("as_of") or date.today().isoformat())
            for row in rows:
                if row["announcement_date"] and row["announcement_date"] > cutoff:
                    row["temporal_status"] = "future_announcement_unverified"
                elif row["begin_date"] and row["begin_date"] > cutoff:
                    row["temporal_status"] = "announced_future_appointment"
                else:
                    row["temporal_status"] = "effective_or_historical"
                row["temporal_as_of"] = cutoff
            return self.result(
                rows,
                future_announcement_count=sum(row["temporal_status"] == "future_announcement_unverified" for row in rows),
                **_fund_snapshot(params),
                future_appointment_count=sum(row["temporal_status"] == "announced_future_appointment" for row in rows),
                source_max_date=max((row["date"] for row in rows if row.get("date")), default=None),
                observed_until=max((row["date"] for row in rows
                                    if row.get("date") and row["date"] <= cutoff), default=None),
            )
        if dataset == "fund_nav":
            if "trade_date" in values:
                values["nav_date"] = values.pop("trade_date")
            raw = self.call("fund_nav", values, limit=limit, offset=offset)
            currency = params.get("currency")
            rows = [{
                **row, "symbol": row.get("ts_code"), "date": iso_date(row.get("nav_date")),
                "announcement_date": iso_date(row.get("ann_date")),
                "value": numeric(row.get("unit_nav")), "currency": currency,
                "currency_basis": "explicit_request_metadata" if currency else "not_reported",
                "unit": f"{currency}/share" if currency else "source_currency/share",
                "frequency": "daily", "market": "CN",
            } for row in raw]
            return self.result(rows, net_asset_original_unit="source_document_not_specified")
        if dataset == "fund_dividends":
            if "trade_date" in values:
                values["ex_date"] = values.pop("trade_date")
            values.pop("start_date", None)
            values.pop("end_date", None)
            start, end = iso_date(params.get("start_date")), iso_date(params.get("end_date"))
            windowed = bool(start or end)
            raw = self.call("fund_div", values, limit=None if windowed else limit, offset=0 if windowed else offset)
            rows = [{
                **row, "symbol": row.get("ts_code"),
                "date": iso_date(row.get("ex_date") or row.get("ann_date")),
                "announcement_date": iso_date(row.get("ann_date")),
                "ex_date": iso_date(row.get("ex_date")),
                "record_date": iso_date(row.get("record_date")),
                "pay_date": iso_date(row.get("pay_date")),
                "cash_per_share": numeric(row.get("div_cash")),
                "cash_unit": "yuan/share", "cash_currency": params.get("currency"),
                "cash_currency_basis": "explicit_request_metadata" if params.get("currency") else "not_reported",
                "distribution_status": row.get("div_proc"),
                "market": "CN", "source_url": "https://tushare.pro/document/2?doc_id=120",
                "record_id": "|".join(str(row.get(key) or "") for key in (
                    "ts_code", "ann_date", "ex_date", "div_proc",
                )),
            } for row in raw]
            rows = [row for row in rows if row["date"] and (not start or row["date"] >= start)
                    and (not end or row["date"] <= end)]
            if windowed:
                rows = rows[offset:offset + limit if limit is not None else None]
            return self.result(rows, dividend_unit_basis="Tushare fund_div div_cash is yuan per fund share, not per ten shares")
        if dataset == "fund_holdings":
            period = params.get("period_end") or params.get("period")
            if period:
                values["period"] = str(period).replace("-", "")
            raw = self.call("fund_portfolio", values, limit=limit, offset=offset)
            return self.result([{
                **row, "symbol": row.get("ts_code"), "holding_symbol": row.get("symbol"),
                "date": iso_date(row.get("end_date")), "period_end": iso_date(row.get("end_date")),
                "announcement_date": iso_date(row.get("ann_date")),
                "market_value": numeric(row.get("mkv")), "market_value_currency": "CNY",
                "holding_shares": numeric(row.get("amount")), "shares_unit": "shares",
                "weight_stock_assets_ratio": (
                    numeric(row.get("stk_mkv_ratio")) / 100
                    if numeric(row.get("stk_mkv_ratio")) is not None else None
                ),
                "holdings_scope": "published_equity_holdings", "market": "CN",
                "record_id": "|".join(str(row.get(key) or "") for key in (
                    "ts_code", "end_date", "ann_date", "symbol",
                )),
            } for row in raw])
        if dataset == "fund_assets":
            raw = self.call("fund_share", values, limit=limit, offset=offset)
            return self.result([{
                **row, "symbol": row.get("ts_code"), "date": iso_date(row.get("trade_date")),
                "fund_share_count": (
                    numeric(row.get("fd_share")) * 10_000
                    if numeric(row.get("fd_share")) is not None else None
                ),
                "value": (
                    numeric(row.get("fd_share")) * 10_000
                    if numeric(row.get("fd_share")) is not None else None
                ),
                "asset_data_kind": "fund_shares", "unit": "shares", "market": "CN",
                "record_id": f"{row.get('ts_code')}|{row.get('trade_date')}|shares",
            } for row in raw], scope="fund_share_count_not_asset_value")
        if dataset == "adj_factor":
            api_name = "fund_adj" if params.get("asset_type", "fund") == "fund" else "adj_factor"
            raw = self.call(api_name, values, limit=limit, offset=offset)
            return self.result([{
                **row, "symbol": row.get("ts_code"),
                "date": iso_date(row.get("trade_date")),
                "adj_factor": numeric(row.get("adj_factor")), "market": "CN",
                "source": self.name,
            } for row in raw], api_name=api_name)
        if dataset == "futures_contracts":
            values.setdefault("exchange", "CFFEX")
            values.setdefault("fut_type", "1")
            raw = self.call("fut_basic", values, page_size=10_000, limit=limit, offset=offset)
            rows = [{
                **row, "symbol": row.get("ts_code"), "native_symbol": row.get("symbol"),
                "name": row.get("name"), "market": "CN", "currency": "CNY",
                "asset_type": "future", "type": row.get("fut_code"),
                "date": iso_date(row.get("list_date")),
                "list_date": iso_date(row.get("list_date")),
                "last_trade_date": iso_date(row.get("delist_date")),
                "last_delivery_date": iso_date(row.get("last_ddate")),
                "source": self.name,
            } for row in raw if str(row.get("fut_code")) in ("IF", "IH", "IC", "IM")]
            return self.result(rows)
        if dataset in ("daily", "futures_daily"):
            asset_type = str(params.get("asset_type") or (
                "future" if dataset == "futures_daily" else "stock"
            ))
            api_name = {
                "stock": "daily", "fund": "fund_daily", "index": "index_daily",
                "future": "fut_daily",
            }.get(asset_type)
            if params.get("industry_version"):
                api_name = "sw_daily"
            if api_name is None:
                raise SourceError(self.name, "unsupported", "该资产类型没有日线契约")
            raw = self.call(api_name, values, limit=limit, offset=offset)
            return self.result([
                normalize_daily(row, asset_type=asset_type, api_name=api_name) for row in raw
            ], api_name=api_name)
        if dataset == "price_limits":
            raw = self.call("stk_limit", values, limit=limit, offset=offset)
            return self.result([{
                **row, "symbol": row.get("ts_code"), "date": iso_date(row.get("trade_date")),
                "up_limit": numeric(row.get("up_limit")),
                "down_limit": numeric(row.get("down_limit")),
                "pre_close": numeric(row.get("pre_close")),
                "unit": "CNY", "currency": "CNY", "market": "CN",
                "price_basis": "raw", "limit_basis": "source_reported_exchange_limit",
                "record_id": f"{row.get('ts_code')}|{row.get('trade_date')}|price_limits",
            } for row in raw], api_name="stk_limit")
        if dataset == "catalog":
            asset_type = str(params.get("asset_type") or "index")
            if asset_type == "fund":
                return self.fetch("fund_profiles", params)
            if asset_type == "future":
                return self.fetch("futures_contracts", params)
            if params.get("industry_version"):
                query = {
                    "src": params["industry_version"],
                    **({"level": params["level"]} if params.get("level") else {}),
                }
                raw = self.call("index_classify", query, limit=limit, offset=offset)
                rows = [{
                    **row, "symbol": row.get("index_code"), "name": row.get("industry_name"),
                    "market": "CN", "currency": "CNY", "asset_type": "index", "type": "industry",
                    "classification_version": params["industry_version"],
                } for row in raw]
            else:
                api_name = "index_basic" if asset_type == "index" else "stock_basic"
                raw = self.call(api_name, values, page_size=5_000, limit=limit, offset=offset)
                rows = [{
                    **row, "symbol": row.get("ts_code"), "native_symbol": row.get("ts_code"),
                    "market": "CN", "currency": "CNY", "asset_type": asset_type,
                    "type": row.get("category") if asset_type == "index" else "common",
                } for row in raw]
            return self.result(rows)
        if dataset == "yield_curve":
            raw = self.call("yc_cb", values, page_size=2_000, limit=limit, offset=offset)
            return self.result([{
                **row, "symbol": str(params.get("symbol") or row.get("curve_type") or "YC_CB"),
                "date": iso_date(row.get("trade_date")), "value": numeric(row.get("yield")),
                "unit": "percent", "frequency": "daily", "currency": "CNY", "market": "CN",
            } for row in raw])
        if dataset == "series":
            symbol = str(params.get("symbol") or "")
            definition = FX_SPOT_SERIES.get(symbol)
            raw = self.call("fx_daily", values, page_size=1_000, limit=limit, offset=offset)
            return self.result([{
                **row, "symbol": row.get("ts_code"), "date": iso_date(row.get("trade_date")),
                "value": numeric(row.get("bid_close")),
                "unit": str(params.get("unit") or (definition or {}).get("unit") or "price"),
                "frequency": "daily", "market": "GLOBAL", "quote_side": "bid",
                "time_basis": "FXCM reported GMT trading_date",
                **({"price_basis": "spot", "currency": "USD"} if definition else {}),
            } for row in raw])
        raise SourceError(self.name, "unsupported", "Tushare 未声明该研究数据集")


def fx_spot_definitions() -> list[dict[str, Any]]:
    """CMD-DATA-01: 金银现货买入报价目录身份（bid 现货，非定盘价、非期货结算价）。"""
    return [
        {
            "source": TushareProvider.name,
            "quote_identity": "现货买入报价（bid）",
            "quote_side": "bid",
            "time_basis": "FXCM reported GMT trading_date",
            "price_basis": "spot",
            "frequency": "daily",
            "market": "GLOBAL",
            "currency": "USD",
            "symbol": symbol,
            "native_symbol": symbol,
            "name": details["name"],
            "unit": details["unit"],
        }
        for symbol, details in FX_SPOT_SERIES.items()
    ]
