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
          <p className="text-[10px] leading-4 text-muted">{result.note}</p>
        </div>
      ) : <Notice empty={result?.reason || '恐贪指数数据不足'} />}
    </div>
  )
}
