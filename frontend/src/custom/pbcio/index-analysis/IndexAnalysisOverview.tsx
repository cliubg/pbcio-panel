import type { IndexAnalysis } from '@/lib/pbcioTypes'
import { AsOfBadge } from '../ui'

function barWidth(value: number | undefined): number {
  return typeof value === 'number' && Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : 0
}

function signed(value: number | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${value > 0 ? '+' : ''}${value.toFixed(2)}%` : '—'
}

function riskState(data: IndexAnalysis): { label: string; detail: string } {
  const fear = data.fear_greed.available ? data.fear_greed.score : undefined
  const momentum = data.metrics.available ? data.metrics.momentum_20d : undefined
  if (typeof fear === 'number' && typeof momentum === 'number' && fear < 40 && momentum < 0) {
    return { label: '风险偏好偏弱', detail: '情绪低于 40 且 20 日动量为负' }
  }
  if (typeof fear === 'number' && typeof momentum === 'number' && fear > 60 && momentum > 0) {
    return { label: '风险偏好偏强', detail: '情绪高于 60 且 20 日动量为正' }
  }
  return { label: '信号分化', detail: '情绪和趋势未形成同向偏弱或偏强' }
}

export function IndexAnalysisOverview({ data }: { data: IndexAnalysis }) {
  const state = riskState(data)
  const fear = data.fear_greed
  const erp = data.erp
  const valuation = data.valuation_history
  const metrics = data.metrics
  const drawdown = data.drawdown
  const cards = [
    {
      label: '恐贪指数',
      value: fear.available ? `${fear.score?.toFixed(1)} · ${fear.label}` : '—',
      note: '0 恐惧 → 100 贪婪',
      percent: barWidth(fear.score),
      bar: 'bg-warning',
    },
    {
      label: '股债收益差',
      value: erp.available ? `${erp.latest?.toFixed(2)}%` : '—',
      note: erp.percentile === undefined ? '历史分位不足' : `历史分位 ${erp.percentile.toFixed(1)}%`,
      percent: barWidth(erp.percentile),
      bar: 'bg-accent',
    },
    {
      label: 'PE 历史分位',
      value: valuation?.available && valuation.percentile !== undefined ? `${valuation.percentile.toFixed(1)}%` : '—',
      note: valuation?.available ? `PE ${valuation.latest_pe?.toFixed(2)} · ${valuation.latest_date || '—'}` : '估值数据不足',
      percent: barWidth(valuation?.percentile),
      bar: 'bg-info',
    },
    {
      label: '20 日动量',
      value: metrics.available ? signed(metrics.momentum_20d) : '—',
      note: '所选指数收盘变化',
      percent: undefined,
      bar: '',
    },
    {
      label: '年化波动 / 52 周回撤',
      value: metrics.available ? `${metrics.volatility_20d?.toFixed(2)}% / ${signed(metrics.drawdown_52w)}` : '—',
      note: '20 日年化波动 · 52 周回撤',
      percent: undefined,
      bar: '',
    },
    {
      label: '当前风险状态',
      value: state.label,
      note: state.detail,
      percent: undefined,
      bar: '',
    },
  ]
  const asOf = metrics.as_of || fear.as_of || erp.latest_date || valuation?.latest_date
  return (
    <section className="space-y-2 rounded-lg border border-accent/20 bg-accent/5 p-3" aria-label="指数分析总览">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h3 className="text-xs font-medium text-foreground">指数分析总览</h3>
          <p className="mt-1 text-[10px] text-secondary">先看情绪、估值、趋势和风险状态，再向下查看各模块明细。分位和状态只描述历史位置，不构成买卖信号。</p>
        </div>
        <AsOfBadge date={asOf || null} />
      </div>
      <dl className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
        {cards.map(card => (
          <div key={card.label} className="min-w-0 rounded-md border border-border bg-surface/80 p-2">
            <dt className="text-[10px] text-muted">{card.label}</dt>
            <dd className="mt-1 truncate font-mono text-sm font-semibold text-foreground" title={card.value}>{card.value}</dd>
            <div className="mt-1 min-h-3">
              {card.percent !== undefined && <div className="h-1.5 overflow-hidden rounded-full bg-elevated" role="img" aria-label={`${card.label} ${card.percent.toFixed(1)}%`}>
                <div className={`h-full rounded-full ${card.bar}`} style={{ width: `${card.percent}%` }} />
              </div>}
            </div>
            <div className="mt-1 text-[9px] leading-3 text-muted">{card.note}</div>
          </div>
        ))}
      </dl>
      {drawdown?.max_drawdown_pct !== undefined && <p className="text-[10px] text-muted">全历史最大回撤 {drawdown.max_drawdown_pct.toFixed(2)}%{drawdown.max_drawdown_recovery_date ? ` · 已修复 ${drawdown.max_drawdown_recovery_date}` : ' · 尚未修复'}。</p>}
    </section>
  )
}
