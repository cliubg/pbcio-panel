import type { IndexDrawdownAnalysis } from '@/lib/pbcioTypes'
import { Metrics, Notice } from '../ui'

function signed(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}%`
}

function days(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${value} 天` : '—'
}

function UnderwaterChart({ data }: { data: IndexDrawdownAnalysis }) {
  const series = data.series ?? []
  if (series.length < 2) return <Notice empty="水下曲线样本不足" />
  const width = 680
  const height = 226
  const left = 44
  const right = 16
  const top = 18
  const bottom = 30
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const values = series.map(point => point.drawdown_pct)
  const minimum = Math.min(0, data.max_drawdown_pct ?? 0, ...values)
  const domainMin = Math.min(-1, minimum * 1.08)
  const x = (index: number) => left + index / Math.max(1, series.length - 1) * plotWidth
  const y = (value: number) => top + (0 - value) / Math.max(0.1, -domainMin) * plotHeight
  const line = series.map((point, index) => `${x(index).toFixed(1)},${y(point.drawdown_pct).toFixed(1)}`).join(' ')
  const area = `${x(0).toFixed(1)},${y(0).toFixed(1)} ${line} ${x(series.length - 1).toFixed(1)},${y(0).toFixed(1)}`
  const maxTroughIndex = data.max_drawdown_trough_date
    ? series.findIndex(point => point.date === data.max_drawdown_trough_date)
    : -1
  const latest = series[series.length - 1]
  const gridValues = [0, domainMin / 2, domainMin]
  return (
    <div className="rounded-lg border border-border bg-base/20 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-foreground">水下曲线</h4>
        <span className="text-[10px] text-muted">0% 为历史新高 · 曲线越深表示距峰值回撤越大</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 w-full" role="img"
        aria-label={`指数水下回撤曲线，${series[0].date} 至 ${latest.date}`}>
        <defs>
          <linearGradient id="drawdown-underwater-fill" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="#dc2626" stopOpacity="0.06" />
            <stop offset="100%" stopColor="#dc2626" stopOpacity="0.28" />
          </linearGradient>
        </defs>
        {gridValues.map((value, index) => (
          <g key={value}>
            <line x1={left} x2={width - right} y1={y(value)} y2={y(value)}
              className={index === 0 ? 'stroke-muted/70' : 'stroke-border'} strokeDasharray={index === 0 ? undefined : '3 5'} />
            <text x={left - 6} y={y(value) + 3} textAnchor="end" className="fill-current text-[8px] text-muted">{value.toFixed(1)}%</text>
          </g>
        ))}
        <polygon points={area} fill="url(#drawdown-underwater-fill)" />
        <polyline points={line} fill="none" stroke="#dc2626" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" />
        {maxTroughIndex >= 0 && <g>
          <line x1={x(maxTroughIndex)} x2={x(maxTroughIndex)} y1={top} y2={height - bottom}
            stroke="#991b1b" strokeDasharray="3 4" opacity="0.55" />
          <circle cx={x(maxTroughIndex)} cy={y(series[maxTroughIndex].drawdown_pct)} r="4"
            fill="#991b1b" className="stroke-surface" strokeWidth="2" />
          <text x={x(maxTroughIndex)} y={top + 10} textAnchor="middle" className="fill-current text-[8px] text-bear">
            最大回撤 {signed(series[maxTroughIndex].drawdown_pct)}
          </text>
        </g>}
        <circle cx={x(series.length - 1)} cy={y(latest.drawdown_pct)} r="4.5"
          fill="#dc2626" className="stroke-surface" strokeWidth="2" />
        {[series[0], series[Math.floor((series.length - 1) / 2)], latest].map((point, index) => (
          <text key={`${point.date}-${index}`}
            x={x(index === 0 ? 0 : index === 1 ? Math.floor((series.length - 1) / 2) : series.length - 1)}
            y={height - 7} textAnchor={index === 0 ? 'start' : index === 2 ? 'end' : 'middle'}
            className="fill-current text-[9px] text-muted">{point.date}</text>
        ))}
      </svg>
      <div className="flex flex-wrap gap-3 text-[10px] text-muted">
        <span>当前 <b className="font-mono text-bear">{signed(data.current_drawdown_pct)}</b></span>
        <span>全历史最大回撤 <b className="font-mono text-bear">{signed(data.max_drawdown_pct)}</b></span>
        <span>样本 <b className="font-mono text-foreground">{data.observations ?? '—'} 日</b></span>
      </div>
    </div>
  )
}

export function DrawdownAnalysisCard({ data }: { data?: IndexDrawdownAnalysis }) {
  if (!data) return null
  if (!data.available) {
    return <section className="rounded-lg border border-border p-3" aria-label="指数回撤分析">
      <h3 className="text-xs font-medium text-foreground">回撤与修复</h3>
      <Notice empty={data.reason || '回撤数据不足'} />
    </section>
  }
  const longest = data.longest_underwater
  return (
    <section className="space-y-3 rounded-lg border border-border p-3" aria-label="指数回撤分析">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-xs font-medium text-foreground">回撤与修复</h3>
          <p className="mt-1 text-[10px] leading-4 text-secondary">按全历史已发布收盘计算距此前峰值的跌幅；修复日为首个重新达到原峰值的发布日。</p>
        </div>
        <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">截至 {data.as_of || '—'}</span>
      </div>
      <Metrics items={[
        {
          label: '当前回撤',
          value: signed(data.current_drawdown_pct),
          note: (data.current_drawdown_pct ?? 0) < 0
            ? `峰值 ${data.current_peak_date || '—'} · 水下 ${days(data.current_underwater_days)}`
            : '当前处于历史新高',
        },
        {
          label: '最大回撤',
          value: signed(data.max_drawdown_pct),
          note: `${data.max_drawdown_peak_date || '—'} 至 ${data.max_drawdown_trough_date || '—'}`,
        },
        {
          label: '最大回撤修复',
          value: data.max_drawdown_recovery_date
            ? days(data.max_drawdown_recovery_calendar_days)
            : '未修复',
          note: data.max_drawdown_recovery_date
            ? `修复日 ${data.max_drawdown_recovery_date}`
            : '峰值后尚未收复',
        },
        {
          label: '最长水下期',
          value: longest ? days(longest.calendar_days) : '—',
          note: longest
            ? `${longest.start_date} 至 ${longest.end_date}${longest.ongoing ? ' · 仍在进行' : ''}`
            : '暂无完整水下期',
        },
      ]} />
      <UnderwaterChart data={data} />
      {data.note && <p className="text-[10px] leading-4 text-muted">{data.note}</p>}
    </section>
  )
}
