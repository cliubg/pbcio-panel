import { useState } from 'react'
import type { IndexTrendMetrics } from '@/lib/pbcioTypes'
import { Notice, Tabs } from '../ui'

type MetricKey = 'momentum_20d' | 'volatility_20d' | 'drawdown_52w'

const LABELS: Record<MetricKey, string> = {
  momentum_20d: '20日动量',
  volatility_20d: '20日年化波动',
  drawdown_52w: '52周回撤',
}

function fmt(value: number | null | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) + '%' : '—'
}

function TrendHistoryChart({ history, metric }: {
  history: NonNullable<IndexTrendMetrics['history']>
  metric: MetricKey
}) {
  const points = history.flatMap(point => typeof point[metric] === 'number' && Number.isFinite(point[metric])
    ? [{ date: point.date, value: Number(point[metric]) }]
    : [])
  if (points.length < 2) return <Notice empty={`${LABELS[metric]}历史样本不足`} />
  const width = 640
  const height = 190
  const left = 48
  const right = 16
  const top = 16
  const bottom = 28
  const values = points.map(point => point.value)
  const low = Math.min(0, ...values)
  const high = Math.max(0, ...values)
  const padding = Math.max(0.5, (high - low) * 0.12)
  const domainLow = low - padding
  const domainHigh = high + padding
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const x = (index: number) => left + index / (points.length - 1) * plotWidth
  const y = (value: number) => top + (domainHigh - value) / Math.max(0.1, domainHigh - domainLow) * plotHeight
  const line = points.map((point, index) => `${x(index).toFixed(1)},${y(point.value).toFixed(1)}`).join(' ')
  const latest = points[points.length - 1]
  const middle = points[Math.floor((points.length - 1) / 2)]
  const color = metric === 'drawdown_52w' ? '#dc2626' : metric === 'volatility_20d' ? '#d97706' : '#2563eb'
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-[11px] font-medium text-foreground">{LABELS[metric]}历史轨迹</h4>
        <span className="text-[10px] text-muted">最近 {points.length} 个交易日</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="h-48 w-full" role="img"
        aria-label={`${LABELS[metric]}历史轨迹，${points[0].date} 至 ${latest.date}`}>
        {[domainHigh, (domainHigh + domainLow) / 2, domainLow].map((value, index) => (
          <g key={value}>
            <line x1={left} x2={width - right} y1={y(value)} y2={y(value)} className="stroke-border" strokeDasharray={index === 1 ? '4 5' : undefined} />
            <text x={left - 7} y={y(value) + 3} textAnchor="end" className="fill-current text-[9px] text-muted">{value.toFixed(1)}%</text>
          </g>
        ))}
        <line x1={left} x2={width - right} y1={y(0)} y2={y(0)} className="stroke-muted/60" />
        <polyline points={line} fill="none" stroke={color} strokeWidth={2.2} strokeLinejoin="round" strokeLinecap="round" />
        <circle cx={x(points.length - 1)} cy={y(latest.value)} r={4.5} fill={color} className="stroke-surface" strokeWidth={2} />
        {[points[0], middle, latest].map((point, index) => (
          <text key={`${point.date}-${index}`} x={x(index === 0 ? 0 : index === 1 ? Math.floor((points.length - 1) / 2) : points.length - 1)}
            y={height - 7} textAnchor={index === 0 ? 'start' : index === 2 ? 'end' : 'middle'} className="fill-current text-[9px] text-muted">
            {point.date}
          </text>
        ))}
      </svg>
      <div className="flex flex-wrap gap-3 text-[10px] text-muted">
        <span>最新 <b className="font-mono text-foreground">{fmt(latest.value)}</b></span>
        <span>区间高 <b className="font-mono text-foreground">{fmt(Math.max(...values))}</b></span>
        <span>区间低 <b className="font-mono text-foreground">{fmt(Math.min(...values))}</b></span>
        <span>0% 为参考线，不构成买卖信号</span>
      </div>
    </div>
  )
}

export function TrendRiskCard({ metrics }: { metrics: IndexTrendMetrics }) {
  const [metric, setMetric] = useState<MetricKey>('momentum_20d')
  const history = metrics.history ?? []
  if (history.length < 2) return null
  return (
    <div className="rounded-lg border border-border p-3">
      <Tabs value={metric} choices={[
        ['momentum_20d', '20日动量'],
        ['volatility_20d', '20日波动'],
        ['drawdown_52w', '52周回撤'],
      ]} onChange={value => setMetric(value as MetricKey)} />
      <TrendHistoryChart history={history} metric={metric} />
    </div>
  )
}
