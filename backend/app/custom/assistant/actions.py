"""AI 助手动作工具确认闸门 — 写操作/重计算先经用户点按确认再执行。

动作工具(chat_service.execute 检测 ACTION_TOOLS 时挂闸门):
- create_signal_strategy: 写 user_data/custom_signals/*.json 并失效多层缓存
- run_backtest:           spawn 回测子进程(重计算, 占共享限流槽)
- add_to_watchlist:       修改用户自选列表
- sync_data:              触发数据补全后台任务(盘后管道/财务/分钟K扩展)

实现: 进程内 PendingRegistry, call_id → PendingAction(asyncio.Event)。
对话流(NDJSON)发出 action_confirm 事件后挂起等待; 前端确认卡 POST
/actions/{call_id}/decision 唤醒。决策超时视为拒绝(不执行), 注册表
条目回收。无跨进程/持久化需求 — 对话流与决策端点在同一 uvicorn 进程。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

# 须确认才能执行的工具名(工具实现在 tools.py / tool_catalog)。
ACTION_TOOLS: frozenset[str] = frozenset({
    "research_source_toggle", "research_schedule_update", "research_retry_job",
    "research_route_apply", "research_route_rollback",
    "research_quant_acknowledge",
    "research_reminder",
    "create_signal_strategy",
    "create_strategy",
    "run_backtest",
    "add_to_watchlist",
    "sync_data",
    "research_sync",
    "research_favorite",
    "research_quant_run",
})

# 确认卡展示元数据: label=动作名, risk=一句话影响说明。
ACTION_META: dict[str, dict[str, str]] = {
    "research_source_toggle": {"label": "启停已配置的数据源", "risk": "停用会暂停该来源直接更新，相关策略可能暂停买卖；原数据和凭据保留"},
    "research_schedule_update": {"label": "调整研究数据更新计划", "risk": "将按指定计划修改启停或更新间隔"},
    "research_retry_job": {"label": "重试研究取数任务", "risk": "将按原参数重试并保留执行回执，在途批次不会重复"},
    "research_route_apply": {"label": "切换研究页面主源与更新安排", "risk": "按已预览范围切换整段历史来源，并按选择创建或跟随自动更新，保留恢复记录"},
    "research_route_rollback": {"label": "恢复上次研究数据来源", "risk": "恢复指定范围原读取来源，并暂停该次切换创建的自动计划"},
    "research_quant_acknowledge": {"label": "记录 DPM 人工决定", "risk": "将记录本人对当期研究信号的决定与选定标的，只形成确认记录，不生成任何成交"},
    "research_reminder": {"label": "设置研究资产日线提醒", "risk": "按当前币种和价格口径保存提醒，实际日线更新后检查并在监控中心留痕"},
    "research_quant_run": {
        "label": "运行本地量化研究",
        "risk": "将按选定策略、输入与日期提交推理、回放或候选训练任务，并保留执行记录",
    },
    "research_sync": {
        "label": "同步研究数据",
        "risk": "将从选定数据源提交试拉或补数任务，结果进入共享研究数据",
    },
    "research_favorite": {
        "label": "修改跨市场关注",
        "risk": "将按选定标的更新工作台关注列表",
    },
    "create_signal_strategy": {
        "label": "创建自定义信号",
        "risk": "将在信号库写入一个新的信号定义并清空策略/指标缓存",
    },
    "create_strategy": {
        "label": "创建 AI 策略草稿",
        "risk": "将写入一个 ai_ 策略文件 (草稿态, 需你在策略页发布后才生效)",
    },
    "run_backtest": {
        "label": "运行策略回测",
        "risk": "将启动回测子进程, 占用共享计算资源, 可能需要数秒到数十秒",
    },
    "add_to_watchlist": {
        "label": "加入自选",
        "risk": "将修改你的自选列表",
    },
    "sync_data": {
        "label": "数据补全/同步",
        "risk": "将从外部数据源拉取数据并写入本地(后台执行, 耗时视网络而定; 已有任务会复用)",
    },
}

ACTION_TOOL_ORDER: tuple[str, ...] = (
    "research_source_toggle",
    "research_schedule_update",
    "research_retry_job",
    "research_route_apply",
    "research_route_rollback",
    "research_quant_acknowledge",
    "research_reminder",
    "research_sync",
    "research_favorite",
    "research_quant_run",
    "create_signal_strategy",
    "create_strategy",
    "run_backtest",
    "add_to_watchlist",
    "sync_data",
)


@dataclass(frozen=True)
class ActionSpec:
    action_id: str
    tool_name: str
    label: str
    risk: str
    confirmation: str
    idempotency: str
    preview_required: bool
    readback_tool: str
    readback_args: dict[str, str]
    receipt_target: str


def _action_spec(
    action_id: str,
    *,
    confirmation: str = "user_preference",
    idempotency: str,
    preview_required: bool = False,
    readback_tool: str,
    readback_args: dict[str, str] | None = None,
    receipt_target: str,
) -> ActionSpec:
    meta = ACTION_META[action_id]
    return ActionSpec(
        action_id=action_id,
        tool_name=action_id,
        label=meta["label"],
        risk=meta["risk"],
        confirmation=confirmation,
        idempotency=idempotency,
        preview_required=preview_required,
        readback_tool=readback_tool,
        readback_args=dict(readback_args or {}),
        receipt_target=receipt_target,
    )


ACTION_SPECS: dict[str, ActionSpec] = {
    "research_source_toggle": _action_spec(
        "research_source_toggle",
        idempotency="target_state_set",
        readback_tool="research_status",
        readback_args={"source": "<current>"},
        receipt_target="/research/sources",
    ),
    "research_schedule_update": _action_spec(
        "research_schedule_update",
        idempotency="plan_field_set",
        readback_tool="research_status",
        readback_args={"plan_id": "<resource_id>"},
        receipt_target="/research/tasks",
    ),
    "research_retry_job": _action_spec(
        "research_retry_job",
        idempotency="natural_job_dedupe",
        readback_tool="research_status",
        readback_args={"job_id": "<resource_id>"},
        receipt_target="/research/tasks",
    ),
    "research_route_apply": _action_spec(
        "research_route_apply",
        idempotency="preview_token_intent",
        preview_required=True,
        readback_tool="research_status",
        readback_args={"dataset": "<dataset>", "source": "<source>"},
        receipt_target="/research/sources",
    ),
    "research_route_rollback": _action_spec(
        "research_route_rollback",
        idempotency="event_id_intent",
        readback_tool="research_status",
        readback_args={"event_id": "<resource_id>"},
        receipt_target="/research/sources",
    ),
    "research_quant_acknowledge": _action_spec(
        "research_quant_acknowledge",
        confirmation="always",
        idempotency="run_decision_intent",
        readback_tool="research_quant_status",
        readback_args={"run_id": "<resource_id>"},
        receipt_target="/research/tracking",
    ),
    "research_reminder": _action_spec(
        "research_reminder",
        idempotency="reminder_resource_set",
        readback_tool="research_status",
        readback_args={"symbol": "<symbol>"},
        receipt_target="/research/stocks",
    ),
    "research_sync": _action_spec(
        "research_sync",
        idempotency="parameter_fingerprint_singleflight",
        readback_tool="research_status",
        readback_args={"job_id": "<resource_id>"},
        receipt_target="/research/tasks",
    ),
    "research_favorite": _action_spec(
        "research_favorite",
        idempotency="resource_set",
        readback_tool="research_status",
        readback_args={"symbol": "<symbol>"},
        receipt_target="/research/stocks",
    ),
    "research_quant_run": _action_spec(
        "research_quant_run",
        idempotency="strategy_mode_date_intent",
        readback_tool="research_quant_status",
        readback_args={"strategy_id": "<strategy_id>"},
        receipt_target="/research/tracking",
    ),
    "create_signal_strategy": _action_spec(
        "create_signal_strategy",
        idempotency="intent",
        readback_tool="list_signals",
        readback_args={"signal_id": "<resource_id>"},
        receipt_target="/signals",
    ),
    "create_strategy": _action_spec(
        "create_strategy",
        idempotency="intent_code_hash",
        readback_tool="list_strategies",
        readback_args={"strategy_id": "<resource_id>"},
        receipt_target="/screener",
    ),
    "run_backtest": _action_spec(
        "run_backtest",
        idempotency="parameter_fingerprint_intent",
        readback_tool="inline_result",
        readback_args={"run_id": "<resource_id>"},
        receipt_target="/backtest",
    ),
    "add_to_watchlist": _action_spec(
        "add_to_watchlist",
        idempotency="membership_set",
        readback_tool="get_watchlist",
        readback_args={"symbol": "<symbol>"},
        receipt_target="/watchlist",
    ),
    "sync_data": _action_spec(
        "sync_data",
        idempotency="kind_scope_table_singleflight",
        readback_tool="get_sync_status",
        readback_args={"kind": "<kind>"},
        receipt_target="/data",
    ),
}

# The registry above is the runtime authority. Keep ACTION_TOOLS as the
# compatibility export consumed by the existing execution and UI paths.
ACTION_TOOLS = frozenset(ACTION_SPECS)

ACTION_REQUIRED_CONTEXT: dict[str, tuple[str, ...]] = {
    "research_source_toggle": ("source",),
    "research_schedule_update": ("plan_id",),
    "research_retry_job": ("job_id",),
    "research_route_apply": ("dataset", "source"),
    "research_route_rollback": ("event_id",),
    "research_quant_acknowledge": ("run_id",),
    "research_reminder": ("symbol",),
    "research_sync": ("dataset", "source"),
    "research_favorite": ("symbol",),
    "research_quant_run": ("strategy_id",),
    "create_signal_strategy": (),
    "create_strategy": (),
    "run_backtest": ("strategy_id",),
    "add_to_watchlist": ("symbol",),
    "sync_data": ("kind",),
}

PAGE_ACTION_ALLOWLIST: dict[str, frozenset[str]] = {
    "asset.stock.detail": frozenset({
        "research_favorite",
        "research_reminder",
        "research_sync",
    }),
    "asset.index.detail": frozenset({
        "research_favorite",
        "research_reminder",
        "research_sync",
    }),
    "data.sources": frozenset({
        "research_source_toggle",
        "research_schedule_update",
        "research_route_apply",
        "research_route_rollback",
        "research_sync",
    }),
    "data.tasks": frozenset({
        "research_retry_job",
        "research_schedule_update",
    }),
    "strategy.library": frozenset({
        "research_quant_run",
    }),
    "strategy.tracking": frozenset({
        "research_quant_run",
        "research_quant_acknowledge",
    }),
    "asset.stock.catalog": frozenset(),
    "overview.home": frozenset(),
    "asset.stock.general": frozenset(),
    "asset.bond.research": frozenset(),
    "asset.fx.research": frozenset(),
    "asset.commodity.research": frozenset(),
    "asset.fund.research": frozenset(),
    "data.workspace": frozenset(),
    "data.coverage": frozenset(),
    "settings.workspace": frozenset(),
}

_PAGE_ID_RE = re.compile(r"^[a-z0-9]+(?:\.[a-z0-9_]+)+$")


@dataclass(frozen=True)
class ActionResolution:
    effective_action_ids: tuple[str, ...]
    rejected_action_ids: tuple[dict[str, str], ...]
    mode: str
    page_id: str | None = None
    error: str | None = None

    def allows(self, action_id: str) -> bool:
        return self.mode == "legacy" or action_id in self.effective_action_ids


def resolve_action_context(context: Mapping[str, Any] | None) -> ActionResolution:
    """Resolve page-declared actions against the server allowlist and registry."""
    if context is None:
        return ActionResolution(ACTION_TOOL_ORDER, (), "legacy")

    raw_page_id = context.get("page_id")
    page_id = str(raw_page_id).strip() if raw_page_id not in (None, "") else None
    raw_action_ids = context.get("action_ids")
    action_ids = None if raw_action_ids is None else list(raw_action_ids)
    if page_id is None and action_ids is None:
        return ActionResolution(ACTION_TOOL_ORDER, (), "legacy")
    if page_id is None:
        rejected = tuple({
            "action_id": str(action_id),
            "reason": "missing_page_id",
        } for action_id in dict.fromkeys(str(item) for item in action_ids or []))
        return ActionResolution((), rejected, "allowlist")
    if not _PAGE_ID_RE.fullmatch(page_id):
        rejected = tuple({
            "action_id": str(action_id),
            "reason": "unknown_page",
        } for action_id in dict.fromkeys(str(item) for item in action_ids or []))
        return ActionResolution((), rejected, "allowlist", page_id, "unknown_page")

    allowed = PAGE_ACTION_ALLOWLIST.get(page_id)
    if allowed is None:
        rejected = tuple({
            "action_id": str(action_id),
            "reason": "unknown_page",
        } for action_id in dict.fromkeys(str(item) for item in action_ids or []))
        return ActionResolution((), rejected, "allowlist", page_id, "unknown_page")
    if action_ids is None:
        return ActionResolution((), (), "allowlist", page_id)

    effective: list[str] = []
    rejected: list[dict[str, str]] = []
    for action_id in dict.fromkeys(str(item).strip() for item in action_ids):
        if action_id not in ACTION_SPECS:
            rejected.append({"action_id": action_id, "reason": "unknown_action"})
        elif action_id not in allowed:
            rejected.append({"action_id": action_id, "reason": "page_not_allowed"})
        elif not action_available_for_context(action_id, context):
            rejected.append({"action_id": action_id, "reason": "action_unavailable"})
        else:
            effective.append(action_id)
    return ActionResolution(tuple(effective), tuple(rejected), "allowlist", page_id)


def action_available_for_context(action_id: str, context: Mapping[str, Any]) -> bool:
    """Return whether the current page context contains every required object."""
    required = ACTION_REQUIRED_CONTEXT.get(action_id)
    if action_id not in ACTION_SPECS or required is None:
        return False
    return all(_context_has_value(context, key) for key in required)


def _context_has_value(context: Mapping[str, Any], key: str) -> bool:
    candidates: list[Any] = [context.get(key)]
    filters = context.get("filters")
    if isinstance(filters, Mapping):
        candidates.append(filters.get(key))
    value_object = context.get("object")
    if isinstance(value_object, Mapping):
        object_kind = str(value_object.get("kind") or "")
        object_kinds = {
            "symbol": {"stock", "index", "bond", "fund", "fx", "commodity", "future"},
            "strategy_id": {"strategy"},
            "run_id": {"run"},
            "job_id": {"job"},
            "source": {"source"},
            "dataset": {"dataset"},
        }
        if object_kind in object_kinds.get(key, set()):
            candidates.append(value_object.get("id"))
    selection = context.get("selection")
    if key in {"symbol", "strategy_id"} and isinstance(selection, Mapping):
        candidates.append(selection.get("primary"))
    return any(value not in (None, "") and str(value).strip() for value in candidates)


def action_metadata(
    action_id: str,
    context: Mapping[str, Any] | None = None,
    args: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    spec = ACTION_SPECS.get(action_id)
    if spec is None:
        return None
    return {
        "action_id": spec.action_id,
        "tool_name": spec.tool_name,
        "label": spec.label,
        "risk": spec.risk,
        "confirmation": spec.confirmation,
        "idempotency": spec.idempotency,
        "preview_required": spec.preview_required,
        "readback_tool": spec.readback_tool,
        "readback_args": dict(spec.readback_args),
        "receipt_target": resolve_receipt_target(action_id, context, args),
    }


def resolve_receipt_target(
    action_id: str,
    context: Mapping[str, Any] | None = None,
    args: Mapping[str, Any] | None = None,
) -> str:
    """Resolve page-specific receipt targets without exposing allowlist rules."""
    spec = ACTION_SPECS.get(action_id)
    if spec is None:
        return ""
    ctx = context or {}
    action_args = args or {}
    symbol = _first_value(ctx, action_args, "symbol")
    if action_id == "research_reminder":
        return "/research/tracking?tab=monitor"
    if action_id == "create_strategy":
        return "/screener"
    if action_id == "research_favorite":
        page_id = str(ctx.get("page_id") or "")
        asset_type = str(ctx.get("asset_type") or "").casefold()
        if page_id == "asset.index.detail" or asset_type in {"index", "indices"}:
            query = {}
            market = _first_value(ctx, action_args, "market")
            if market:
                query["market"] = market
            if symbol:
                query["symbol"] = symbol
            return "/research/indices" + (f"?{urlencode(query)}" if query else "")
        query = {"tab": "stock"}
        if symbol:
            query["symbol"] = symbol
        return "/research/stocks?" + urlencode(query)
    return spec.receipt_target


def _first_value(
    context: Mapping[str, Any],
    args: Mapping[str, Any],
    key: str,
) -> str:
    for container in (args, context.get("filters"), context):
        if isinstance(container, Mapping) and container.get(key) not in (None, ""):
            return str(container[key])
    return ""


def context_digest(context: Mapping[str, Any] | None) -> str:
    payload = json.dumps(context or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


_DECISION_TIMEOUT_S = 120.0
_MAX_PENDING = 100
_MAX_RESOLVED = 200


class DecisionConflictError(ValueError):
    """A confirmation request already resolved with the opposite decision."""


@dataclass
class PendingAction:
    call_id: str
    intent_id: str
    name: str
    args: dict[str, Any]
    created: float = field(default_factory=time.monotonic)
    event: asyncio.Event = field(default_factory=asyncio.Event)
    decision: str | None = None  # approved / denied / expired(超时或溢出回收, 用户未作答)


class PendingRegistry:
    """call_id → 待决策动作; await_decision() 阻塞至确认/拒绝/超时。"""

    def __init__(self, timeout_s: float = _DECISION_TIMEOUT_S) -> None:
        self.timeout_s = timeout_s
        self._pending: dict[str, PendingAction] = {}
        self._resolved: dict[str, PendingAction] = {}

    async def register(
        self, call_id: str, name: str, args: dict[str, Any], *, intent_id: str | None = None,
    ) -> PendingAction:
        action = PendingAction(
            call_id=call_id,
            intent_id=intent_id or uuid.uuid4().hex,
            name=name,
            args=dict(args or {}),
        )
        self._sweep_expired()
        self._pending[call_id] = action
        # 挂起的确认卡超过上限时按最旧丢弃(视为拒绝), 防注册表无界增长
        overflow = len(self._pending) - _MAX_PENDING
        for stale_id in list(self._pending)[:max(overflow, 0)]:
            stale = self._pending.pop(stale_id)
            stale.decision = "expired"
            stale.event.set()
        return action

    async def resolve(self, call_id: str, approve: bool) -> PendingAction | None:
        """决策端点调用; 条目不存在/已过期返回 None。"""
        action, _ = await self.resolve_decision(call_id, approve)
        return action

    async def resolve_decision(self, call_id: str, approve: bool) -> tuple[PendingAction | None, str]:
        resolved = self._resolved.get(call_id)
        if resolved is not None:
            expected = "approved" if approve else "denied"
            if resolved.decision != expected:
                raise DecisionConflictError("该确认请求已作出相反决定")
            return resolved, "duplicate"
        action = self._pending.pop(call_id, None)
        if action is None:
            return None, "not_found"
        action.decision = "approved" if approve else "denied"
        action.event.set()
        self._resolved[call_id] = action
        overflow = len(self._resolved) - _MAX_RESOLVED
        for stale_id in list(self._resolved)[:max(overflow, 0)]:
            del self._resolved[stale_id]
        return action, "resolved"

    async def await_decision(self, action: PendingAction) -> str:
        """返回 'approved' | 'denied'(用户拒绝) | 'expired'(超时未作答); 后两者均不执行。

        超时与拒绝分开: 调用方回填给模型的说法不同 — 拒绝是用户不要这个操作,
        超时只是没人点, 不能说成用户拒绝。
        """
        try:
            await asyncio.wait_for(action.event.wait(), timeout=self.timeout_s)
        except TimeoutError:
            self._pending.pop(action.call_id, None)
            return "expired"
        return action.decision or "denied"

    def _sweep_expired(self) -> None:
        """register 时顺手回收早已超时但等待方已消失的条目(如客户端断连)。"""
        now = time.monotonic()
        for stale_id in [k for k, v in self._pending.items() if now - v.created > self.timeout_s + 60]:
            del self._pending[stale_id]


registry = PendingRegistry()


def auto_approve_enabled() -> bool:
    """动作工具是否免确认直接执行 (助手界面上的开关, 默认关闭)。

    只影响动作确认; 轮次检查点 (rounds_confirm) 是防跑飞的安全阀, 不受它影响。
    读取失败一律按关闭处理 —— 宁可多弹一次确认, 也不能因配置异常静默放开写操作。
    """
    try:
        from app.services import preferences

        return bool(preferences.get_assistant_auto_approve_actions())
    except Exception:  # noqa: BLE001 — 配置不可读时 fail-closed
        return False


def is_read_only_call(name: str, args: dict | None) -> bool:
    """该次调用是否只读 (虽是动作工具但不产生写副作用), 无需弹确认卡。

    目前只有 create_strategy 的 show_guide=true —— 它只返回策略编写规范,
    不落盘。两步建策略流程若两步都要确认, 用户会莫名其妙点两次。
    判据写在这里而非工具内部: 闸门在工具执行前就要决定是否拦, 那时还没有结果。
    """
    return name == "create_strategy" and bool((args or {}).get("show_guide"))


def new_call_id() -> str:
    """足迹 call_id 与确认卡 call_id 使用同一值, 前端据此关联两条事件。"""
    return uuid.uuid4().hex[:12]
