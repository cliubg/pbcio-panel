"""Matching contracts and helpers retained from the MIT-era TSP host."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Literal

import numpy as np
import polars as pl


@dataclass
class MatcherConfig:
    # matching 为向后兼容入口: 仅传 matching 时, entry_fill/exit_fill 都取 matching 的值。
    # 显式传入 entry_fill/exit_fill 时以二者为准 (允许建仓/清仓口径不同)。
    matching: Literal["close_t", "open_t+1"] = "close_t"
    entry_fill: Literal["close_t", "open_t+1"] | None = None
    exit_fill: Literal["close_t", "open_t+1", "signal_next_minute"] | None = None
    # 成本模型: 优先使用拆分口径 (佣金双边 + 印花税仅卖出 + 滑点双边)。
    # 未设 commission_pct 时回退到 fees_pct 作为双边佣金 (向后兼容, 无印花税)。
    fees_pct: float = 0.0002
    commission_pct: float | None = None
    stamp_tax_pct: float | None = None
    slippage_bps: float = 5.0
    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None
    trailing_stop_pct: float | None = None
    trailing_take_profit_activate_pct: float | None = None
    trailing_take_profit_drawdown_pct: float | None = None
    max_hold_days: int | None = None
    max_positions: int = 10
    max_exposure_pct: float = 1.0
    score_min: float | None = None
    score_max: float | None = None
    initial_capital: float = 1_000_000.0
    position_sizing: Literal["equal", "score_weight", "policy"] = "equal"
    # 自定义仓位策略 (position_sizing="policy"): 运行期由 strategy 层解析注入,
    # 引擎不接触注册表/磁盘 — compute 为纯函数, params 为 META 默认值合并请求值。
    # 这两个字段不参与任何缓存键/序列化。
    position_policy_compute: Callable[..., object] | None = None
    position_policy_params: dict | None = None
    # 分钟K精确成交: 开启后, 信号触发日的成交价用当日分钟K优化
    # (有参考线→穿越价, 无参考线→VWAP)。数据缺失时降级为日K口径。
    minute_fill: bool = False
    # 回测资产类型: 分钟K按资产类型分开存储, 精确成交据此路由分钟分区 (不凭代码格式猜测)。
    asset_type: str = "stock"

    def __post_init__(self) -> None:
        # 解析最终口径: 优先 entry_fill/exit_fill, 否则回退到 matching (向后兼容)。
        if self.entry_fill is None:
            self.entry_fill = self.matching
        if self.exit_fill is None:
            self.exit_fill = self.matching

    def _commission_pct(self) -> float:
        # commission_pct 显式给出时优先, 否则回退 fees_pct (向后兼容双边佣金)。
        return self.commission_pct if self.commission_pct is not None else self.fees_pct

    def buy_cost_pct(self) -> float:
        # 买入腿: 佣金 + 滑点。
        return self._commission_pct() + self.slippage_bps / 10000.0

    def sell_cost_pct(self) -> float:
        # 卖出腿: 佣金 + 印花税 + 滑点。印花税未设时为 0 (向后兼容)。
        stamp = self.stamp_tax_pct if self.stamp_tax_pct is not None else 0.0
        return self._commission_pct() + stamp + self.slippage_bps / 10000.0


@dataclass
class TradeRecord:
    symbol: str
    entry_date: date
    exit_date: date
    entry_price: float
    exit_price: float
    pnl_pct: float
    duration: int
    exit_reason: str  # "signal" | "stop_loss" | "take_profit" | "trailing_stop" | "trailing_take_profit" | "max_hold" | "end"
    # 退出优先级 (高→低): pending_exit(历史挂单) > 风控(止损/移动止损/移动止盈) > signal(卖点) > max_hold(到期) > end
    name: str = ""
    shares: float = 0.0
    lots: float = 0.0
    position_pct: float = 0.0
    entry_value: float = 0.0
    exit_value: float = 0.0
    pnl_amount: float = 0.0
    entry_score: float | None = None
    entry_signal_date: date | str | None = None
    exit_signal_date: date | str | None = None
    blocked_exit_days: int = 0
    # 触发买入/卖出的具体信号列名 (如 signal_ma_golden_5_20 / csg_xxx);
    # 仅当该腿由信号触发时填充, 止损/止盈/到期等非信号退出时 exit_signal_id 为 None。
    entry_signal_id: str | None = None
    exit_signal_id: str | None = None


@dataclass
class SimResult:
    equity_curve: list[dict]       # [{date, value}]
    drawdown_curve: list[dict]     # [{date, value}]
    trades: list[TradeRecord]
    per_symbol_stats: list[dict]
    stats: dict


@dataclass(frozen=True)
class SimulationOptions:
    """Controls expensive result materialization without changing matching semantics."""

    include_monte_carlo: bool = True
    include_curves: bool = True
    include_trades: bool = True
    include_per_symbol_stats: bool = True
    include_return_distribution: bool = True


def _resolve_signal_id(panel: pl.DataFrame, idx: int, signal_ids: list[str] | None) -> str | None:
    """在触发行 idx 上, 从候选信号里找出 panel 列为 True 的那个, 返回其列名。

    多个信号同时为 True 时返回第一个匹配的 (信号 OR 关系, 回测只记录其一即可)。
    signal_ids 元素可能带 signal_/csg_ 前缀, 也可能是裸名 (如 "ma_golden_5_20")。
    """
    if not signal_ids:
        return None
    for sid in signal_ids:
        col = sid if (sid.startswith("signal_") or sid.startswith("csg_")) else f"signal_{sid}"
        if col not in panel.columns:
            continue
        try:
            if bool(panel[col][idx]):
                return col
        except (IndexError, TypeError):
            continue
    return None


def _apply_position_policy(
    config: MatcherConfig,
    candidates: list[tuple[str, float]],
    recent_returns: dict[str, np.ndarray],
    trades: list[TradeRecord],
    cash: float,
    equity: float,
    peak: float,
    open_positions: int,
    execution_stats: dict,
) -> tuple[np.ndarray, float]:
    """自定义仓位策略 → (候选权重, 总预算缩放)。矩阵/legacy 两路径共用。

    fail-closed 兜底: compute 抛错或输出非法时当日回退等权、scale=1, 并计入
    execution_stats["position_policy_fallback"] 供结果统计暴露 — 不中断整个回测,
    也绝不静默给出未经校验的仓位 (normalize_result 内强校验)。
    """
    n = len(candidates)
    fallback = (np.repeat(1.0 / n, n), 1.0)
    compute = config.position_policy_compute
    if n == 0 or compute is None:
        return fallback
    from .position_sizing import (  # 按需导入: 默认路径零加载成本
        Candidate,
        PortfolioState,
        PositionSizingContext,
        TradeSnapshot,
        normalize_result,
    )

    try:
        snapshots = tuple(
            TradeSnapshot(
                symbol=str(t.symbol),
                pnl_pct=float(t.pnl_pct),
                duration=int(t.duration),
                exit_reason=str(t.exit_reason),
            )
            for t in trades[-50:]
        )
        drawdown = (equity - peak) / peak if peak > 0 else 0.0
        ctx = PositionSizingContext(
            selected=tuple(Candidate(symbol=s, score=float(v)) for s, v in candidates),
            recent_returns={s: [float(x) for x in r] for s, r in recent_returns.items()},
            closed_trades=snapshots,
            portfolio=PortfolioState(
                cash=float(cash),
                equity=float(equity),
                drawdown=drawdown,
                open_positions=int(open_positions),
            ),
            params=dict(config.position_policy_params or {}),
        )
        weights, scale = normalize_result(compute(ctx), n)
        return np.asarray(weights, dtype=np.float64), scale
    except Exception:  # noqa: BLE001 — 用户代码运行期异常 → 当日兜底等权
        execution_stats["position_policy_fallback"] = (
            execution_stats.get("position_policy_fallback", 0) + 1
        )
        return fallback
