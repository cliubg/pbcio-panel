import type { FearGreedResult, IndexAnalysisComponent } from '@/lib/pbcioTypes'
import { Notice } from '../ui'

const BANDS = [
  ['#16a34a', '极度恐惧'],
  ['#84cc16', '恐惧'],
  ['#94a3b8', '中性'],
  ['#f59e0b', '贪婪'],
  ['#dc2626', '极度贪婪'],
] as const

function polar(angle: number, radius = 78): [number, number] {
  const radians = (angle * Math.PI) / 180
  return [100 + radius * Math.cos(radians), 100 + radius * Math.sin(radians)]
}

function arcPath(start: number, end: number): string {
  const [x1, y1] = polar(start)
  const [x2, y2] = polar(end)
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A 78 78 0 0 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`
}

function fmt(value: number | undefined, digits = 1): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function scoreColor(score: number): string {
  if (score < 20) return BANDS[0][0]
  if (score < 40) return BANDS[1][0]
  if (score < 60) return BANDS[2][0]
  if (score < 80) return BANDS[3][0]
  return BANDS[4][0]
}

function FearGreedGauge({ score }: { score: number }) {
  const [needleX, needleY] = polar(180 + score * 1.8, 60)
  return (
    <svg viewBox="0 0 200 118" className="h-32 w-56 shrink-0" role="img" aria-label={`恐贪指数 ${score}`}>
      {BANDS.map(([color], index) => (
        <path key={color} d={arcPath(180 + index * 36, 180 + (index + 1) * 36)}
          fill="none" stroke={color} strokeWidth={14} strokeLinecap="butt" />
      ))}
      <line x1={100} y1={100} x2={needleX} y2={needleY} stroke="currentColor" strokeWidth={3} strokeLinecap="round" />
      <circle cx={100} cy={100} r={5} fill="currentColor" />
      <text x={100} y={84} textAnchor="middle" className="fill-current text-[22px] font-semibold">{score.toFixed(0)}</text>
      <text x={8} y={114} className="fill-current text-[10px] opacity-60">0</text>
      <text x={192} y={114} textAnchor="end" className="fill-current text-[10px] opacity-60">100</text>
    </svg>
  )
}

function ComponentBar({ component }: { component: IndexAnalysisComponent }) {
  if (!component.available) {
    return (
      <li className="space-y-1">
        <div className="flex items-center justify-between text-xs">
          <span className="text-secondary">{component.label}</span>
          <span className="text-muted">缺数据</span>
        </div>
        {component.note && <p className="text-[10px] leading-4 text-muted">{component.note}</p>}
      </li>
    )
  }
  const score = typeof component.score === 'number' ? component.score : 50
  return (
    <li className="space-y-1">
      <div className="flex items-center justify-between text-xs">
        <span className="text-secondary">{component.label}</span>
        <span className="font-mono text-foreground">{fmt(component.value)}{component.unit || ''} · {score.toFixed(0)}</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-elevated" role="img" aria-label={`${component.label}得分 ${score.toFixed(0)}`}>
        <div className="h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, score))}%`, backgroundColor: scoreColor(score) }} />
      </div>
      {component.note && <p className="text-[10px] leading-4 text-muted">{component.note}</p>}
    </li>
  )
}

function FearGreedHistoryChart({ result }: { result: FearGreedResult }) {
  const history = result.history ?? []
  if (history.length < 2) return null
  const width = 640
  const height = 170
  const left = 36
  const right = 14
  const top = 12
  const bottom = 26
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const x = (index: number) => left + index / (history.length - 1) * plotWidth
  const y = (score: number) => top + (100 - score) / 100 * plotHeight
  const line = history.map((point, index) => `${x(index).toFixed(1)},${y(point.score).toFixed(1)}`).join(' ')
  const latest = history[history.length - 1]
  const middle = history[Math.floor((history.length - 1) / 2)]
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-[11px] font-medium text-foreground">恐贪轨迹</h4>
        <span className="text-[10px] text-muted">最近 {history.length} 个交易日</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="h-44 w-full" role="img"
        aria-label={`恐贪指数历史轨迹，${history[0].date} 至 ${latest.date}`}>
        {[[0, 20, BANDS[0][0]], [20, 40, BANDS[1][0]], [40, 60, BANDS[2][0]], [60, 80, BANDS[3][0]], [80, 100, BANDS[4][0]]].map(([low, high, color]) => (
          <rect key={String(low)} x={left} y={y(Number(high))} width={plotWidth} height={Math.abs(y(Number(low)) - y(Number(high)))} fill={String(color)} opacity={0.07} />
        ))}
        {[20, 40, 60, 80].map(value => (
          <g key={value}>
            <line x1={left} x2={width - right} y1={y(value)} y2={y(value)} className="stroke-border" strokeDasharray="3 5" />
            <text x={left - 6} y={y(value) + 3} textAnchor="end" className="fill-current text-[9px] text-muted">{value}</text>
          </g>
        ))}
        <polyline points={line} fill="none" className="stroke-accent" strokeWidth={2.2} strokeLinejoin="round" strokeLinecap="round" />
        <circle cx={x(history.length - 1)} cy={y(latest.score)} r={4} fill={scoreColor(latest.score)} />
        {[history[0], middle, latest].map((point, index) => (
          <text key={`${point.date}-${index}`} x={x(index === 0 ? 0 : index === 1 ? Math.floor((history.length - 1) / 2) : history.length - 1)}
            y={height - 7} textAnchor={index === 0 ? 'start' : index === 2 ? 'end' : 'middle'} className="fill-current text-[9px] text-muted">
            {point.date}
          </text>
        ))}
      </svg>
    </div>
  )
}

function RegimeDistribution({ result }: { result: FearGreedResult }) {
  const distribution = result.regime_distribution ?? []
  if (!distribution.length) return null
  const colors = new Map<string, string>(BANDS.map(([color, label]) => [label, color]))
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-[11px] font-medium text-foreground">历史区间分布</h4>
        {typeof result.history_change_20d === 'number' && (
          <span className={`text-[10px] ${result.history_change_20d >= 0 ? 'text-danger' : 'text-success'}`}>近 20 日 {result.history_change_20d > 0 ? '+' : ''}{result.history_change_20d.toFixed(1)}</span>
        )}
      </div>
      <div className="flex h-2.5 overflow-hidden rounded-full bg-elevated" role="img" aria-label="恐贪指数历史区间分布">
        {distribution.filter(item => item.pct > 0).map(item => (
          <div key={item.label} style={{ width: `${item.pct}%`, backgroundColor: colors.get(item.label) }} title={`${item.label} ${item.count} 日 · ${item.pct}%`} />
        ))}
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-1 text-[9px] text-muted">
        {distribution.map(item => <span key={item.label}>{item.label} {item.pct.toFixed(1)}% · {item.count} 日</span>)}
      </div>
    </div>
  )
}

export function FearGreedCard({ result }: { result?: FearGreedResult }) {
  return (
    <div className="rounded-lg border border-border p-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-xs font-medium text-foreground">恐贪指数</h3>
        {result?.available && <span className="text-xs font-medium" style={{ color: scoreColor(result.score ?? 50) }}>{result.label}</span>}
      </div>
      {result?.available ? (
        <div className="mt-2 space-y-2">
          <div className="flex flex-wrap items-center gap-3">
            <FearGreedGauge score={result.score ?? 50} />
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap gap-2 text-[10px] text-muted">
                {BANDS.map(([color, label]) => (
                  <span key={label} className="inline-flex items-center gap-1">
                    <span className="size-2 rounded-full" style={{ backgroundColor: color }} />{label}
                  </span>
                ))}
              </div>
              <p className="text-xs leading-5 text-secondary">综合分 {fmt(result.score, 1)}，样本 {result.observations} 个交易日。</p>
            </div>
          </div>
          <ul className="space-y-2">
            {(result.components ?? []).map(component => <ComponentBar key={component.key} component={component} />)}
          </ul>
          <FearGreedHistoryChart result={result} />
          <RegimeDistribution result={result} />
          <p className="text-[10px] leading-4 text-muted">{result.note}</p>
        </div>
      ) : <Notice empty={result?.reason || '恐贪指数数据不足'} />}
    </div>
  )
}
