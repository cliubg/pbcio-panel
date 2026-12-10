"""Assistant tools use the same research services as the visible pages."""
from __future__ import annotations

from typing import Any

from .service import get_service
from .store import read_json


def _service(ctx):
    if ctx.data_dir is None:
        raise ValueError("研究数据目录未就绪")
    return get_service(ctx.data_dir, ctx.repo)


def research_catalog(args: dict, ctx) -> dict:
    return _service(ctx).catalog(
        q=str(args.get("query", "")), market=str(args.get("market", "")),
        asset_type=str(args.get("asset_type", "")), category=str(args.get("category", "")),
        operation=str(args.get("operation", "")),
        investment=str(args.get("investment", "")), exchange=str(args.get("exchange", "")), security_type=str(args.get("security_type", "")), common_only=bool(args.get("common_only", False)),
        invest_type=str(args.get("invest_type", "")),
        limit=max(1, min(int(args.get("limit", 25)), 100)),
    )


def research_data(args: dict, ctx) -> dict:
    return _service(ctx).observations(
        str(args["dataset"]), str(args.get("symbol", "")), source=str(args.get("source", "")),
        start=str(args.get("start_date", "")), end=str(args.get("end_date", "")),
        limit=max(1, min(int(args.get("limit", 30)), 200)),
        filters={key: args[key] for key in ("table", "period_end", "period_start", "currency", "accession", "form", "term_years", "manager_as_of", "source_share_class") if key in args},
    )


def research_analysis(args: dict, ctx) -> dict:
    service = _service(ctx)
    start, end = str(args.get("start_date", "")), str(args.get("end_date", ""))
    kind = args["kind"]
    if kind == "technical":
        return service.technical(str(args["symbol"]), start, end)
    if kind == "comparison":
        return service.compare(list(args["symbols"]), start, end, str(args.get("dataset", "daily")))
    if kind == "credit_spread":
        return service.spread(str(args["credit_symbol"]), str(args["benchmark_symbol"]), float(args.get("term_years", 3)), start, end, float(args["benchmark_term_years"]) if args.get("benchmark_term_years") is not None else None)
    if kind == "bond_spread":
        return service.bond_spread(str(args["symbol"]), str(args["benchmark_symbol"]), start, end)
    if kind == "futures_basis":
        return service.basis(str(args["contract"]), str(args["spot"]), str(args["expiry_date"]), start, end)
    if kind == "futures_matrix":
        return service.futures_matrix(str(args["product"]), str(args["as_of"]))
    if kind == "financial_metrics":
        return service.financial_metrics(str(args["symbol"]), str(args["period_end"]), str(args["currency"]), str(args.get("accession", "")), str(args.get("period_start", "")))
    if kind == "fund_performance":
        return service.fund_performance(str(args["symbol"]), str(args["benchmark_symbol"]), start, end)
    raise ValueError("未登记的研究计算")


def research_status(args: dict, ctx) -> dict:
    from app.data_providers import custom

    service = _service(ctx)
    configuration = service.sources()
    research_config = service.config()
    return {
        "coverage": service.store.coverage(),
        "favorites": list(research_config.get("favorites", [])),
        "price_reminders": service.reminders(),
        "jobs": service.jobs.list(max(1, min(int(args.get("limit", 10)), 30))),
        "sources": configuration["sources"], "routes": configuration["routes"],
        "native_sources": [
            {key: plugin.get(key) for key in ("name", "display_name", "datasets", "available", "can_test")}
            for plugin in custom.list_plugins() if plugin.get("origin") == "builtin"
        ],
        "schedules": configuration["schedules"],
        "route_events": read_json(service.store.root / "route_events.json", [])[-20:],
        "selected_job": service.jobs.get(str(args["job_id"])) if args.get("job_id") else None,
    }


def route_preview(args: dict, ctx) -> dict:
    from .routing import preview

    return preview(_service(ctx), **{key: args[key] for key in ("dataset", "source", "symbol", "scope") if key in args})


def route_apply(args: dict, ctx) -> dict:
    from .routing import apply

    return {**apply(_service(ctx), **{key: args[key] for key in ("dataset", "source", "symbol", "scope", "preview_token", "acknowledge_changes", "update_schedule") if key in args}), "action_ok": True}


def route_rollback(args: dict, ctx) -> dict:
    from .routing import rollback

    return {**rollback(_service(ctx), str(args["event_id"])), "action_ok": True}


def source_toggle(args: dict, ctx) -> dict:
    return {**_service(ctx).configure_source(str(args["source"]), {}, bool(args["enabled"])), "action_ok": True}


def schedule_update(args: dict, ctx) -> dict:
    service = _service(ctx)
    plans = service.config()["schedules"]
    selected = next((plan for plan in plans if plan.get("id") == args["plan_id"]), None)
    if selected is None:
        raise ValueError("未找到指定更新计划")
    if "enabled" in args:
        selected["enabled"] = bool(args["enabled"])
    if "interval_minutes" in args:
        selected["interval_minutes"] = int(args["interval_minutes"])
    return {**service.set_schedules(plans), "action_ok": True}


def retry_job(args: dict, ctx) -> dict:
    return {"job": _service(ctx).jobs.retry(str(args["job_id"])), "action_ok": True}


def research_sync(args: dict, ctx) -> dict:
    result = _service(ctx).submit(
        str(args["source"]), str(args["dataset"]), dict(args.get("params", {})), int(args.get("priority", 1)),
    )
    return {**result, "action_ok": True, "action": "research_sync"}


def research_favorite(args: dict, ctx) -> dict:
    return {
        **_service(ctx).favorite(str(args["symbol"]), bool(args.get("enabled", True))),
        "action_ok": True, "action": "research_favorite",
    }


def research_reminder(args: dict, ctx) -> dict:
    return {**_service(ctx).save_reminder(str(args["symbol"]), float(args["level"]), str(args["direction"]), reminder_id=str(args.get("reminder_id", "")), enabled=bool(args.get("enabled", True))), "action_ok": True}


def quant_status(args: dict, ctx) -> dict:
    from app.custom.pbcio_quant.service import QuantService

    service = QuantService(ctx.data_dir)
    strategies = service.list_strategies()
    summaries = []
    for item in strategies:
        summary = {key: item.get(key) for key in (
            "id", "name", "status", "runner_configured", "health", "last_inference_health",
            "input_as_of", "model_version", "reason", "schedule", "next_daily_at",
            "training_schedule", "metrics", "formal_accounts_enabled",
        )}
        summary["latest_signals"] = item.get("latest_signals", [])[:10]
        for key in ("latest_run", "latest_inference", "latest_training", "latest_model_change"):
            run = item.get(key) or {}
            summary[key] = {field: run.get(field) for field in ("id", "mode", "status", "finished_at", "error")}
        summary["paper_accounts"] = [
            {key: account.get(key) for key in ("id", "name", "account_kind", "is_account")}
            for account in item.get("paper_accounts", [])
        ]
        if item.get("formal_accounts_enabled"):
            paper = item.get("paper") or {}
            summary["formal_account_paper"] = {key: value for key, value in paper.items() if not isinstance(value, (list, dict))}
            summary["formal_account_paper"]["positions"] = paper.get("positions", [])[:10]
            summary["formal_account_paper"]["positions_count"] = len(paper.get("positions", []))
        summary["account_query_note"] = "关联账户的现金、持仓和权益请按 account_id 调用 research_quant_accounts；未启用正式接管时，推理研究结果不代表原台账。"
        summaries.append(summary)
    runs = service.list_runs(limit=max(1, min(int(args.get("limit", 10)), 30)))
    return {
        "strategies": summaries,
        "runs": [{key: row.get(key) for key in ("id", "strategy_id", "status", "mode", "error", "finished_at")} for row in runs],
    }


def quant_run(args: dict, ctx) -> dict:
    from app.custom.pbcio_quant.service import QuantService

    request = {key: value for key, value in args.items() if key in {"strategy_id", "mode", "date", "start_date", "end_date"}}
    return {
        "run": QuantService(ctx.data_dir).submit(request),
        "action_ok": True, "action": "research_quant_run",
    }


def quant_acknowledge(args: dict, ctx) -> dict:
    from app.custom.pbcio_quant.service import QuantService

    return QuantService(ctx.data_dir).acknowledge("DPM", {
        "run_id": str(args["run_id"]), "decision": str(args["decision"]),
        "selected_symbols": list(args.get("selected_symbols", [])), "note": str(args.get("note", "")),
        "test_only": False,
    })


def quant_history(args: dict, ctx) -> dict:
    from app.custom.pbcio_quant.service import QuantService

    return QuantService(ctx.data_dir).history(str(args["run_id"]), kind=str(args.get("kind", "signals")), start=str(args.get("start_date", "")), end=str(args.get("end_date", "")), symbol=str(args.get("symbol", "")), offset=max(0, int(args.get("offset", 0))), limit=max(1, min(200, int(args.get("limit", 50)))))


def quant_accounts(args: dict, ctx) -> dict:
    from app.custom.pbcio_quant.service import QuantService

    service = QuantService(ctx.data_dir)
    if args.get("account_id"):
        account = service.get_account(str(args["account_id"]))
        account.pop("legacy_state", None)
        paper = account.get("paper", {})
        for key in ("positions", "trades", "nav_history"):
            if isinstance(paper.get(key), list):
                paper.setdefault(key + "_count", len(paper[key]))
                paper[key + "_truncated"] = bool(paper.get(key + "_truncated")) or len(paper[key]) > 50
                paper[key] = paper[key][-50:]
        return {"account": account}
    result = service.list_accounts()
    return {"formal_enabled": result["formal_enabled"], "accounts": [{key: account.get(key) for key in ("id", "name", "strategies", "account_kind", "execution_policy", "assumptions", "history_runs", "is_account")} for account in result["accounts"]]}


def schemas() -> list[dict[str, Any]]:
    string = {"type": "string"}
    common = {"symbol": string, "start_date": string, "end_date": string}
    definitions = [
        ("research_source_toggle", "启停已在本机配置的研究来源，不传递或修改密钥。停用会暂停该来源直接更新计划，策略输入可能进入HALT并保留持仓；已存历史保留。", {"source": string, "enabled": {"type": "boolean"}}, ["source", "enabled"]),
        ("research_schedule_update", "修改已存在的研究更新计划启停或间隔。先读research_status取得真实plan_id；不会新建来源或改凭据。", {"plan_id": string, "enabled": {"type": "boolean"}, "interval_minutes": {"type": "integer", "minimum": 5}}, ["plan_id"]),
        ("research_retry_job", "重试指定失败或部分完成的真实研究任务，在途任务不会重复派发；返回实际任务ID后查research_status。", {"job_id": string}, ["job_id"]),
        ("research_route_preview", "预览页面读取主源切换：当前/目标来源、历史边界、缺口、价基及币种变化。只读，不会换源。先预览后调用research_route_apply。", {"dataset": string, "source": string, "symbol": string, "scope": {"type": "string", "enum": ["symbol", "us_stocks"]}}, ["dataset", "source"]),
        ("research_route_apply", "保存已经预览且有可用历史的读取主源。必须使用预览返回的preview_token；口径或范围变化需明确acknowledge_changes。update_schedule=true让已有路由计划跟随或创建该范围的每日更新；操作留痕，可回退。", {"dataset": string, "source": string, "symbol": string, "scope": {"type": "string", "enum": ["symbol", "us_stocks"]}, "preview_token": string, "acknowledge_changes": {"type": "boolean"}, "update_schedule": {"type": "boolean"}}, ["dataset", "source", "preview_token"]),
        ("research_route_rollback", "恢复指定变更之前的读取来源，并暂停该变更新增的计划。若来源已再次改变会拒绝覆盖。", {"event_id": string}, ["event_id"]),
        (
            "research_catalog",
            "查询PBCIO全部研究目录，支持美股个股/ADR/REIT、跨市场指数、公募基金和宏观序列。先取真实symbol和market，读取用research_data。基金源报投资方式可用invest_type等值筛选，选项见investment_types；字段出处见invest_type_provenance。operation_type_basis说明运作属性，投资方式依据invest_type。增强指数型、被动指数型与含糊的增强型分开，不按名称推断，也不替代category细分类。",
            {"query": string, "market": string, "asset_type": string, "category": string, "operation": string, "investment": string, "invest_type": string, "exchange": string, "security_type": string, "common_only": {"type": "boolean"}, "limit": {"type": "integer"}},
            [],
        ),
        (
            "research_data",
            "读取当前研究页面同一已发布数据。美股三表用financials/filings，基金细分类查fund_classifications，档案/经理/净值用fund_profiles/fund_managers/fund_nav。基金产品概要和人员变更原文用fund_filings，按公告送出日和主代码查。经理任职与离任日期分别读取，公告日不作为任职日。若净值有nav_canonical_symbol，两登记代码在证据有效日共用同一披露净值，场内成交价仍查daily。nav_registration_conflict表示同日登记记录有差异。货币基金用fund_money_yield，同码份额按source_share_class分别查询。income_per_10000为折算每万份收益，原披露收益和分母为source_income_amount和source_income_shares，七日年化为比例，呈现百分数时乘100。曲线用yield_curve并带term_years，金银汇率DXY油价用series，行情用daily。基金持仓fund_holdings按报告期带period_end，权重按不同分母解释。rows为限量明细，单标的summary反映完整筛选区间。返回原币、单位及来源。",
            {**common, "dataset": string, "source": string, "limit": {"type": "integer"},
             "manager_as_of": {"type": "string", "description": "基金经理任期观察日 YYYY-MM-DD，缺省为今天，独立于净值区间"},
             **{key: string for key in ("table", "period_end", "period_start", "currency", "accession", "form", "source_share_class")},
             "term_years": {"type": "number"}},
            ["dataset", "symbol"],
        ),
        (
            "research_analysis",
            "调用页面相同算法做技术价位、指数比较、信用/等级/期限利差、个券参考利差或期指贴水。个券用bond_spread，给页面的symbol、benchmark_symbol和日期窗，读取同日估值及插值依据。不得用成交收益率补算，缺失原因见gaps。挂牌合约比较用futures_matrix，须给product(IF/IH/IC/IM)和as_of(YYYY-MM-DD)。单合约历史用futures_basis，核对已归档的最后交易日和该品种对应的现货指数。期现需同日收盘。yield输入小数，利差输出bp。",
            {**common, "kind": {"type": "string", "enum": ["technical", "comparison", "credit_spread", "bond_spread", "futures_basis", "futures_matrix", "financial_metrics", "fund_performance"]},
             "product": string, "as_of": string,
             "symbols": {"type": "array", "items": string, "maxItems": 8},
             "credit_symbol": string, "benchmark_symbol": string, "term_years": {"type": "number"}, "benchmark_term_years": {"type": "number"},
             "contract": string, "spot": string, "expiry_date": string,
             "period_end": string, "period_start": string, "currency": string, "accession": string, "dataset": string},
            ["kind"],
        ),
        (
            "research_status",
            "查询PBCIO数据源、历史覆盖和更新任务状态。原生来源返回设置页的注册状态，单次试拉以页面的结果和试拉时点为准。使用date_role解释日期。目录record_last_date为档案字段（期货合约为上市日），用updated_at核对目录更新时间。行情时点使用对应行情数据最后观察日。返回脱敏配置。",
            {"limit": {"type": "integer"}, "job_id": string}, [],
        ),
        (
            "research_sync",
            "为PBCIO已启用的来源提交试拉或补数任务。具有写入副作用，按既有动作确认设置执行。提交成功仅表示排队，随后查research_status看实际结果。",
            {"source": string, "dataset": string, "params": {"type": "object"}, "priority": {"type": "integer"}}, ["source", "dataset"],
        ),
        (
            "research_favorite",
            "将真实研究symbol加入或移出跨市场关注，写入共享工作台配置并回读结果。",
            {"symbol": string, "enabled": {"type": "boolean"}}, ["symbol"],
        ),
        (
            "research_quant_status",
            "读取六套本地量化V3/V6/T5/DPM/STR/ETF_MACD的实际输入、模型、信号、模拟结果及运行回执，解释HALT和失败。",
            {"limit": {"type": "integer"}}, [],
        ),
        (
            "research_reminder", "为已发布真实日线的研究标的设置或暂停价格提醒，使用当前原币及价基，下一条实际日线更新开始检查。同日防重复，监控中心可查。遵循既有动作确认设置。",
            {"symbol": string, "level": {"type": "number", "exclusiveMinimum": 0}, "direction": {"type": "string", "enum": ["gte", "lte"]}, "reminder_id": string, "enabled": {"type": "boolean"}}, ["symbol", "level", "direction"],
        ),
        (
            "research_quant_run",
            "为已登记的六套本机量化提交信号推理、历史回放或支持的重训候选。按既有动作确认设置执行，回读实际任务状态。只读查询先用research_quant_status。",
            {"strategy_id": string, "mode": {"type": "string", "enum": ["infer", "replay", "train", "refresh"]},
             "date": string, "start_date": string, "end_date": string}, ["strategy_id", "mode"],
        ),
        (
            "research_quant_acknowledge", "记录DPM当期研究信号的人工决定，绑定实际信号与输入/模型版本。必须人工确认，不受普通动作免确认设置影响。仅写确认台账，不生成成交，不代表用户已买卖。查研究运行结果后使用真实run_id及该信号列表中的标的。",
            {"run_id": string, "decision": {"type": "string", "enum": ["confirm", "reject", "defer"]}, "selected_symbols": {"type": "array", "items": string}, "note": string}, ["run_id", "decision"],
        ),
        (
            "research_quant_history", "从策略真实完整历史表分页查信号、模拟成交或净值；按日期与代码筛选，核total/complete_source和实际策略口径，不用JSON预览代替全表。",
            {**common, "run_id": string, "kind": {"type": "string", "enum": ["signals", "trades", "nav"]}, "offset": {"type": "integer"}, "limit": {"type": "integer"}}, ["run_id"],
        ),
        ("research_quant_accounts", "读取原在用模拟台账、共享引擎演练账与历史研究曲线。遵循每个账户的assumptions，不把不含现金的原nav当账户总权益，不把ETF同日回溯研究曲线当可执行成交绩效；不同账户不合并。", {"account_id": string}, []),
    ]
    return [{
        "type": "function",
        "function": {"name": name, "description": description, "parameters": {"type": "object", "properties": properties, "required": required}},
    } for name, description, properties, required in definitions]


HANDLERS = {
    "research_source_toggle": source_toggle,
    "research_schedule_update": schedule_update,
    "research_retry_job": retry_job,
    "research_route_preview": route_preview,
    "research_route_apply": route_apply,
    "research_route_rollback": route_rollback,
    "research_catalog": research_catalog,
    "research_data": research_data,
    "research_analysis": research_analysis,
    "research_status": research_status,
    "research_sync": research_sync,
    "research_favorite": research_favorite,
    "research_reminder": research_reminder,
    "research_quant_status": quant_status,
    "research_quant_run": quant_run,
    "research_quant_acknowledge": quant_acknowledge,
    "research_quant_history": quant_history,
    "research_quant_accounts": quant_accounts,
}


def _snapshot_handler(handler):
    def execute(args, ctx):
        snapshot = getattr(ctx, "research_snapshot", None)
        if snapshot is None:
            return handler(args, ctx)
        with _service(ctx).store.read_snapshot(snapshot):
            result = handler(args, ctx)
            return {**result, "research_generation": snapshot["generation"]}

    return execute


for _query in ("research_catalog", "research_data", "research_analysis"):
    HANDLERS[_query] = _snapshot_handler(HANDLERS[_query])
