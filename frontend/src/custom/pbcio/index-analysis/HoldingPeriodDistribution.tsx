import { useEffect, useState } from 'react'
import type { IndexHoldingPeriodAnalysis } from '@/lib/pbcioTypes'
import { Metrics, Notice, Tabs } from '../ui'

type Horizon = NonNullable<IndexHoldingPeriodAnalysis['horizons']>[number]

function signed(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}%`
}

function pct(value: number | null | undefined, digits = 1): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value.toFixed(digits)}%`
}

function HoldingHistogram({ horizon }: { horizon: Horizon }) {
  const distribution = horizon.distribution ?? []
  const maxCount = Math.max(1, ...distribution.map(item => item.count))
  const width = 760
  const height = 238
  const left = 34
  const right = 12
  const top = 28
  const bottom = 48
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const slot = plotWidth / Math.max(1, distribution.length)
  const barWidth = slot * 0.68
  return (
    <div className="rounded-lg border border-border bg-base/20 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-foreground">{horizon.horizon_label}滚动收益分布</h4>
        <span className="text-[10px] text-muted">{horizon.first_window_start || '—'} 起 · 共 {horizon.samples} 个历史窗口</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 w-full" role="img"
        aria-label={`${horizon.horizon_label}历史持有期收益分布`}>
        {[0, 0.5, 1].map(ratio => {
          const value = Math.round(maxCount * ratio)
          const lineY = top + plotHeight - ratio * plotHeight
          return <g key={ratio}>
            <line x1={left} x2={width - right} y1={lineY} y2={lineY}
              className={ratio === 0 ? 'stroke-muted/70' : 'stroke-border'} strokeDasharray={ratio === 0 ? undefined : '3 5'} />
            <text x={left - 6} y={lineY + 3} textAnchor="end" className="fill-current text-[8px] text-muted">{value}</text>
          </g>
        })}
        {distribution.map((item, index) => {
          const center = left + slot * (index + 0.5)
          const barHeight = item.count / maxCount * plotHeight
          const color = item.tone === 'positive' ? '#16a34a' : '#dc2626'
          return <g key={item.label}>
            <rect x={center - barWidth / 2} y={top + plotHeight - barHeight} width={barWidth}
              height={Math.max(item.count ? 2 : 0, barHeight)} rx={3} fill={color} opacity="0.72">
              <title>{item.label} · {item.count} 个窗口 · {pct(item.pct)}</title>
            </rect>
            {item.count > 0 && <text x={center} y={top + plotHeight - barHeight - 5} textAnchor="middle"
              className="fill-current text-[8px] text-secondary">{item.count}</text>}
            <text x={center} y={height - 27} textAnchor="middle" className="fill-current text-[8px] text-secondary">{item.label}</text>
            <text x={center} y={height - 10} textAnchor="middle" className="fill-current text-[8px] text-muted">{pct(item.pct)}</text>
          </g>
        })}
      </svg>
    </div>
  )
}

export function HoldingPeriodDistribution({ result }: { result?: IndexHoldingPeriodAnalysis }) {
  const [selectedDays, setSelectedDays] = useState(0)
  const available = (result?.horizons ?? []).filter(item => item.available)
  const availableKey = available.map(item => item.horizon_days).join(',')
  useEffect(() => {
    const days = availableKey.split(',').map(Number).filter(Number.isFinite)
    if (!days.includes(selectedDays)) {
      setSelectedDays(days[0] ?? 20)
    }
  }, [availableKey, selectedDays])

  if (!result) return null
  if (!result.available || !available.length) {
    return <section className="rounded-lg border border-border p-3" aria-label="指数持有期收益分布">
      <h3 className="text-xs font-medium text-foreground">持有期收益分布</h3>
      <Notice empty={result.reason || '历史日线不足，暂不能形成滚动持有期样本'} />
    </section>
  }

  const selected = available.find(item => item.horizon_days === selectedDays) ?? available[0]
  return (
    <section className="space-y-3 rounded-lg border border-border p-3" aria-label="指数持有期收益分布">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-xs font-medium text-foreground">持有期收益分布</h3>
          <p className="mt-1 text-[10px] leading-4 text-secondary">按每个历史起点买入并持有固定交易日数，观察已实现收益；重叠窗口用于描述历史体验，不代表未来收益概率。</p>
        </div>
        <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">
          截至 {result.as_of || '—'} · {result.observations ?? '—'} 个日线观察
        </span>
      </div>

      <Tabs value={String(selected.horizon_days)} choices={available.map(item => [String(item.horizon_days), item.horizon_label])}
        onChange={value => setSelectedDays(Number(value))} />

      <Metrics items={[
        { label: '有效窗口', value: `${selected.samples} 个`, note: `${selected.first_window_start || '—'} 至 ${selected.last_window_end || '—'}` },
        { label: '正收益占比', value: pct(selected.positive_pct), note: '收益严格大于 0 的窗口' },
        { label: '收益中位数', value: signed(selected.median_return_pct), note: `均值 ${signed(selected.mean_return_pct)}` },
        { label: '第10百分位', value: signed(selected.p10_return_pct), note: '偏不利历史情形' },
        { label: '最差窗口', value: signed(selected.worst_return_pct), note: '历史已实现最低收益' },
        { label: '最好窗口', value: signed(selected.best_return_pct), note: '历史已实现最高收益' },
      ]} />

      <HoldingHistogram horizon={selected} />

      <details className="rounded-lg border border-border p-3">
        <summary className="cursor-pointer text-xs font-medium text-foreground">各持有期横向比较</summary>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[680px] text-left text-[10px]">
            <thead className="text-muted">
              <tr>
                <th className="py-1.5">持有期</th><th>有效窗口</th><th>正收益占比</th><th>中位数</th>
                <th>第10百分位</th><th>第90百分位</th><th>最差</th><th>最好</th>
              </tr>
            </thead>
            <tbody>
              {(result.horizons ?? []).map(item => <tr key={item.horizon_days} className="border-t border-border/60">
                <td className="py-1.5 font-medium text-secondary">{item.horizon_label}</td>
                <td>{item.available ? item.samples : <span className="text-warning">{item.samples} · 样本不足</span>}</td>
                <td>{item.available ? pct(item.positive_pct) : item.reason || '—'}</td>
                <td className={Number(item.median_return_pct) < 0 ? 'text-bear' : 'text-bull'}>{item.available ? signed(item.median_return_pct) : '—'}</td>
                <td>{item.available ? signed(item.p10_return_pct) : '—'}</td>
                <td>{item.available ? signed(item.p90_return_pct) : '—'}</td>
                <td>{item.available ? signed(item.worst_return_pct) : '—'}</td>
                <td>{item.available ? signed(item.best_return_pct) : '—'}</td>
              </tr>)}
            </tbody>
          </table>
        </div>
      </details>
      {result.note && <p className="text-[10px] leading-4 text-muted">{result.note}</p>}
    </section>
  )
}
