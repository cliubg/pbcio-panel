"""Published SWS Research industry-index directory and daily price history."""

from __future__ import annotations

from typing import Any

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric


class ShenwanProvider(ResearchProvider):
    name = "shenwan"
    datasets = ("catalog", "daily")
    minimum_interval = 0.5
    http_backend = "curl"
    endpoint = "https://www.swsresearch.com/institute-sw/api/index_publish/"

    def call(self, route: str, params: dict[str, Any]) -> dict[str, Any]:
        data = self.get_json(self.endpoint + route, params=params, headers={
            "Referer": "https://www.swsresearch.com/",
        })
        if str(data.get("code")) != "200":
            raise SourceError(self.name, "invalid_data", "申万官网未提供可用的指数记录")
        return data

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        params = dict(params or {})
        if dataset == "catalog":
            rows = []
            selected = str(params.get("level") or "")
            levels = [("L1", "一级行业"), ("L2", "二级行业")]
            for level, label in levels:
                if selected and selected not in (level, label):
                    continue
                for page in range(1, 11):
                    data = self.call("current/", {
                        "page": page, "page_size": 50, "indextype": label,
                    }).get("data") or {}
                    records = data.get("results") or []
                    for record in records:
                        native = str(record.get("swindexcode") or "")
                        if not native.isdigit():
                            raise SourceError(self.name, "identity", "申万指数目录代码无效")
                        rows.append({
                            "symbol": f"{native}.SI", "native_symbol": native,
                            "name": record.get("swindexname"), "market": "CN",
                            "currency": "CNY", "asset_type": "index", "type": "industry",
                            "category": "行业", "industry_level": level,
                            "classification_provider": "申万宏源研究",
                            "classification_basis": "published_industry_index",
                            "price_basis": "price_index", "unit": "index_points",
                            "frequency": "daily", "source": self.name,
                        })
                    total = int(data.get("count") or len(records))
                    if page * 50 >= total or not records:
                        break
                else:
                    raise SourceError(self.name, "pagination", "申万目录达到有界分页限制")
            return self.result(rows, classification_provider="申万宏源研究")
        if dataset != "daily":
            raise SourceError(self.name, "unsupported", "申万官网源提供行业指数目录和日线")
        symbols = params.get("symbols") or [params.get("symbol")]
        if not symbols or not symbols[0] or len(symbols) > 25:
            raise SourceError(self.name, "input", "请选择 1 至 25 个申万指数")
        rows, failures = [], []
        for symbol in symbols:
            native = str(symbol).removesuffix(".SI")
            if not native.isdigit():
                failures.append({"symbol": symbol, "category": "identity", "message": "申万指数代码无效"})
                continue
            try:
                data = self.call("trend/", {"swindexcode": native, "period": "DAY"})
                records = data.get("data") or []
                symbol_rows = []
                for record in records:
                    stamp = iso_date(record.get("bargaindate"))
                    if not stamp:
                        continue
                    if params.get("start_date") and stamp < params["start_date"]:
                        continue
                    if params.get("end_date") and stamp > params["end_date"]:
                        continue
                    if str(record.get("swindexcode")) != native:
                        raise SourceError(self.name, "identity", "申万返回的指数代码与请求不同")
                    close = numeric(record.get("closeindex"))
                    if close is None:
                        continue
                    symbol_rows.append({
                        "symbol": str(symbol), "native_symbol": native, "date": stamp,
                        "open": numeric(record.get("openindex")),
                        "high": numeric(record.get("maxindex")),
                        "low": numeric(record.get("minindex")), "close": close,
                        "volume": None, "amount": None,
                        "source_volume": numeric(record.get("bargainamount")),
                        "source_amount": numeric(record.get("bargainsum")),
                        "source_quantity_unit": "vendor_native_not_converted",
                        "price_basis": "price_index", "unit": "index_points",
                        "currency": "CNY", "market": "CN", "asset_type": "index",
                        "source": self.name,
                    })
                rows.extend(symbol_rows)
            except SourceError as exc:
                failures.append({"symbol": str(symbol), "category": exc.category, "message": str(exc)})
        return self.result(rows, partial=bool(failures), failed_symbols=failures)
