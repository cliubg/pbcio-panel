"""Read-only iFinD remote MCP source using explicitly selected private config refs.

MCP authentication is resolved from the configured server only. A source table is
accepted only when its security identity, date and reported units are verifiable.
Natural-language answers remain evidence, never unlabelled numeric observations.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any

from .base import FetchResult, ResearchProvider, SourceError, iso_date, numeric, resolve_secret
from .ifind_http import IfindHttpProvider

_SERVERS = {
    "index": "hexin-ifind-ds-index-mcp", "bond": "hexin-ifind-ds-bond-mcp",
    "fund": "hexin-ifind-ds-fund-mcp", "stock": "hexin-ifind-ds-stock-mcp",
    "global_stock": "hexin-ifind-ds-global-stock-mcp", "edb": "hexin-ifind-ds-edb-mcp",
}
_TOOLS = {
    "index_data", "bond_basic_info", "bond_market_data", "bond_special_data",
    "get_fund_profile", "get_fund_market_performance", "get_fund_portfolio",
    "get_fund_financials", "global_stock_quotes", "global_stock_profile",
    "global_stock_financial", "get_edb_data",
}


def parse_mcp_response(content: str) -> dict[str, Any]:
    """Accept plain JSON or the JSON-RPC message in a standard SSE event."""
    try:
        payload = json.loads(content)
    except ValueError:
        messages = []
        for line in content.splitlines():
            if line.startswith("data:"):
                try:
                    message = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if isinstance(message, dict) and ("result" in message or "error" in message):
                    messages.append(message)
        if len(messages) != 1:
            raise SourceError("ifind", "invalid_data", "iFinD MCP 响应格式无效") from None
        payload = messages[0]
    if not isinstance(payload, dict) or "error" in payload:
        raise SourceError("ifind", "mcp", "iFinD MCP 请求未获有效结果")
    return payload


def unwrap_ifind_result(result: dict[str, Any]) -> dict[str, Any]:
    if result.get("isError"):
        raise SourceError("ifind", "tool", "iFinD 数据工具返回错误")
    if isinstance(result.get("structuredContent"), dict):
        payload = result["structuredContent"]
    else:
        blocks = [item.get("text") for item in result.get("content", [])
                  if item.get("type") == "text" and isinstance(item.get("text"), str)]
        if len(blocks) != 1:
            raise SourceError("ifind", "invalid_data", "iFinD 数据工具没有提供唯一结构化结果")
        try:
            payload = json.loads(blocks[0])
        except ValueError:
            raise SourceError("ifind", "invalid_data", "iFinD 返回叙述文本，不能作为标准行情入库") from None
    if str(payload.get("code")) != "1" or not isinstance(payload.get("data"), dict):
        raise SourceError("ifind", "unavailable", "iFinD 未返回可用业务数据")
    answer = str(payload["data"].get("answer") or "")
    if any(message in answer for message in ("用量已耗尽", "请求次数不足", "额度已用完")):
        raise SourceError("ifind", "quota", "iFinD MCP 当前请求额度已耗尽，已停止业务重试")
    if any(message in answer for message in ("没有权限", "无访问权限", "未订阅")):
        raise SourceError("ifind", "permission", "iFinD MCP 当前权益未开放该业务数据")
    return payload["data"]


def parse_ifind_table(answer: str) -> list[dict[str, str]]:
    text = answer.replace("\\n", "\n").replace("\\t", "")
    lines = [line.strip() for line in text.splitlines() if line.strip().startswith("|")]
    if len(lines) < 2:
        raise SourceError("ifind", "invalid_data", "iFinD 没有返回可校验的数据表")
    headers = [cell.strip() for cell in lines[0].strip("|").split("|")]
    rows = []
    for line in lines[1:]:
        values = [cell.strip() for cell in line.strip("|").split("|")]
        if len(values) != len(headers):
            raise SourceError("ifind", "invalid_data", "iFinD 表格列数不一致")
        if all(re.fullmatch(r":?-+:?", cell) for cell in values):
            continue
        rows.append(dict(zip(headers, values, strict=True)))
    return rows


def _field(row: dict[str, str], *names: str) -> tuple[str, str]:
    for name in names:
        for header, value in row.items():
            if header == name or header.startswith(name + "（") or header.startswith(name + "("):
                return header, value
    return "", ""


def _security_matches(returned: str, requested: str, native_symbol: str = "") -> bool:
    if returned.upper() in {requested.upper(), native_symbol.upper()}:
        return True
    if requested.endswith(".US") and returned.rsplit(".", 1)[-1] in {"O", "N", "A", "Q"}:
        return returned.rsplit(".", 1)[0].upper() == requested.removesuffix(".US").upper()
    return False


def _bond_terms(original: dict[str, str]) -> dict[str, Any]:
    _, currency = _field(original, "币种", "计价币种")
    _, coupon = _field(original, "票息类型", "利率类型")
    _, embedded = _field(original, "是否含权", "含权状态")
    coupon_header, coupon_rate = _field(original, "票面利率", "票息")
    rate = numeric(coupon_rate) if "%" in coupon_header or "百分" in coupon_header else None
    terms = _field(original, "剩余年限", "剩余期限（年）", "剩余期限(年)")[1]
    return {
        "currency": {"人民币": "CNY", "CNY": "CNY", "美元": "USD", "USD": "USD"}.get(currency),
        "coupon_type": {"固定": "fixed", "固定利率": "fixed", "浮动": "floating", "浮动利率": "floating"}.get(coupon),
        "has_embedded_option": {"否": False, "不含权": False, "是": True, "含权": True}.get(embedded),
        "remaining_years": numeric(terms),
        "coupon_rate_ratio": rate / 100 if rate is not None else None,
        "issuer": _field(original, "发行人", "发行机构")[1] or None,
        "rating": _field(original, "债项评级", "债券评级")[1] or None,
    }


def normalize_ifind_table(
    data: dict[str, Any], dataset: str, params: dict[str, Any],
) -> list[dict[str, Any]]:
    symbol = str(params.get("symbol") or "")
    if not symbol:
        raise SourceError("ifind", "input", "iFinD 标准取数需要明确标的代码")
    start = iso_date(params.get("start_date") or params.get("date"))
    end = iso_date(params.get("end_date") or params.get("date"))
    indicator_params = data.get("indicators_params") or {}
    if dataset not in ("bond_profiles", "fund_profiles"):
        if not start or not end:
            raise SourceError("ifind", "input", "iFinD 历史查询需要明确开始和结束日期")
        if "最新" in json.dumps(indicator_params, ensure_ascii=False):
            raise SourceError("ifind", "date_contract", "iFinD 指标参数仍为最新，历史日期未获核实")
    records = parse_ifind_table(str(data.get("answer") or ""))
    output = []
    for original in records:
        _, security = _field(original, "证券代码", "债券代码", "基金代码", "指数代码", "代码")
        if dataset != "series" and not _security_matches(security, symbol, str(params.get("native_symbol") or "")):
            raise SourceError("ifind", "identity", "iFinD 返回标的与请求不一致")
        date_header, raw_date = _field(original, "日期", "交易日期", "净值日期", "报告期")
        if dataset == "bond_valuation":
            date_header, raw_date = _field(original, "估值日期", "估值日", "成交日期", "交易日期", "日期")
        stamp = iso_date(raw_date) if raw_date else None
        if dataset not in ("bond_profiles", "fund_profiles") and (
            stamp is None or stamp < start or stamp > end
        ):
            raise SourceError("ifind", "date_contract", "iFinD 返回日期不在明确请求区间内")
        _, name = _field(original, "证券简称", "债券简称", "基金简称", "指数简称", "证券名称", "债券名称", "名称")
        row: dict[str, Any] = {
            "symbol": symbol, "native_symbol": security or params.get("native_symbol"),
            "name": name or None, "date": stamp, "source": "ifind",
            "source_fields": original, "indicators_params": indicator_params,
            "source_url": "https://www.51ifind.com/", "market": params.get("market"),
        }
        if dataset in ("bond_profiles", "fund_profiles"):
            row["asset_type"] = "bond" if dataset == "bond_profiles" else "fund"
            row["type"] = _field(original, "基金类型", "基金分类", "债券类型", "债券分类", "券种")[1] or None
            if dataset == "bond_profiles":
                row.update(_bond_terms(original))
                row["terms_effective_date"] = iso_date(_field(original, "债券条款生效日", "起息日")[1])
            output.append(row)
            continue
        if dataset == "daily":
            close_header, close = _field(original, "收盘价", "收盘点数", "收盘点位", "收盘")
            if not close_header or numeric(close) is None:
                raise SourceError("ifind", "invalid_data", "iFinD 日线缺少实际收盘字段")
            row.update({key: numeric(_field(original, label)[1]) for key, label in (
                ("open", "开盘价"), ("high", "最高价"), ("low", "最低价"),
            )})
            row.update({"close": numeric(close), "volume": None, "amount": None,
                        "price_basis": "source_reported_unverified_adjustment", "frequency": "daily"})
            row["unit"] = "index_points" if params.get("asset_type") == "index" else None
            row["currency"] = params.get("currency")
        elif dataset == "bond_valuation":
            header, value = _field(
                original, "中债估值到期收益率", "估值到期收益率", "成交到期收益率",
                "到期收益率", "估价收益率", "中债估值收益率",
            )
            rate = numeric(value)
            if rate is None or not ("%" in header or "百分" in header):
                raise SourceError("ifind", "unit", "iFinD 债券收益率缺少明确百分数单位")
            row.update(_bond_terms(original))
            row.update({"value": rate / 100, "unit": "ratio", "raw_yield_percent": rate, "asset_type": "bond"})
            if "到期收益率" in header:
                row.update(yield_type="ytm", yield_to_maturity_ratio=rate / 100)
            if header.startswith(("中债估值", "估值到期收益率", "估价收益率")):
                publisher = _field(original, "估值编制方", "估值机构")[1]
                publishers = {"中债": "ChinaBond", "中债金融估值中心": "ChinaBond",
                              "中债金融估值中心有限公司": "ChinaBond", "ChinaBond": "ChinaBond",
                              "中国外汇交易中心": "CFETS", "CFETS": "CFETS"}
                compiler = publishers.get(publisher)
                if header.startswith("中债估值"):
                    compiler = "ChinaBond" if not publisher or compiler == "ChinaBond" else None
                row.update(valuation_kind="valuation", valuation_provider=compiler)
                if date_header.startswith(("估值日期", "估值日")):
                    row["date_role"] = "bond_valuation_date"
            elif header.startswith("成交到期收益率"):
                row["valuation_kind"] = "transaction"
            if row.get("valuation_kind"):
                row["record_id"] = "|".join((symbol, stamp, row["valuation_kind"],
                                              row.get("valuation_provider") or "", row.get("yield_type") or ""))
        elif dataset == "fund_nav":
            header, value = _field(original, "单位净值", "基金单位净值")
            if numeric(value) is None:
                raise SourceError("ifind", "invalid_data", "iFinD 基金净值字段不可用")
            row.update({"value": numeric(value), "unit_nav": numeric(value),
                        "unit": "source_currency/share", "currency": params.get("currency"),
                        "asset_type": "fund", "frequency": "daily"})
        elif dataset == "series":
            column = params.get("value_column")
            unit = params.get("unit")
            if not column or not unit or column not in original:
                raise SourceError("ifind", "unit", "宏观序列需配置核实过的原始数值列和单位")
            value = numeric(original[column])
            if value is None:
                continue
            row.update({"value": value, "unit": unit, "frequency": params.get("frequency"),
                        "asset_type": "series"})
        output.append(row)
    return output


class IfindProvider(ResearchProvider):
    name = "ifind"
    minimum_interval = 0.5
    datasets = ("capabilities", "daily", "bond_profiles", "bond_valuation", "fund_profiles", "fund_nav", "series")

    def __init__(self, config: dict[str, Any] | None = None, **kwargs: Any) -> None:
        super().__init__(config, **kwargs)
        self._sessions: dict[str, tuple[str, dict[str, str]]] = {}
        self._request_id = 0

    def _connection(self, server: str) -> tuple[str, dict[str, str]]:
        url = str(self.config.get("mcp_url") or "")
        headers = {"Accept": "application/json, text/event-stream"}
        if url:
            authorization = resolve_secret(self.config, "authorization")
            if authorization:
                headers["Authorization"] = authorization
        else:
            configured_path = self.config.get("mcp_config_path")
            if not configured_path:
                raise SourceError(self.name, "credential", "请配置已有 iFinD MCP 配置文件引用或服务地址")
            try:
                document = tomllib.loads(Path(str(configured_path)).expanduser().read_text())
                selected = document.get("mcp_servers", {})[server]
                url = str(selected.get("url") or "")
                headers.update({str(k): str(v) for k, v in selected.get("http_headers", {}).items()})
            except (OSError, KeyError, ValueError, TypeError):
                raise SourceError(self.name, "credential", "所选 iFinD MCP 私有配置引用不可用") from None
        if not url.startswith("https://"):
            raise SourceError(self.name, "credential", "iFinD MCP 服务须配置 HTTPS 地址")
        return url, headers

    def _rpc(self, server: str, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if server not in self._sessions:
            url, headers = self._connection(server)
            self._request_id += 1
            response = self.request("POST", url, headers=headers, json={
                "jsonrpc": "2.0", "id": self._request_id, "method": "initialize", "params": {
                    "protocolVersion": "2024-11-05", "capabilities": {},
                    "clientInfo": {"name": "PBCIO research adapter", "version": "0.5.0"},
                },
            })
            result = parse_mcp_response(response.text).get("result", {})
            if not isinstance(result, dict) or not result.get("protocolVersion"):
                raise SourceError(self.name, "mcp", "iFinD MCP 未完成协议初始化")
            headers["MCP-Protocol-Version"] = str(result["protocolVersion"])
            if response.headers.get("Mcp-Session-Id"):
                headers["Mcp-Session-Id"] = response.headers["Mcp-Session-Id"]
            self.request("POST", url, headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
            self._sessions[server] = (url, headers)
        url, headers = self._sessions[server]
        self._request_id += 1
        response = self.request("POST", url, headers=headers, json={
            "jsonrpc": "2.0", "id": self._request_id, "method": method, "params": params,
        })
        result = parse_mcp_response(response.text).get("result")
        if not isinstance(result, dict):
            raise SourceError(self.name, "mcp", "iFinD MCP 结果结构无效")
        return result

    def fetch(self, dataset: str, params: dict[str, Any] | None = None) -> FetchResult:
        if self.config.get("http_api") is True:
            return IfindHttpProvider(self.config, client=self._client).fetch(dataset, params)
        params = dict(params or {})
        if dataset not in self.datasets:
            raise SourceError(self.name, "unsupported", "iFinD 数据集未注册")
        mapping = {**_SERVERS, **(self.config.get("server_mapping") or {})}
        if dataset == "capabilities":
            server = str(params.get("server") or self.config.get("server") or mapping["index"])
            result = self._rpc(server, "tools/list", {})
            return self.result(result.get("tools") or [], server=server, connection_state="initialized")
        symbol = str(params.get("symbol") or "")
        asset_type = str(params.get("asset_type") or "stock")
        if dataset == "daily":
            is_index = asset_type == "index"
            domain, tool = ("index", "index_data") if is_index else ("global_stock", "global_stock_quotes")
            fields = "日频不复权开盘价、最高价、最低价、收盘价及各字段单位"
        elif dataset.startswith("bond_"):
            domain = "bond"
            tool = "bond_basic_info" if dataset == "bond_profiles" else "bond_market_data"
            fields = (
                "债券代码、名称、发行人、债券分类、起息日、票面利率（%）、债项评级、票息类型与含权状态"
                if dataset == "bond_profiles" else
                "指定估值日的估值到期收益率（%）、估值编制方、计价币种、剩余期限（年）、票息类型、是否含权和债项评级。请独立标明估值日期，不以成交收益率替代"
            )
        elif dataset.startswith("fund_"):
            domain = "fund"
            tool = "get_fund_profile" if dataset == "fund_profiles" else "get_fund_market_performance"
            fields = "基金代码、名称、分类、基金经理及费用" if dataset == "fund_profiles" else "每日单位净值及币种"
        else:
            domain, tool, fields = "edb", "get_edb_data", str(params.get("indicator_name") or "")
        tool = str(params.get("tool") or tool)
        if tool not in _TOOLS:
            raise SourceError(self.name, "input", "该工具未列入已核实的只读取数范围")
        start = iso_date(params.get("start_date") or params.get("date"))
        end = iso_date(params.get("end_date") or params.get("date"))
        period = f"{start} 至 {end}" if start and end else "当前已披露"
        query = str(params.get("query") or (
            f"查询 {params.get('native_symbol') or symbol} {period} 的 {fields}。"
            "请返回原证券代码和实际数据日期的逐日表格。历史指标参数必须采用上述明确起止日期，不能使用最新或其他相对日期。"
        ))
        server = str(params.get("server") or mapping[domain])
        result = self._rpc(server, "tools/call", {"name": tool, "arguments": {"query": query}})
        data = unwrap_ifind_result(result)
        rows = normalize_ifind_table(data, dataset, params)
        return self.result(rows, server=server, tool=tool, request_date_range=[start, end],
                           original_indicator_parameters=data.get("indicators_params") or {})
