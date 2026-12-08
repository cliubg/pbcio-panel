import type { IndexRelativeAnalysis } from '@/lib/pbcioTypes'
import { Metrics, Notice } from '../ui'

type RollingLinkage = NonNullable<IndexRelativeAnalysis['rolling_linkage']>
type RollingPoint = NonNullable<RollingLinkage['points']>[number]

function fmt(value: number | null | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function LinkPanel({
  title, points, field, color, domain,
}: {
  title: string
  points: RollingPoint[]
  field: 'correlation' | 'beta'
  color: string
  domain: [number, number]
}) {
  const valid = points.flatMap((point, index) =>
    typeof point[field] === 'number' && Number.isFinite(point[field])
      ? [{ ...point, value: Number(point[field]), index }]
      : [])
  const width = 560
  const height = 190
  const left = 42
  const right = 14
  const top = 22
  const bottom = 30
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const x = (index: number) => left + index / Math.max(1, points.length - 1) * plotWidth
  const y = (value: number) => top + (domain[1] - value) / Math.max(1e-9, domain[1] - domain[0]) * plotHeight
  const line = valid.map(point => `${x(point.index).toFixed(1)},${y(point.value).toFixed(1)}`).join(' ')
  const latest = valid.at(-1)
  const labels = points.length ? [points[0], points[Math.floor((points.length - 1) / 2)], points.at(-1)!] : []
  return (
    <div className="rounded-lg border border-border bg-base/20 p-3">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-foreground">{title}</h4>
        <span className="font-mono text-xs text-foreground">{fmt(latest?.value)}</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 w-full" role="img"
        aria-label={`${title}历史轨迹`}>
        {[domain[1], (domain[0] + domain[1]) / 2, domain[0]].map(value => <g key={value}>
          <line x1={left} x2={width - right} y1={y(value)} y2={y(value)}
            className={Math.abs(value) < 1e-9 ? 'stroke-muted/70' : 'stroke-border'}
            strokeDasharray={Math.abs(value) < 1e-9 ? undefined : '3 5'} />
          <text x={left - 6} y={y(value) + 3} textAnchor="end" className="fill-current text-[8px] text-muted">
            {value.toFixed(1)}
          </text>
        </g>)}
        <polyline points={line} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
        {latest && <>
          <circle cx={x(latest.index)} cy={y(latest.value)} r="4" fill={color} className="stroke-surface" strokeWidth="2" />
          <text x={x(latest.index)} y={Math.max(top + 7, y(latest.value) - 7)} textAnchor="end"
            className="fill-current text-[8px]" style={{ fill: color }}>{fmt(latest.value)}</text>
        </>}
        {labels.map((point, index) => <text key={`${point?.date}-${index}`} x={x(index === 0 ? 0 : index === 1 ? Math.floor((points.length - 1) / 2) : points.length - 1)}
          y={height - 8} textAnchor={index === 0 ? 'start' : index === 2 ? 'end' : 'middle'}
          className="fill-current text-[8px] text-muted">{point?.date}</text>)}
      </svg>
    </div>
  )
}

export function RollingLinkageChart({ data }: { data?: RollingLinkage }) {
  if (!data) return null
  if (!data.available || !data.points?.length) {
    return <section className="rounded-lg border border-border p-3" aria-label="指数滚动联动">
      <h4 className="text-xs font-medium text-foreground">60 日滚动联动</h4>
      <Notice empty={data.reason || '共同日收益不足，暂不能计算滚动相关与 Beta'} />
    </section>
  }
  const points = data.points
  const betaValues = points.flatMap(point =>
    typeof point.beta === 'number' && Number.isFinite(point.beta) ? [point.beta] : [])
  const betaLow = Math.min(0, 1, ...betaValues)
  const betaHigh = Math.max(0, 1, ...betaValues)
  const betaPad = Math.max(0.2, (betaHigh - betaLow) * 0.12)
  return (
    <section className="space-y-3 rounded-lg border border-border p-3" aria-label="指数滚动联动">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="text-xs font-medium text-foreground">{data.window_days ?? 60} 日滚动相关与 Beta</h4>
          <p className="mt-1 text-[10px] leading-4 text-secondary">静态 Beta 和相关系数可能掩盖联动切换；这里用相同共同交易日逐窗回看，观察敏感度与同步性是否变化。</p>
        </div>
        <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">
          截至 {data.latest_date || '—'} · {data.rolling_windows ?? '—'} 个滚动窗口
        </span>
      </div>
      <Metrics items={[
        { label: '最新滚动相关', value: fmt(data.latest_correlation), note: `${data.window_days ?? 60} 个共同日收益` },
        { label: '最新滚动 Beta', value: fmt(data.latest_beta), note: '对基准日收益敏感度' },
        { label: '相关区间', value: `${fmt(data.correlation_min)} ~ ${fmt(data.correlation_max)}`, note: '全部滚动窗口低点至高点' },
        { label: 'Beta 区间', value: `${fmt(data.beta_min)} ~ ${fmt(data.beta_max)}`, note: '全部滚动窗口低点至高点' },
      ]} />
      <div className="grid gap-3 lg:grid-cols-2">
        <LinkPanel title="滚动相关系数" points={points} field="correlation" color="#2563eb" domain={[-1, 1]} />
        <LinkPanel title="滚动 Beta" points={points} field="beta" color="#d97706"
          domain={[betaLow - betaPad, betaHigh + betaPad]} />
      </div>
      {data.note && <p className="text-[10px] leading-4 text-muted">{data.note}</p>}
    </section>
  )
}
