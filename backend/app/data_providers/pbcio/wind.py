"""Wind MCP market data with explicit time roles and account-wide pacing."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

from pbcio_host_core.pacing import RequestPacer

from app.market_time import cn_today

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric, resolve_secret

_API = "https://mcp.wind.com.cn/vserver_{server}/mcp/"
_PACER = RequestPacer()
_CURRENCY = {"人民币元": "CNY", "人民币": "CNY", "美元": "USD", "港元": "HKD", "CNY": "CNY", "USD": "USD", "HKD": "HKD"}
_NAV_OBSERVATION_COLUMNS = ("日期", "实际净值观察日", "净值观察日")
_PAUSE_BATCH = {"credential", "permission", "quota", "rate_limit", "network", "timeout", "http", "upstream"}


def _business_error(message: str) -> None:
    if "QPS" in message.upper() or "频率" in message or "限流" in message:
        raise SourceError("wind", "rate_limit", "万得 API 请求频率受限，按原接口延后重试", retry_after=5)
    if any(word in message for word in ("额度", "次数不足", "用量已耗尽", "余额")):
        raise SourceError("wind", "quota", "万得 API 当前请求额度不足")
    if any(word in message for word in ("未订阅", "未授权", "权限")):
        raise SourceError("wind", "permission", "万得 API 未开放该数据范围")
    raise SourceError("wind", "upstream", "万得 API 未返回可用结果")


def _envelope(content: str) -> dict:
    try:
        packet = json.loads(content)
    except ValueError:
        packets = []
        for line in content.splitlines():
            if not line.startswith("data:"):
                continue
            try:
                event = json.loads(line[5:].strip())
            except ValueError:
                continue
            if isinstance(event, dict) and ("result" in event or "error" in event):
                packets.append(event)
        if len(packets) != 1:
            raise SourceError("wind", "invalid_data", "万得 API 响应格式无效") from None
        packet = packets[0]
    if not isinstance(packet, dict):
        raise SourceError("wind", "invalid_data", "万得 API 响应格式无效")
    if packet.get("error"):
        _business_error(str(packet["error"]))
    if not isinstance(packet.get("result"), dict):
        raise SourceError("wind", "mcp", "万得 API 未返回协议结果")
    return packet["result"]


def _result_tables(packet: dict) -> list[dict]:
    blocks = [block["text"] for block in packet.get("content", []) if block.get("type") == "text" and isinstance(block.get("text"), str)]
    if packet.get("isError"):
        _business_error(" ".join(blocks))
    payload = packet.get("structuredContent")
    if not isinstance(payload, dict):
        if len(blocks) != 1:
            raise SourceError("wind", "invalid_data", "万得 API 没有返回唯一的结构化数据")
        try:
            payload = json.loads(blocks[0])
        except ValueError:
            raise SourceError("wind", "invalid_data", "万得 API 数据不是有效的结构化表格") from None
    if not isinstance(payload, dict):
        raise SourceError("wind", "invalid_data", "万得 API 数据不是有效的结构化表格")
    if payload.get("error"):
        _business_error(str(payload["error"]))
    data = payload.get("data")
    tables = data.get("data", [data]) if isinstance(data, dict) else None
    if not isinstance(tables, list) or any(not isinstance(table, dict) for table in tables):
        raise SourceError("wind", "invalid_data", "万得 API 未提供可读结果表")
    return tables


def _rows(table: dict) -> list[dict]:
    columns, values = table.get("columns"), table.get("rows")
    if not isinstance(columns, list) or not isinstance(values, list):
        raise SourceError("wind", "invalid_data", "万得 API 未提供字段及逐行记录")
    names = [column.get("name") for column in columns if isinstance(column, dict)]
    if len(names) != len(columns) or not all(isinstance(name, str) and name for name in names) or len(set(names)) != len(names):
        raise SourceError("wind", "invalid_data", "万得 API 数据字段缺失或重复")
    if any(not isinstance(row, list) or len(row) != len(names) for row in values):
        raise SourceError("wind", "invalid_data", "万得 API 返回的字段数与数据列数不符")
    return [dict(zip(names, row, strict=True)) for row in values]


def _fund_value(values: dict, label: str):
    return next((value for name, value in values.items() if label in name), None)


def _current_fund_managers(raw: dict, as_of: str) -> list[str]:
    reported = [(field, value) for field, value in raw.items() if "现任基金经理姓名" in field and value]
    if not reported:
        return []
    if len(reported) != 1 or not isinstance(reported[0][1], str):
        raise SourceError("wind", "invalid_data", "万得未返回唯一的现任经理字段")
    field, value = reported[0]
    stamp = re.search(r"(\d{4})(?:年|-)(\d{1,2})(?:月|-)(\d{1,2})", field)
    if stamp:
        year, month, day = map(int, stamp.groups())
        if f"{year:04d}-{month:02d}-{day:02d}" != as_of:
            raise SourceError("wind", "date_mismatch", "万得所报的现任经理观察日与请求不一致")
    names = (part.strip() for part in re.split(r"[,，、;；]", value))
    return list(dict.fromkeys(name for name in names if name and name not in {"-", "--", "无", "暂无", "未披露", "N/A"}))


def _fund_nav_column(columns: list[dict], *, cumulative: bool) -> str | None:
    matches = [
        column["name"] for column in columns
        if column.get("type") in (None, "number")
        and "单位净值" in column["name"]
        and ("累计" in column["name"]) == cumulative
        and not any(part in column["name"] for part in ("日期", "时间", "币种", "披露", "公告"))
    ]
    if len(matches) > 1 or (not matches and not cumulative):
        raise SourceError("wind", "invalid_data", "万得未给出唯一的单位净值字段")
    return matches[0] if matches else None


def _fund_nav_currency(row: dict) -> str | None:
    reported = {
        str(value).strip().upper() for name, value in row.items()
        if "单位净值币种" in name and "累计" not in name and value
    }
    currencies = {_CURRENCY.get(value, value) for value in reported}
    if len(currencies) > 1:
        raise SourceError("wind", "invalid_data", "万得返回的单位净值币种不一致")
    return next((value for value in currencies if value in {"CNY", "USD", "HKD"}), None)


class WindProvider(ResearchProvider):
    name = "wind"
    datasets = ("daily", "fund_profiles", "fund_managers", "fund_nav")

    def __init__(self, config=None, *, client=None):
        super().__init__({**(config or {}), "retries": 0}, client=client)
        self._initialized: set[str] = set()
        self._request_id = 0

    def _key(self) -> str:
        value = resolve_secret(self.config, "api_key")
        file = self.config.get("credential_file")
        if not value and file:
            try:
                text = Path(str(file)).expanduser().read_text(encoding="utf-8")
            except OSError:
                raise SourceError(self.name, "credential", "万得 API 凭据文件不可读取") from None
            match = re.search(r"^\s*(?:export\s+)?WIND_API_KEY\s*=\s*([^\r\n]+)", text, re.MULTILINE)
            if match:
                value = match.group(1).strip().strip("\"'")
        if not value or re.search(r"\s", value):
            raise SourceError(self.name, "credential", "请配置万得 API Key 或现有凭据文件引用")
        return value

    def _rpc(self, server: str, method: str, params: dict, key: str) -> dict:
        # The account shares the frequency window across business domains.
        _PACER.wait(self.name, 45)
        self._request_id += 1
        response = self.request("POST", _API.format(server=server), headers={
            "Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream",
        }, json={"jsonrpc": "2.0", "id": self._request_id, "method": method, "params": params})
        return _envelope(response.text)

    def _call(self, server: str, tool: str, arguments: dict) -> list[dict]:
        key = self._key()
        if server not in self._initialized:
            self._rpc(server, "initialize", {
                "protocolVersion": "2025-03-26", "capabilities": {},
                "clientInfo": {"name": "PBCIO research data client", "version": "1.0"},
            }, key)
            self._initialized.add(server)
        return _result_tables(self._rpc(server, "tools/call", {"name": tool, "arguments": arguments}, key))

    def fetch(self, dataset: str, params=None) -> FetchResult:
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", "万得 API 当前未接入该数据集")
        params = params or {}
        if "symbols" in params:
            return self._fetch_group(dataset, params)
        return self._fetch_symbol(dataset, params)

    def _fetch_group(self, dataset: str, params: dict) -> FetchResult:
        symbols = params["symbols"]
        if (not isinstance(symbols, list) or not 1 <= len(symbols) <= 25
                or any(not isinstance(symbol, str) or not symbol.strip() for symbol in symbols)):
            raise SourceError(self.name, "input", "万得 API 每批请选择一至二十五个标的")
        symbols = list(dict.fromkeys(symbol.strip().upper() for symbol in symbols))
        if len(symbols) > 1 and params.get("native_symbol"):
            raise SourceError(self.name, "input", "指定万得原始代码时每次只查询一个标的")

        rows, failures, deferred = [], [], []
        entity_metadata = {}
        for index, symbol in enumerate(symbols):
            try:
                result = self._fetch_symbol(dataset, {**params, "symbol": symbol})
            except SourceError as exc:
                failures.append({"symbol": symbol, "category": exc.category, "message": str(exc)})
                if exc.category in _PAUSE_BATCH:
                    deferred = symbols[index + 1:]
                    if not rows:
                        raise SourceError(self.name, exc.category, str(exc), retry_after=exc.retry_after,
                                          details={"failed_symbols": failures, "deferred_symbols": deferred}) from None
                    break
                continue
            if not result.rows:
                failures.append({"symbol": symbol, "category": "empty"})
                continue
            rows.extend(result.rows)
            entity_metadata[symbol] = result.metadata
        result = self.result(rows, failed_symbols=failures, deferred_symbols=deferred, partial=bool(failures))
        if dataset in {"daily", "fund_nav"}:
            result.entity_metadata = entity_metadata
        return result

    def _fetch_symbol(self, dataset: str, params: dict) -> FetchResult:
        symbol = str(params.get("symbol") or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{1,23}", symbol):
            raise SourceError(self.name, "input", "请设置完整的万得证券代码")
        if dataset == "daily":
            return self._daily(symbol, params)
        if not re.fullmatch(r"\d{6}\.(OF|SH|SZ)", symbol):
            raise SourceError(self.name, "input", "境内公募需填写六位份额代码和 .OF、.SH 或 .SZ 后缀")
        if dataset == "fund_nav":
            return self._nav(symbol, params)
        return self._profile(dataset, symbol, params)

    def _dates(self, params: dict) -> tuple[str, str]:
        end = iso_date(params.get("end_date") or params.get("date") or cn_today())
        start = iso_date(params.get("start_date") or params.get("date") or (cn_today() - timedelta(days=14)))
        if not start or not end or start > end:
            raise SourceError(self.name, "input", "数据查询日期范围无效")
        return start, end

    def _daily(self, symbol: str, params: dict) -> FetchResult:
        start, end = self._dates(params)
        market = str(params.get("market") or ("US" if symbol.endswith((".US", ".O", ".N")) else "HK" if symbol.endswith(".HK") else "CN"))
        index = str(params.get("asset_type") or "") == "index" or (
            not params.get("asset_type") and re.fullmatch(r"(?:000\d{3}\.SH|399\d{3}\.SZ)", symbol) is not None
        )
        server = "index_data" if index else "global_stock_data" if market in ("US", "HK") else "stock_data"
        tool = "get_index_kline" if index else "get_global_stock_kline" if server == "global_stock_data" else "get_stock_kline"
        native = str(params.get("native_symbol") or (symbol.removesuffix(".US") if market == "US" else symbol)).upper()
        tables = self._call(server, tool, {
            "windcode": native, "begin_date": start.replace("-", ""), "end_date": end.replace("-", ""),
            "period": "10", "aftype": "0", "issusp": "0",
        })
        rows = []
        for table in tables:
            returned = str(table.get("windcode") or "").upper()
            if market == "US":
                stem = symbol.removesuffix(".US") if symbol.endswith(".US") else symbol.rsplit(".", 1)[0]
                if not returned or returned.rsplit(".", 1)[0].replace("-", ".") != stem.replace("-", "."):
                    raise SourceError(self.name, "symbol_mismatch", "万得美股返回代码与请求标的不一致")
            elif returned and returned != native:
                raise SourceError(self.name, "symbol_mismatch", "万得返回代码与请求标的不一致")
            for raw in _rows(table):
                day = iso_date(raw.get("TIME"))
                close = numeric(raw.get("MATCH"))
                if not day or not start <= day <= end or close is None or close <= 0:
                    continue
                currency = {"US": "USD", "HK": "HKD", "CN": "CNY"}.get(market)
                rows.append({"symbol": symbol, "native_symbol": returned or native, "date": day,
                             "market": market, "currency": currency, "open": numeric(raw.get("OPEN")),
                             "high": numeric(raw.get("HIGH")), "low": numeric(raw.get("LOW")), "close": close,
                             "volume": numeric(raw.get("VOLUME")), "amount": numeric(raw.get("TURNOVER")),
                             "price_basis": "price_index" if index else "qfq", "original_fields": raw,
                             "record_id": f"{symbol}|{day}"})
        return self.result(rows, tool=tool, period="daily", adjustment="wind_aftype_0")

    def _profile(self, dataset: str, symbol: str, params: dict) -> FetchResult:
        as_of = iso_date(params.get("date") or params.get("end_date") or cn_today())
        payload = self._call("fund_data", "get_fund_info", {
            "question": f"查询{symbol}截至{as_of}的基金代码、简称、投资类型二级分类、基金管理人、"
                        "该日现任基金经理姓名及任职日期。逐位经理列出。缺字段留空。",
        })
        rows = []
        for table in payload:
            for raw in _rows(table):
                if str(raw.get("Wind代码") or "").upper() != symbol:
                    raise SourceError(self.name, "symbol_mismatch", "万得返回基金代码与请求不一致")
                name = _fund_value(raw, "现任基金经理姓名")
                if dataset == "fund_managers":
                    names = _current_fund_managers(raw, as_of)
                    began = iso_date(_fund_value(raw, "现任基金经理任职日期")) if len(names) == 1 else None
                    for manager in names:
                        rows.append({"symbol": symbol, "date": as_of, "name": manager, "manager_name": manager,
                                     "begin_date": began, "end_date": None, "temporal_status": "current",
                                     "market": "CN", "profile_as_of": as_of, "date_role": "profile_as_of",
                                     "manager_identity_basis": "source_declared_current",
                                     "appointment_start_status": "reported" if began else "unverified",
                                     "record_id": f"{symbol}|{manager}|{began or 'observed_only'}",
                                     "original_fields": raw})
                else:
                    category = _fund_value(raw, "二级分类")
                    rows.append({"symbol": symbol, "date": as_of, "name": raw.get("证券简称"),
                                 "management": raw.get("基金管理人"), "category": category,
                                 "manager_name": name, "market": "CN", "asset_type": "fund",
                                 "classification_basis": "wind_investment_type_secondary", "date_role": "profile_as_of",
                                 "original_fields": raw})
        return self.result(rows, profile_as_of=as_of)

    def _nav(self, symbol: str, params: dict) -> FetchResult:
        start, end = self._dates(params)
        tables = self._call("fund_data", "get_fund_financials", {
            "question": f"查询{symbol}在{start}至{end}的逐日单位净值和累计单位净值。逐行列出Wind代码、"
                        "实际净值观察日（日期列）、单位净值、累计单位净值和单位净值币种。按原值，不填充缺日。",
        })
        rows = []
        for table in tables:
            observations = _rows(table)
            if not observations:
                continue
            unit_column = _fund_nav_column(table["columns"], cumulative=False)
            cumulative_column = _fund_nav_column(table["columns"], cumulative=True)
            for raw in observations:
                if str(raw.get("Wind代码") or "").upper() != symbol:
                    raise SourceError(self.name, "symbol_mismatch", "万得返回基金代码与请求不一致")
                days = {iso_date(raw[column]) for column in _NAV_OBSERVATION_COLUMNS if raw.get(column)} - {None}
                if len(days) != 1:
                    raise SourceError(self.name, "date_mismatch", "万得未给出一致的逐日净值观察日期")
                day = days.pop()
                if not start <= day <= end:
                    continue
                cumulative_day = iso_date(_fund_value(raw, "累计单位净值时间"))
                if cumulative_day and cumulative_day != day:
                    raise SourceError(self.name, "date_mismatch", "单位净值与累计净值的观察日不一致")
                unit = numeric(raw[unit_column])
                cumulative = numeric(raw[cumulative_column]) if cumulative_column else None
                if unit is None or unit <= 0:
                    continue
                currency = _fund_nav_currency(raw)
                rows.append({"symbol": symbol, "date": day, "value": unit, "unit_nav": unit, "accum_nav": cumulative,
                             "currency": currency, "currency_basis": "source_reported" if currency else "not_reported",
                             "unit": f"{currency}/share" if currency else "source_currency/share",
                             "frequency": "daily", "market": "CN", "record_id": f"{symbol}|{day}",
                             "original_fields": raw})
        return self.result(rows, observation_kind="fund_nav_date")
