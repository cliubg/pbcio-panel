"""Public fund directory, disclosed manager tenures, and observed NAV from Fuyao."""

from __future__ import annotations

import re
from calendar import monthrange
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.market_time import cn_today

from .base import SourceError, iso_date, numeric

_TZ = ZoneInfo("Asia/Shanghai")
_ASSET_TYPES = ("fund-otc", "fund-etf", "fund-lof", "fund-reits")
_MARKET_TYPES = {"fund-otc": "OTC", "fund-etf": "E", "fund-lof": "LOF", "fund-reits": "REIT"}
_FUND_CODE = re.compile(r"[A-Z0-9][A-Z0-9_-]{0,31}\.(?:OF|SH|SZ)")
_STANDARD_SHARE_CODE = re.compile(r"\d{6}\.(?:OF|SH|SZ)")
_PAGE_SIZE = 10_000
_DIRECTORY = "/api/meta/tickers/list"
_PROFILE = "/api/fund/profile/detail"
_NAV = "/api/fund/performance/nav"
_API = "https://fuyao.aicubes.cn"


def _local_date(value) -> str | None:
    raw = numeric(value)
    if raw is None or raw <= 0:
        return None
    try:
        return datetime.fromtimestamp(raw / 1000, _TZ).date().isoformat()
    except (ValueError, OSError, OverflowError):
        return None


def fetch_fund_data(query, dataset: str, params: dict) -> tuple[list[dict], dict]:
    if dataset == "catalog":
        return _directory(query)
    symbol = str(params.get("symbol") or "").upper().strip()
    if not _FUND_CODE.fullmatch(symbol):
        raise SourceError("fuyao", "input", "请填写包含 .OF、.SH 或 .SZ 的境内基金代码")
    if dataset == "fund_nav":
        return _nav(query, symbol, params)
    return _profile(query, dataset, symbol)


def _directory(query) -> tuple[list[dict], dict]:
    entries = []
    seen = set()
    for offset in range(0, 100_000, _PAGE_SIZE):
        payload = query(_DIRECTORY, {
            "asset_type": ",".join(_ASSET_TYPES), "limit": _PAGE_SIZE, "offset": offset,
        })
        page = payload["item"]
        if len(page) > _PAGE_SIZE or any(not isinstance(row, dict) for row in page):
            raise SourceError("fuyao", "invalid_data", "Fuyao 公募目录的分页响应无效")
        for raw in page:
            symbol = str(raw.get("thscode") or "").upper()
            leaf = raw.get("asset_type")
            if not _FUND_CODE.fullmatch(symbol) or leaf not in _ASSET_TYPES or symbol in seen:
                raise SourceError("fuyao", "identity", "Fuyao 公募目录出现重复代码或非本范围份额")
            seen.add(symbol)
            entries.append({"symbol": symbol, "native_symbol": raw["thscode"], "name": raw.get("name"),
                            "market": "CN", "asset_type": "fund", "source_market": _MARKET_TYPES[leaf],
                            "asset_type_reported": leaf, "exchange": raw.get("exchange"),
                            "identifier_kind": "share_code" if _STANDARD_SHARE_CODE.fullmatch(symbol) else "provider_extended",
                            "date": iso_date(raw.get("list_date")), "catalog_end_date": iso_date(raw.get("end_date")),
                            "currency": raw.get("currency"), "source_url": _API + _DIRECTORY})
        if len(page) < _PAGE_SIZE:
            return entries, {"replace_source": True, "scope": {"asset_type": "fund"},
                             "identity_basis": "fuyao_full_share_directory", "pages": offset // _PAGE_SIZE + 1}
    raise SourceError("fuyao", "partial", "Fuyao 公募目录未结束分页，保留上次完整目录")


def _profile(query, dataset: str, symbol: str) -> tuple[list[dict], dict]:
    data = query(_PROFILE, {"thscode": symbol})
    items = data["item"]
    if len(items) != 1 or not isinstance(items[0], dict) or items[0].get("thscode") != symbol:
        raise SourceError("fuyao", "identity", "Fuyao 没有返回所选基金份额的唯一档案")
    raw = items[0]
    as_of = _local_date(data.get("timestamp")) or cn_today().isoformat()
    common = {"symbol": symbol, "date": as_of, "market": "CN", "source_url": _API + _PROFILE}
    if dataset == "fund_profiles":
        return [{**common, "name": raw.get("fund_name"), "asset_type": "fund",
                 "native_symbol": raw["thscode"], "management": raw.get("mgmt_name"),
                 "manager_name": raw.get("manager_name"), "company_id": raw.get("company_id"),
                 "found_date": _local_date(raw.get("estab_date")), "date_role": "profile_as_of",
                 "rate_info": raw.get("rate_info")}], {"profile_as_of": as_of}

    current_names = set(re.split(r"[,，、;/；\s]+", str(raw.get("manager_name") or "")))
    rows = []
    managers = raw.get("manager_info") or []
    if not isinstance(managers, list):
        raise SourceError("fuyao", "invalid_data", "Fuyao 经理任期列表格式无效")
    for item in managers:
        if not isinstance(item, dict):
            continue
        manager_id = str(item.get("manager_id") or "")
        name = str(item.get("manager_name") or "").strip()
        started = _local_date(item.get("start_date_ms"))
        ended = _local_date(item.get("end_date_ms"))
        if manager_id and name and started:
            temporal = "ended" if ended and ended < as_of else "current" if name in current_names else "unverified"
            rows.append({**common, "name": name, "manager_name": name, "manager_id": manager_id,
                         "begin_date": started, "end_date": ended, "temporal_status": temporal,
                         "profile_as_of": as_of, "record_id": f"{symbol}|{manager_id}|{started}"})
    return rows, {"profile_as_of": as_of}


def _nav(query, symbol: str, params: dict) -> tuple[list[dict], dict]:
    today = cn_today()
    start = iso_date(params.get("start_date") or params.get("date") or (today - timedelta(days=7)))
    end = iso_date(params.get("end_date") or params.get("date") or today)
    if not start or not end or start > end:
        raise SourceError("fuyao", "input", "请填写有效的基金净值观察日期")
    first_day = date.fromisoformat(start)
    vendor_range = "week" if first_day >= today - timedelta(days=7) else next(
        (name for months, name in ((1, "month"), (3, "tmonth"), (6, "hyear"), (12, "year"),
                                    (24, "twoyear"), (36, "tyear"), (60, "fyear"))
         if first_day >= _months_earlier(today, months)),
        None,
    )
    if not vendor_range:
        raise SourceError("fuyao", "coverage", "Fuyao 基金净值查询覆盖过去五个自然年")
    data = query(_NAV, {"thscode": symbol, "range": vendor_range, "nav_type": "unit,adj"})
    if data.get("thscode") not in (None, symbol):
        raise SourceError("fuyao", "identity", "Fuyao 返回基金净值的代码与请求不一致")
    rows = []
    seen = set()
    for raw in data["item"]:
        if not isinstance(raw, dict):
            raise SourceError("fuyao", "invalid_data", "Fuyao 基金净值记录格式无效")
        day = _local_date(raw.get("nav_date"))
        if not day or day in seen:
            raise SourceError("fuyao", "date_contract", "Fuyao 未提供唯一的净值观察日")
        seen.add(day)
        value = numeric(raw.get("unit_nav"))
        if start <= day <= min(end, today.isoformat()) and value is not None and value > 0:
            currency = raw.get("currency")
            rows.append({"symbol": symbol, "date": day, "market": "CN", "asset_type": "fund",
                         "value": value, "unit_nav": value, "adj_nav": numeric(raw.get("adj_nav")),
                         "adjusted_nav_basis": "source_reported_adjusted_nav", "currency": currency,
                         "unit": f"{currency}/share" if currency else "source_currency/share",
                         "date_role": "fund_nav_date", "source_url": _API + _NAV,
                         "original_fields": raw, "record_id": f"{symbol}|{day}"})
    return rows, {"observation_kind": "fund_nav_date", "provider_window": vendor_range,
                  "requested_window": [start, end]}


def _months_earlier(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    month += 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))
