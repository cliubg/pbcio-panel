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


def _resolve_minute_fill(
    minute_arr: np.ndarray,
    ref_price: float | None,
    side: str,
) -> float | None:
    """用当日分钟K确定精确成交价。

    Args:
        minute_arr: float64 2D 数组, 列顺序 = _MINUTE_NUMERIC_COLS
                    [open(0), high(1), low(2), close(3), volume(4), amount(5)]
                    (缺失的尾部列直接不存在, 用 shape 判断)
        ref_price: 信号参考线价格 (如 MA5 值); None 表示无参考线
        side: "buy" 或 "sell", 决定穿越方向

    Returns:
        精确成交价, 或 None (降级到日K口径)
    """
    if minute_arr is None or len(minute_arr) == 0:
        return None

    ncols = minute_arr.shape[1] if minute_arr.ndim == 2 else 1
    opens = minute_arr[:, 0]
    highs = minute_arr[:, 1] if ncols > 1 else opens
    lows = minute_arr[:, 2] if ncols > 2 else opens
    closes = minute_arr[:, 3] if ncols > 3 else opens
    volumes = minute_arr[:, 4] if ncols > 4 else None
    amounts = minute_arr[:, 5] if ncols > 5 else None

    # 有参考线 → 穿越价成交 (逻辑同止损: 找价格穿越参考线的时刻)
    if ref_price is not None and ref_price > 0 and np.isfinite(ref_price):
        if side == "sell":
            # 卖出: 价格跌破参考线 → 开盘已低于则按开盘; 否则按参考线 (低点触及)
            if np.isfinite(opens[0]) and opens[0] <= ref_price:
                return float(opens[0])
            if np.any(np.isfinite(lows) & (lows <= ref_price)):
                return float(ref_price)
        else:
            # 买入: 价格涨破参考线 → 开盘已高于则按开盘; 否则按参考线 (高点触及)
            if np.isfinite(opens[0]) and opens[0] >= ref_price:
                return float(opens[0])
            if np.any(np.isfinite(highs) & (highs >= ref_price)):
                return float(ref_price)
        # 参考线存在但当日分钟K未穿越 → 用收盘 (信号确认)
        return float(closes[-1]) if np.isfinite(closes[-1]) else None

    # 无参考线 → VWAP (成交额/成交量), 退化到收盘价
    if volumes is not None and amounts is not None:
        total_vol = float(np.nansum(volumes))
        total_amt = float(np.nansum(amounts))
        if total_vol > 0 and total_amt > 0:
            # volume 单位是手 (1 手 = 100 股), amount 是元 — 与 scoring/
            # intraday_features/matrix 的 VWAP 同口径; 缺 x100 会放大 100 倍 (#387)
            return total_amt / (total_vol * 100.0)

    return float(closes[-1]) if np.isfinite(closes[-1]) else None


def _resolve_minute_exit_trigger(
    minute_arr: np.ndarray,
    ref_price: float | None,
) -> float | None:
    """分钟收盘确认向下穿越后，返回下一分钟开盘价。"""
    if minute_arr is None or len(minute_arr) < 2:
        return None
    if ref_price is None or not np.isfinite(ref_price) or ref_price <= 0:
        return None

    ncols = minute_arr.shape[1] if minute_arr.ndim == 2 else 1
    if ncols < 4:
        return None
    opens = minute_arr[:, 0]
    closes = minute_arr[:, 3]
    below = np.isfinite(closes) & (closes < ref_price)
    previous_above = np.empty(len(closes), dtype=bool)
    previous_above[0] = True
    previous_above[1:] = np.isfinite(closes[:-1]) & (closes[:-1] >= ref_price)
    crossings = np.flatnonzero(below & previous_above)
    if crossings.size == 0:
        return None
    next_idx = int(crossings[0]) + 1
    if next_idx >= len(opens) or not np.isfinite(opens[next_idx]) or opens[next_idx] <= 0:
        return None
    return float(opens[next_idx])


def _build_curves(
    trades: list[TradeRecord],
    all_dates: np.ndarray,
    initial_capital: float,
) -> tuple[list[dict], list[dict]]:
    """从交易记录构建日频净值曲线和回撤曲线。

    资金模型: 每笔交易等权分配 (1/N_capital)，N_capital = 同时持仓数上限。
    简化版: 按出场日归集所有已平仓交易的平均收益作为当日组合收益。
    """
    if not trades or len(all_dates) == 0:
        return [], []

    # 按出场日归集 pnl
    exit_pnl: dict[str, list[float]] = {}
    for t in trades:
        d_str = str(t.exit_date)
        exit_pnl.setdefault(d_str, []).append(t.pnl_pct)

    equity = initial_capital
    peak = initial_capital
    curve: list[dict] = []
    dd_curve: list[dict] = []

    for d in all_dates:
        d_str = str(d.item() if hasattr(d, "item") else d)
        pnls = exit_pnl.get(d_str, [])
        # 当日组合收益 = 该日所有出场交易的平均收益
        daily_ret = float(np.mean(pnls)) if pnls else 0.0
        equity *= (1 + daily_ret)
        peak = max(peak, equity)
        dd = (equity - peak) / peak if peak > 0 else 0.0
        curve.append({"date": d_str[:10], "value": round(equity, 2)})
        dd_curve.append({"date": d_str[:10], "value": round(dd, 4)})

    return curve, dd_curve


def _sortino_ratio(returns: np.ndarray, periods_per_year: int = 252) -> float | None:
    """Sortino 比率: 用下行偏差 (仅惩罚负收益) 替代总标准差, 年化。

    下行偏差 = sqrt(mean(min(r, 0)^2)), MAR=0 的目标半方差 (对全部样本求均, 非仅负样本)。
    无下行波动 (无亏损) 时 Sortino 未定义, 返回 None (与 profit_factor 的 None 约定一致,
    不虚报 0 或 inf)。样本不足 (<2) 返回 0.0 (与 sharpe 的退化约定一致)。
    """
    returns = returns[np.isfinite(returns)]  # 剔除 inf/nan, 防止污染均值/序列化出非法 JSON
    if len(returns) < 2:
        return 0.0
    mean = float(np.mean(returns))
    downside = np.minimum(returns, 0.0)
    downside_dev = float(np.sqrt(np.mean(downside ** 2)))
    if downside_dev <= 0:
        return None
    return mean / downside_dev * float(np.sqrt(periods_per_year))


def _mc_drawdown_percentiles(pnls: np.ndarray, n_sims: int = 1000) -> dict:
    """自助重抽样交易序列, 估计最大回撤的分布 — 回答"仅因成交顺序运气, 回撤能有多坏"。

    对每笔收益有放回重抽样 n_sims 次, 各自算最大回撤, 取分位:
    - mc_maxdd_p50: 中位场景最大回撤
    - mc_maxdd_p95: 95% 置信最坏场景 (= 分布 5 分位, 更负)

    固定种子保证可复现/可测。样本 <3 无统计意义, 返回 None。
    大样本 (如 full 模式数千笔) 时按 2M 单元上限压降模拟次数, 防止瞬时数组 OOM。
    """
    pnls = pnls[np.isfinite(pnls)]  # 剔除 inf/nan, 否则 cumprod 传播 nan 导致分位为 nan
    # 防御: 单笔 pnl <= -100% 时 (1+pnl) <= 0 会让 cumprod 符号翻转/得非正净值, 回撤失真。
    # 回测有止损, 实际不会发生; 兜底 clip 到 -99.99% 保证 (1+pnl) 恒正。
    pnls = np.clip(pnls, -0.9999, None)
    n = len(pnls)
    if n < 3:
        return {"mc_maxdd_p50": None, "mc_maxdd_p95": None}
    # 内存护栏: samples/equity/peak/dd 各占 eff_sims*n*8B, 控总单元 <= 2M (~64MB 峰值)
    eff_sims = min(n_sims, max(200, 2_000_000 // n))
    rng = np.random.default_rng(42)
    samples = rng.choice(pnls, size=(eff_sims, n), replace=True)
    equity = np.cumprod(1.0 + samples, axis=1)
    peak = np.maximum.accumulate(equity, axis=1)
    dd = (equity - peak) / peak
    maxdds = dd.min(axis=1)
    return {
        "mc_maxdd_p50": round(float(np.percentile(maxdds, 50)), 4),
        "mc_maxdd_p95": round(float(np.percentile(maxdds, 5)), 4),
    }


def _per_trade_block(pnls: np.ndarray, durations: np.ndarray) -> dict:
    """per-trade 明细字段: best/worst/median_pnl/avg_holding_days。"""
    pnls = pnls[np.isfinite(pnls)]  # 剔除 inf/nan, 防 best/worst 出非法值
    durations = durations[np.isfinite(durations)] if len(durations) else durations
    if not len(pnls):
        return {"best": 0.0, "worst": 0.0, "median_pnl": 0.0, "avg_holding_days": 0.0}
    return {
        "best": round(float(np.max(pnls)), 4),
        "worst": round(float(np.min(pnls)), 4),
        "median_pnl": round(float(np.median(pnls)), 4),
        "avg_holding_days": round(float(np.mean(durations)), 1) if len(durations) else 0.0,
    }


def _calc_per_symbol(trades: list[TradeRecord]) -> list[dict]:
    if not trades:
        return []
    by_sym: dict[str, dict] = {}
    for t in trades:
        s = t.symbol
        d = by_sym.setdefault(s, {
            "symbol": s, "n_trades": 0, "total_return": 1.0,
            "best": -999.0, "worst": 999.0, "wins": 0, "pnls": [],
        })
        d["n_trades"] += 1
        d["pnls"].append(t.pnl_pct)
        d["total_return"] *= (1 + t.pnl_pct)
        d["best"] = max(d["best"], t.pnl_pct)
        d["worst"] = min(d["worst"], t.pnl_pct)
        if t.pnl_pct > 0:
            d["wins"] += 1

    result = []
    for d in by_sym.values():
        result.append({
            "symbol": d["symbol"],
            "n_trades": d["n_trades"],
            "total_return": round(d["total_return"] - 1.0, 4),
            "win_rate": round(d["wins"] / d["n_trades"], 4) if d["n_trades"] > 0 else 0.0,
            "best": round(d["best"], 4),
            "worst": round(d["worst"], 4),
        })
    return sorted(result, key=lambda x: x["total_return"], reverse=True)


def _date_str(value) -> str:
    value = value.item() if hasattr(value, "item") else value
    return str(value)[:10]


def _empty_result() -> SimResult:
    return SimResult(
        equity_curve=[], drawdown_curve=[], trades=[],
        per_symbol_stats=[], stats={"error": "no data or no signals"},
    )


def cross_section_rank(panel: pl.DataFrame, col: str) -> pl.DataFrame:
    return panel.with_columns(
        pl.col(col).rank(method="random").over("date").alias(f"{col}_rank")
    )


def cross_section_qcut(panel: pl.DataFrame, col: str, n_groups: int) -> pl.DataFrame:
    return panel.with_columns(
        pl.col(col).qcut(n_groups, labels=[f"Q{i+1}" for i in range(n_groups)])
        .over("date").alias("_group")
    )
