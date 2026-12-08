"""Reviewable source changes over already-published data; no implicit failover."""
from __future__ import annotations

import hashlib
import json
import uuid

from .store import now_iso, read_json, write_json


def preview(service, *, dataset: str, source: str, symbol: str = "", scope: str = "symbol") -> dict:
    from app.data_providers.pbcio import configured_datasets

    specs = {item["name"]: item for item in service.source_specs()}
    if dataset not in specs.get(source, {}).get("datasets", []):
        raise ValueError("该来源不支持所选数据集")
    if dataset in {"catalog", "issuer_reference", "fund_classifications", "futures_contracts", "capabilities"}:
        raise ValueError("目录按发布者维护，请在来源配置管理；不通过行情读取路由切换")
    if scope not in {"symbol", "us_stocks"} or (scope == "us_stocks" and dataset != "daily"):
        raise ValueError("读取范围无效")
    if scope == "symbol" and not symbol.strip():
        raise ValueError("请填写具体标的或序列代码")
    config = service.config()
    key = dataset + ":" + ("US" if scope == "us_stocks" else symbol)
    providers = service.store.manifest()["datasets"].get(dataset, {})
    entries = providers.get(source, {})
    saved = config["sources"].get(source, {})
    if dataset not in configured_datasets(source, saved.get("config", {})):
        raise ValueError("该来源的当前连接方式不支持所选数据")
    health = read_json(service.store.root / "source_health" / f"{source}.json", {}).get(dataset, {})
    warnings = []
    semantic_block = False
    previous_route = config["routes"].get(key)
    current_rows, target_rows = [], []
    if scope == "symbol":
        current = service.observations(dataset, symbol, limit=2)
        target = service.observations(dataset, symbol, source=source, limit=2)
        current_rows, target_rows = current["rows"], target["rows"]
        previous_source = current.get("source")
        affected, available = 1, int(bool(target_rows))
        first_date = entries.get(symbol, {}).get("first_date")
        if dataset in {"fund_nav", "fund_money_yield"}:
            first_date = target.get("summary", {}).get("start_date") or first_date
        last_date = target_rows[-1].get("date") if target_rows else None
        sample_before, sample_after = (current_rows[-1] if current_rows else {}), (target_rows[-1] if target_rows else {})
        changed = {field: {"before": sample_before.get(field), "after": sample_after.get(field)}
                   for field in ("price_basis", "currency", "unit")
                   if sample_before.get(field) != sample_after.get(field) and (sample_before.get(field) or sample_after.get(field))}
        if dataset == "daily":
            fields = {"open": "开盘", "high": "最高", "low": "最低", "close": "收盘", "volume": "成交量", "amount": "成交额"}
            before_fields = [label for field, label in fields.items() if sample_before.get(field) is not None]
            after_fields = [label for field, label in fields.items() if sample_after.get(field) is not None]
            if before_fields != after_fields:
                changed["available_fields"] = {"before": before_fields, "after": after_fields}
        elif dataset == "fund_nav":
            fields = {"unit_nav": "单位净值", "accum_nav": "累计净值", "adj_nav": "复权净值"}
            before_fields = [label for field, label in fields.items() if sample_before.get(field) is not None]
            after_fields = [label for field, label in fields.items() if sample_after.get(field) is not None]
            if before_fields != after_fields:
                changed["available_fields"] = {"before": before_fields, "after": after_fields}
            if target_rows and not any(row.get("adj_nav") is not None for row in target_rows):
                warnings.append("该区间未取到复权净值。单位净值与累计净值仍可查看，基金收益比较需复权净值。")
        if changed:
            warnings.append("来源的价格调整、币种或单位不同，切换后将整段读取所选来源，不拼接旧来源历史。")
        if dataset == "fund_assets" and target_rows and not any(row.get("asset_data_kind") == "net_asset_value" or row.get("net_asset") is not None for row in target_rows):
            semantic_block = True
            warnings.append("该来源返回基金份额数，不是净资产，不能替换基金规模的读取来源。")
        if dataset == "daily" and changed:
            warnings.append("已保存的价格提醒继续使用保存时的来源与价基，请另行检查提醒阈值。")
    else:
        symbols = [row["symbol"] for row in service.catalog(market="US", asset_type="stock", limit=100000)["items"]
                   if dataset + ":" + row["symbol"] not in config["routes"]]
        affected = len(symbols)
        available = sum(symbol in entries for symbol in symbols)
        previous_source = previous_route
        first_date = min((entries[symbol].get("first_date") or "" for symbol in symbols if symbol in entries), default=None)
        last_date = min((entries[symbol].get("latest_observed_date") or entries[symbol].get("last_date") or "" for symbol in symbols if symbol in entries), default=None)
        changed = {}
        warnings.append("仅改变美股个股默认来源，已有逐标的例外继续保留。覆盖数只证明已有序列，不证明每只证券历史完整。")
        if previous_source != source:
            changed = {"scope": {"before": previous_source, "after": source}}
            warnings.append("全市场变更影响多只股票，需逐标的完成口径验证；本次预览不代表全市场同口径备源已验收。")
    if not saved.get("enabled"):
        warnings.append("该来源尚未启用，先在来源配置保存并完成试拉。")
    unavailable = health.get("error_category") in {"permission", "quota", "auth", "authentication"}
    if unavailable:
        warnings.append("最近真实试拉存在权限或额度错误，先解决并重新试拉。")
    if not available or available < affected:
        warnings.append("目标范围尚缺该来源的已发布历史，请先补数；当前来源保持不变。")
    identity = {"key": key, "source": source, "routes": config["routes"], "target_entries": entries,
                "enabled": saved.get("enabled"), "health": health}
    token = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return {"key": key, "dataset": dataset, "symbol": symbol, "scope": scope,
            "previous_route": previous_route, "previous_source": previous_source, "target_source": source,
            "affected_entities": affected, "target_entities_with_history": available,
            "first_date": first_date, "last_date": last_date, "changes": changed, "warnings": warnings,
            "requires_acknowledgement": bool(changed), "can_apply": bool(affected and affected == available and saved.get("enabled") and not unavailable and not semantic_block),
            "preview_token": token}


def apply(service, *, preview_token: str, acknowledge_changes: bool = False, update_schedule: bool = True, **request) -> dict:
    with service._lock:
        proposal = preview(service, **request)
        if proposal["preview_token"] != preview_token:
            raise ValueError("来源、配置或历史在预览后发生变化，请重新预览")
        if not proposal["can_apply"]:
            raise ValueError("目标来源尚未通过可用历史与启用状态检查")
        if proposal["requires_acknowledgement"] and not acknowledge_changes:
            raise ValueError("请先确认预览中列出的口径或范围变化")
        config = service.config()
        created_plan = None
        if update_schedule:
            is_us_stock = proposal["scope"] == "us_stocks" or any(row["symbol"] == proposal["symbol"] for row in service.catalog(q=proposal["symbol"], market="US", asset_type="stock", limit=100)["items"])
            follows_routes = any(plan.get("enabled") and plan.get("request", {}).get("dataset") == proposal["dataset"]
                                 and plan["request"].get("params", {}).get("follow_routes")
                                 and plan["request"]["params"].get("market") == "US"
                                 and plan["request"]["params"].get("asset_type", "stock") == "stock" and is_us_stock
                                 for plan in config["schedules"])
            exact_plan = any(plan.get("enabled") and plan.get("request", {}).get("source") == proposal["target_source"]
                             and plan["request"].get("dataset") == proposal["dataset"]
                             and plan["request"].get("params", {}).get("symbol") == proposal["symbol"]
                             for plan in config["schedules"])
            if not follows_routes and not exact_plan:
                if len(config["schedules"]) >= 100:
                    raise ValueError("更新计划已达上限，请先整理计划再切换并创建更新")
                params = {"all_symbols": True, "follow_routes": True, "market": "US", "asset_type": "stock", "rolling_days": 7} if proposal["scope"] == "us_stocks" else {"symbol": proposal["symbol"], "rolling_days": 7}
                created_plan = {"id": "route-" + uuid.uuid4().hex, "name": "主源更新 " + proposal["key"], "enabled": True, "interval_minutes": 1440, "priority": 2 if proposal["scope"] == "us_stocks" or proposal["symbol"].endswith(".US") else 0,
                                "request": {"source": proposal["target_source"], "dataset": proposal["dataset"], "params": params}}
                config["schedules"].append(created_plan)
        event = {"id": uuid.uuid4().hex, "changed_at": now_iso(), "key": proposal["key"],
                 "previous_route": proposal["previous_route"], "previous_source": proposal["previous_source"],
                 "source": proposal["target_source"], "first_date": proposal["first_date"],
                 "last_date": proposal["last_date"], "changes": proposal["changes"], "status": "prepared", "created_schedule_id": created_plan["id"] if created_plan else None}
        path = service.store.root / "route_events.json"
        events = read_json(path, [])
        write_json(path, [*events[-199:], event], private=True)
        config["routes"][proposal["key"]] = proposal["target_source"]
        write_json(service.config_path, config, private=True)
        event["status"] = "applied"
        write_json(path, [*events[-199:], event], private=True)
        return {"saved": True, "routes": config["routes"], "event": event, "created_schedule": created_plan}


def rollback(service, event_id: str) -> dict:
    with service._lock:
        path = service.store.root / "route_events.json"
        events = read_json(path, [])
        event = next((row for row in events if row["id"] == event_id), None)
        if event is None or event.get("status") not in {"applied", "prepared"}:
            raise ValueError("未找到该次来源变更")
        config = service.config()
        if config["routes"].get(event["key"]) != event["source"]:
            raise ValueError("该路由已再次变更，不能覆盖之后的选择")
        if event["previous_route"] is None:
            config["routes"].pop(event["key"], None)
        else:
            config["routes"][event["key"]] = event["previous_route"]
        for plan in config["schedules"]:
            if plan.get("id") == event.get("created_schedule_id"):
                plan["enabled"] = False
        write_json(service.config_path, config, private=True)
        restored = {"id": uuid.uuid4().hex, "changed_at": now_iso(), "key": event["key"],
                    "previous_route": event["source"], "previous_source": event["source"],
                    "source": event["previous_route"], "rollback_of": event_id}
        write_json(path, [*events[-199:], restored], private=True)
        return {"saved": True, "routes": config["routes"], "event": restored}
