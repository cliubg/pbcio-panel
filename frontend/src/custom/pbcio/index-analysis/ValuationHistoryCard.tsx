import { Link } from 'react-router-dom'
import type { IndexValuationHistory } from '@/lib/pbcioTypes'
import { Metrics, Notice } from '../ui'

function fmt(value: number | null | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

export function ValuationHistoryCard({ result, symbol }: {
  result?: IndexValuationHistory
  symbol: string
}) {
  const sourceLink = '/settings?' + new URLSearchParams({
    tab: 'data-sources', source_view: 'routing', dataset: 'index_valuation', symbol,
  })
  if (!result) return null
  if (!result.available || !result.series?.length) {
    return <section className="rounded-lg border border-border p-3" aria-label="指数估值分位">
      <h3 className="text-xs font-medium text-foreground">指数估值分位</h3>
      <Notice empty={result.reason || '市盈率历史不足，暂不能计算估值分位'} />
      <Link to={sourceLink} className="inline-flex text-xs text-accent underline">查看指数估值来源与更新 ↗</Link>
    </section>
  }
  const points = result.series
  const lower = Math.min(result.minimum ?? 0, result.band_low ?? 0)
  const upper = Math.max(result.maximum ?? 1, result.band_high ?? 1)
  const padding = Math.max(0.5, (upper - lower) * 0.08)
  const yMin = Math.max(0, lower - padding)
  const yMax = upper + padding
  const width = 760
  const height = 238
  const left = 44
  const right = 16
  const top = 24
  const bottom = 34
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const x = (index: number) => left + index / Math.max(1, points.length - 1) * plotWidth
  const y = (value: number) => top + (yMax - value) / Math.max(1e-9, yMax - yMin) * plotHeight
  const line = points.map((point, index) => `${x(index).toFixed(1)},${y(point.pe).toFixed(1)}`).join(' ')
  const latest = points.at(-1)!
  const bandTop = result.band_high === undefined ? null : y(result.band_high)
  const bandBottom = result.band_low === undefined ? null : y(result.band_low)
  const labels = [points[0], points[Math.floor((points.length - 1) / 2)], latest]
  return <section className="space-y-3 rounded-lg border border-border p-3" aria-label="指数估值分位">
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h3 className="text-xs font-medium text-foreground">指数估值分位</h3>
        <p className="mt-1 text-[10px] leading-4 text-secondary">直接使用来源披露的市盈率，观察当前值在全部已发布样本中的位置；分位和均值区间不是买卖信号。</p>
      </div>
      <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">
        PE 截止 {result.latest_date || '—'} · {result.samples ?? '—'} 个样本
      </span>
    </div>
    <Metrics items={[
      { label: '最新 PE', value: fmt(result.latest_pe), note: result.source || '来源披露' },
      { label: '历史分位', value: `${fmt(result.percentile, 1)}%`, note: `${result.start_date || '—'} 至 ${result.latest_date || '—'}` },
      { label: '历史均值', value: fmt(result.mean), note: `中位数 ${fmt(result.median)}` },
      { label: '-1σ / +1σ', value: `${fmt(result.band_low)} / ${fmt(result.band_high)}`, note: `Z ${result.zscore === null || result.zscore === undefined ? '—' : (result.zscore > 0 ? '+' : '') + fmt(result.zscore) + 'σ'}` },
      { label: '历史区间', value: `${fmt(result.minimum)}–${fmt(result.maximum)}`, note: `标准差 ${fmt(result.std)}` },
    ]} />
    <div className="rounded-lg border border-border bg-base/20 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-foreground">市盈率历史轨迹</h4>
        <span className="text-[10px] text-muted">蓝线为 PE · 虚线为历史均值与 ±1σ</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 w-full" role="img"
        aria-label={`指数估值历史曲线，${points[0].date} 至 ${latest.date}`}>
        {bandTop !== null && bandBottom !== null && <rect x={left} y={bandTop} width={plotWidth}
          height={Math.max(1, bandBottom - bandTop)} className="fill-accent/10" />}
        {[result.band_high, result.mean, result.band_low].map((value, index) => value === undefined ? null : <g key={`${value}-${index}`}>
          <line x1={left} x2={width - right} y1={y(value)} y2={y(value)}
            className={index === 1 ? 'stroke-warning/70' : 'stroke-accent/40'} strokeDasharray={index === 1 ? '6 4' : '3 4'} />
          <text x={left - 6} y={y(value) + 3} textAnchor="end" className="fill-current text-[8px] text-muted">{fmt(value)}</text>
        </g>)}
        <polyline points={line} fill="none" className="stroke-accent" strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" />
        <circle cx={x(points.length - 1)} cy={y(latest.pe)} r="4.5" className="fill-accent stroke-surface" strokeWidth="2" />
        <text x={x(points.length - 1)} y={Math.max(top + 7, y(latest.pe) - 7)} textAnchor="end"
          className="fill-current text-[9px] font-medium text-accent">{fmt(latest.pe)}</text>
        {labels.map((point, index) => <text key={`${point.date}-${index}`}
          x={x(index === 0 ? 0 : index === 1 ? Math.floor((points.length - 1) / 2) : points.length - 1)}
          y={height - 8} textAnchor={index === 0 ? 'start' : index === 2 ? 'end' : 'middle'}
          className="fill-current text-[8px] text-muted">{point.date}</text>)}
      </svg>
    </div>
    <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-muted">
      <span>{result.note}</span>
      <Link to={sourceLink} className="text-accent underline">查看估值来源与更新 ↗</Link>
    </div>
  </section>
}
