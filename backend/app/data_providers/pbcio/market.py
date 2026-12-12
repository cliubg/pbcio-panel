"""US and international daily bars; exchange dates and adjustment remain explicit."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .base import FetchResult, ResearchProvider, SourceError, numeric, resolve_secret

INDEX_INSTRUMENTS = [
    ("SPX.US", "标普500", "US", "^GSPC", "宽基"),
    ("DJI.US", "道琼斯工业指数", "US", "^DJI", "宽基"),
    ("IXIC.US", "纳斯达克综合", "US", "^IXIC", "宽基"),
    ("NDX.US", "纳斯达克100", "US", "^NDX", "宽基"),
    ("RTY.US", "罗素2000", "US", "^RUT", "宽基"),
    ("RUI.US", "罗素1000", "US", "^RUI", "宽基"),
    ("RAY.US", "罗素3000", "US", "^RUA", "宽基"),
    ("SP400.US", "标普400", "US", "^MID", "宽基"),
    ("SP600.US", "标普600", "US", "^SP600", "宽基"),
    ("SOX.US", "费城半导体", "US", "^SOX", "行业"),
    ("HXC.US", "纳斯达克中国金龙", "US", "^HXC", "主题"),
    ("HSI.HK", "恒生指数", "HK", "^HSI", "宽基"),
    ("HSCEI.HK", "恒生中国企业指数", "HK", "^HSCE", "宽基"),
    ("HSTECH.HK", "恒生科技指数", "HK", "HSTECH.HK", "主题"),
    ("HSF.HK", "恒生金融分类指数", "HK", "^HSNF", "行业"),
    ("HSU.HK", "恒生公用事业分类指数", "HK", "^HSNU", "行业"),
    ("HSP.HK", "恒生地产分类指数", "HK", "^HSNP", "行业"),
    ("HSC.HK", "恒生工商业分类指数", "HK", "^HSNC", "行业"),
    ("SP500_ENERGY.US", "标普500能源", "US", "^GSPE", "行业"),
    ("SP500_MATERIALS.US", "标普500原材料", "US", "^SP500-15", "行业"),
    ("SP500_INDUSTRIALS.US", "标普500工业", "US", "^SP500-20", "行业"),
    ("SP500_DISCRETIONARY.US", "标普500非必需消费", "US", "^SP500-25", "行业"),
    ("SP500_STAPLES.US", "标普500必需消费", "US", "^SP500-30", "行业"),
    ("SP500_HEALTHCARE.US", "标普500医疗保健", "US", "^SP500-35", "行业"),
    ("SP500_FINANCIALS.US", "标普500金融", "US", "^SP500-40", "行业"),
    ("SP500_TECH.US", "标普500信息技术", "US", "^SP500-45", "行业"),
    ("SP500_COMMUNICATION.US", "标普500通信服务", "US", "^SP500-50", "行业"),
    ("SP500_UTILITIES.US", "标普500公用事业", "US", "^SP500-55", "行业"),
    ("SP500_REALESTATE.US", "标普500房地产", "US", "^SP500-60", "行业"),
]


def _window(params: dict[str, Any]) -> tuple[str, str]:
    end = date.fromisoformat(str(params.get("end_date") or date.today().isoformat()))
    start = date.fromisoformat(str(params.get("start_date") or (end - timedelta(days=366)).isoformat()))
    if start > end:
        raise SourceError("market", "input", "开始日期不能晚于截止日期")
    return start.isoformat(), end.isoformat()


def yahoo_symbol(symbol: str) -> str:
    declared = {row[0]: row[3] for row in INDEX_INSTRUMENTS}
    if symbol in declared:
        return declared[symbol]
    if symbol.endswith(".US"):
        return symbol[:-3].replace(".", "-")
    if symbol.endswith(".SH"):
        return symbol[:-3] + ".SS"
    if symbol.endswith(".HK"):
        return symbol[:-3].lstrip("0").zfill(4) + ".HK"
    return {
        "SPX": "^GSPC", "DJI": "^DJI", "IXIC": "^IXIC",
        "NDX": "^NDX", "SOX": "^SOX", "HSI": "^HSI",
        "HSCEI": "^HSCE", "HSTECH": "HSTECH.HK",
        "RTY": "^RUT", "RUI": "^RUI", "RAY": "^RUA",
        "SP400": "^MID", "SP600": "^SP600", "HXC": "^HXC",
        "DXY": "DX-Y.NYB",
    }.get(symbol, symbol)


def normalize_yahoo(
    payload: dict[str, Any], symbol: str, *, price_basis: str = "raw",
) -> list[dict[str, Any]]:
    results = payload.get("chart", {}).get("result") or []
    if not results:
        raise SourceError("yahoo", "not_found", "该标的没有可用的日线记录")
    data = results[0]
    metadata = data.get("meta", {})
    declared_markets = {row[0]: row[2] for row in INDEX_INSTRUMENTS}
    declared_markets.update({row[3]: row[2] for row in INDEX_INSTRUMENTS})
    market = declared_markets.get(symbol)
    if market is None:
        market = "US" if symbol.endswith(".US") else (
            "HK" if symbol.endswith(".HK") else "CN" if symbol.endswith((".SH", ".SZ", ".BJ")) else "GLOBAL"
        )
    timezone_name = metadata.get("exchangeTimezoneName") or "America/New_York"
    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise SourceError("yahoo", "invalid_data", "行情缺少可识别的市场时区") from exc
    indicators = data.get("indicators", {})
    quotes = (indicators.get("quote") or [{}])[0]
    adjusted = (indicators.get("adjclose") or [{}])[0].get("adjclose") or []
    rows = []
    for index, timestamp in enumerate(data.get("timestamp") or []):
        close_values = quotes.get("close") or []
        close = numeric(close_values[index]) if index < len(close_values) else None
        if close is None:
            continue
        values = {}
        for field in ("open", "high", "low", "volume"):
            items = quotes.get(field) or []
            values[field] = numeric(items[index]) if index < len(items) else None
        observation_date = datetime.fromtimestamp(timestamp, UTC).astimezone(zone).date().isoformat()
        row = {
            "symbol": symbol, "date": observation_date, **values, "close": close,
            "adjusted_close": numeric(adjusted[index]) if index < len(adjusted) else None,
            "amount": None, "currency": metadata.get("currency"),
            "market": market,
            "asset_type": "index" if metadata.get("instrumentType") == "INDEX" else "stock",
            "timezone": timezone_name, "price_basis": "split_adjusted",
            "native_symbol": metadata.get("symbol"), "source": "yahoo",
            "normalization_version": "yahoo-daily-v2",
        }
        row["raw_quote_ohlc"] = {field: row.get(field) for field in ("open", "high", "low", "close")}
        row["raw_quote_price_basis"] = "split_adjusted"
        if price_basis == "adjusted" and row["adjusted_close"] is not None:
            factor = row["adjusted_close"] / close
            for field in ("open", "high", "low", "close"):
                original = row.get(field)
                row[f"split_adjusted_{field}"] = original
                row[field] = original * factor if original is not None else None
            row["price_basis"] = "split_dividend_adjusted"
        if metadata.get("instrumentType") == "INDEX":
            row["price_basis"] = "price_index"
            row["raw_quote_price_basis"] = "price_index"
        rows.append(row)
    return rows


class YahooProvider(ResearchProvider):
    name = "yahoo"
    datasets = ("catalog", "daily", "series")
    minimum_interval = 0.35

    def _one(
        self, symbol: str, params: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], dict | None, dict[str, Any]]:
        start, end = _window(params)
        canonical = yahoo_symbol(symbol)
        override = (params.get("native_symbols") or {}).get(symbol)
        # 仓库外 job 参数可能注入与声明映射冲突的 ^ 覆盖（如 ^HSTECH），忽略并回退。
        if isinstance(override, str) and override.startswith("^") and override != canonical:
            override = None
        native = override or canonical
        first = int(datetime.combine(date.fromisoformat(start), time(), UTC).timestamp())
        # Yahoo's right edge is exclusive; add the whole final market date.
        last = int(datetime.combine(date.fromisoformat(end) + timedelta(days=2), time(), UTC).timestamp())
        query = {
            "interval": "1d", "period1": first, "period2": last,
            "events": "div,splits", "includeAdjustedClose": "true",
        }
        try:
            payload = self.get_json(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(native, safe='')}",
                params=query,
            )
            returned = (payload.get("chart", {}).get("result") or [{}])[0].get("meta", {}).get("symbol")
            if returned and str(returned).upper() != native.upper():
                raise SourceError(self.name, "identity", "行情返回的原标的与请求代码不同")
            rows = normalize_yahoo(payload, symbol, price_basis=str(params.get("price_basis") or "raw"))
            rows = [row for row in rows if start <= row["date"] <= end]
            meta = payload["chart"]["result"][0].get("meta", {})
            timezone_name = meta.get("exchangeTimezoneName") or "America/New_York"
            first_trade = meta.get("firstTradeDate")
            first_trade_date = None
            if isinstance(first_trade, (int, float)):
                first_trade_date = datetime.fromtimestamp(first_trade, UTC).astimezone(
                    ZoneInfo(timezone_name),
                ).date().isoformat()
            coverage = {
                "first_trade_date": first_trade_date,
                "source_first_trade_timestamp": first_trade,
                "first_trade_date_semantics": "Yahoo reported firstTradeDate, not independently verified IPO",
                "exchange_timezone": timezone_name, "exchange": meta.get("exchangeName"),
                "instrument_type": meta.get("instrumentType"), "currency": meta.get("currency"),
                "observed_from": min((row["date"] for row in rows), default=None),
                "observed_until": max((row["date"] for row in rows), default=None),
            }
            if not rows:
                return [], {"symbol": symbol, "category": "no_data", "message": "所选区间无行情"}, coverage
            return rows, None, coverage
        except SourceError as exc:
            return [], {
                "symbol": symbol, "category": exc.category,
                "message": str(exc), "retry_after": exc.retry_after,
            }, {}

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", "Yahoo 提供日线与明确标识的价格序列")
        params = dict(params or {})
        if dataset == "catalog":
            rows = [{
                "symbol": code, "name": name, "market": market, "native_symbol": native,
                "asset_type": "index", "category": category, "type": category,
                "currency": "USD" if market == "US" else "HKD",
                "unit": "index_points", "frequency": "daily", "price_basis": "price_index",
            } for code, name, market, native, category in INDEX_INSTRUMENTS]
            rows.append({
                "symbol": "DXY", "native_symbol": "DX-Y.NYB", "name": "ICE美元指数",
                "market": "GLOBAL", "asset_type": "series", "type": "currency_index",
                "unit": "index_points", "frequency": "daily", "currency": "USD",
                "definition": "ICE U.S. Dollar Index",
            })
            return self.result(rows, mapping_status="registered_original_index_symbols")
        symbols = params.get("symbols") or [params.get("symbol")]
        symbols = [str(symbol) for symbol in symbols if symbol]
        if not symbols or len(symbols) > 25:
            raise SourceError(self.name, "input", "日线批次需要 1 至 25 个标的")
        workers = min(2, max(1, int(self.config.get("workers", 2))))
        rows, failures = [], []
        symbol_metadata = {}
        with ThreadPoolExecutor(max_workers=workers) as executor:
            results = executor.map(lambda symbol: self._one(symbol, params), symbols)
            for symbol, (data, failure, coverage) in zip(symbols, results, strict=True):
                rows.extend(data)
                symbol_metadata[symbol] = coverage
                if failure:
                    failures.append(failure)
        if dataset == "series":
            for row in rows:
                row.update(
                    value=row["close"], unit=params.get("unit") or "index_points",
                    frequency="daily", series_definition=params.get("definition") or row["native_symbol"],
                )
        price_bases = sorted({row["price_basis"] for row in rows})
        return self.result(
            rows, partial=bool(failures), failed_symbols=failures,
            requested_symbols=len(symbols),
            price_basis=price_bases[0] if len(price_bases) == 1 else "mixed",
            price_bases=price_bases, normalization_version="yahoo-daily-v2",
            requested_price_basis=params.get("price_basis") or "raw",
            symbol_metadata=symbol_metadata,
        )


class AlpacaProvider(ResearchProvider):
    name = "alpaca"
    datasets = ("daily",)
    minimum_interval = 0.35

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        if dataset != "daily":
            raise SourceError(self.name, "unsupported", "Alpaca 研究源仅提供日线")
        params = dict(params or {})
        api_key = resolve_secret(self.config, "api_key")
        api_secret = resolve_secret(self.config, "api_secret")
        if not api_key or not api_secret:
            raise SourceError(self.name, "credential", "请配置已有 Alpaca API Key 和 Secret")
        symbols = [str(symbol) for symbol in params.get("symbols") or [params.get("symbol")] if symbol]
        if not symbols:
            raise SourceError(self.name, "input", "请选择要取数的美股")
        native_to_symbol = {symbol.removesuffix(".US"): symbol for symbol in symbols}
        start, end = _window(params)
        feed = str(self.config.get("feed") or "sip")
        page_token = None
        seen_tokens = set()
        rows = []
        max_pages = min(1_000, max(1, int(self.config.get("max_pages", 500))))
        for _ in range(max_pages):
            query = {
                "symbols": ",".join(native_to_symbol),
                "timeframe": "1Day", "start": start,
                "end": end + "T23:59:59Z",
                "limit": 10_000, "feed": feed,
                "adjustment": str(params.get("adjustment") or "raw"),
                "sort": "asc",
            }
            if page_token:
                query["page_token"] = page_token
            data = self.get_json(
                "https://data.alpaca.markets/v2/stocks/bars",
                params=query, headers={
                    "APCA-API-KEY-ID": api_key, "APCA-API-SECRET-KEY": api_secret,
                },
            )
            for native, observations in (data.get("bars") or {}).items():
                symbol = native_to_symbol.get(native, f"{native}.US")
                for row in observations:
                    timestamp = datetime.fromisoformat(str(row["t"]).replace("Z", "+00:00"))
                    rows.append({
                        "symbol": symbol, "native_symbol": native,
                        "date": timestamp.astimezone(ZoneInfo("America/New_York")).date().isoformat(),
                        **{field: numeric(row.get(key)) for field, key in (
                            ("open", "o"), ("high", "h"), ("low", "l"), ("close", "c"),
                            ("volume", "v"),
                        )},
                        "amount": None, "currency": "USD", "market": "US",
                        "asset_type": "stock", "price_basis": query["adjustment"],
                        "source": self.name, "feed": feed,
                    })
            page_token = data.get("next_page_token")
            if not page_token:
                break
            if page_token in seen_tokens:
                raise SourceError(self.name, "pagination", "Alpaca 返回重复的分页游标")
            seen_tokens.add(page_token)
        else:
            raise SourceError(self.name, "pagination", "Alpaca 达到有界分页限制")
        found = {row["symbol"] for row in rows}
        failures = [
            {"symbol": symbol, "category": "no_data", "message": "所选区间无行情"}
            for symbol in symbols if symbol not in found
        ]
        return self.result(rows, partial=bool(failures), failed_symbols=failures, feed=feed)
