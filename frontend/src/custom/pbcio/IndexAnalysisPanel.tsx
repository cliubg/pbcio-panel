import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import type { ErpSeriesPoint, IndexAnalysisComponent } from '@/lib/pbcioTypes'
import { Notice, Tabs } from './ui'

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

function ErpSparkline({ points }: { points: ErpSeriesPoint[] }) {
  if (points.length < 2) return null
  const values = points.map(point => point.erp)
  const low = Math.min(...values)
  const high = Math.max(...values)
  const span = high - low || 1
  const coords = points.map((point, index) => {
    const x = (index / (points.length - 1)) * 240
    const y = 52 - ((point.erp - low) / span) * 44
    return `${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
  return (
    <svg viewBox="0 0 240 60" className="h-16 w-full text-accent" role="img" aria-label="股债收益差历史曲线">
      <polyline points={coords} fill="none" stroke="currentColor" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  )
}

function MetricCard({ label, value, unit = '', tone = '', hint }: {
  label: string; value: number | undefined; unit?: string; tone?: string; hint?: string
}) {
  return (
    <div className="rounded-lg border border-border p-2.5">
      <div className="text-[11px] text-secondary">{label}</div>
      <div className={`mt-1 text-base font-semibold ${tone || 'text-foreground'}`}>{fmt(value, 2)}{value === undefined ? '' : unit}</div>
      {hint && <div className="mt-0.5 text-[10px] text-muted">{hint}</div>}
    </div>
  )
}

export function IndexAnalysisPanel({ symbol, name }: { symbol: string; name?: string }) {
  const [bondMarket, setBondMarket] = useState<'CN' | 'US'>('CN')
  const query = useQuery({
    queryKey: ['pbcio', 'index-analysis', symbol, bondMarket],
    queryFn: () => api.pbcioIndexAnalysis(symbol, bondMarket),
    enabled: Boolean(symbol),
    staleTime: 60_000,
  })
  const data = query.data
  const fearGreed = data?.fear_greed
  const erp = data?.erp
  const metrics = data?.metrics
  const asOf = metrics?.as_of || fearGreed?.as_of

  return (
    <section className="rounded-card border border-border bg-surface p-4" aria-label="指数分析">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-foreground">指数分析</h2>
          <p className="mt-0.5 text-xs text-secondary">{name || symbol} · {asOf || '读取中'} · 恐贪指数与股债收益差</p>
        </div>
        <Tabs value={bondMarket} choices={[['CN', '中国国债 10Y'], ['US', '美国国债 10Y']]}
          onChange={value => setBondMarket(value as 'CN' | 'US')} />
      </div>

      <Notice error={query.error} loading={query.isLoading} />

      {data && (
        <div className="mt-3 space-y-3">
          <div className="grid gap-3 xl:grid-cols-2">
            <div className="rounded-lg border border-border p-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-xs font-medium text-foreground">恐贪指数</h3>
                {fearGreed?.available && <span className="text-xs font-medium" style={{ color: scoreColor(fearGreed.score ?? 50) }}>{fearGreed.label}</span>}
              </div>
              {fearGreed?.available ? (
                <div className="mt-2 space-y-2">
                  <div className="flex flex-wrap items-center gap-3">
                    <FearGreedGauge score={fearGreed.score ?? 50} />
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap gap-2 text-[10px] text-muted">
                        {BANDS.map(([color, label]) => (
                          <span key={label} className="inline-flex items-center gap-1">
                            <span className="size-2 rounded-full" style={{ backgroundColor: color }} />{label}
                          </span>
                        ))}
                      </div>
                      <p className="text-xs leading-5 text-secondary">综合分 {fmt(fearGreed.score, 1)}，样本 {fearGreed.observations} 个交易日。</p>
                    </div>
                  </div>
                  <ul className="space-y-2">
                    {(fearGreed.components ?? []).map(component => <ComponentBar key={component.key} component={component} />)}
                  </ul>
                  <p className="text-[10px] leading-4 text-muted">{fearGreed.note}</p>
                </div>
              ) : <Notice empty={fearGreed?.reason} />}
            </div>

            <div className="rounded-lg border border-border p-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-xs font-medium text-foreground">股债收益差</h3>
                <span className="text-[10px] text-muted">{bondMarket === 'CN' ? '中债 10Y' : '美债 10Y'}</span>
              </div>
              {erp?.available ? (
                <div className="mt-2 space-y-2">
                  <div className="flex flex-wrap items-end gap-2">
                    <span className="text-3xl font-semibold text-foreground">{fmt(erp.latest, 2)}<span className="text-sm">%</span></span>
                    <span className="pb-1 text-xs text-secondary">盈利收益率（1/PE） − 10 年期国债收益率</span>
                  </div>
                  <div className="grid grid-cols-2 gap-2 text-xs md:grid-cols-4">
                    <div><div className="text-muted">历史分位</div><div className="font-mono">{fmt(erp.percentile, 1)}%</div></div>
                    <div><div className="text-muted">均值</div><div className="font-mono">{fmt(erp.mean, 2)}%</div></div>
                    <div><div className="text-muted">-1σ</div><div className="font-mono">{fmt(erp.band_low, 2)}%</div></div>
                    <div><div className="text-muted">+1σ</div><div className="font-mono">{fmt(erp.band_high, 2)}%</div></div>
                  </div>
                  <ErpSparkline points={erp.series ?? []} />
                  <p className="text-[10px] leading-4 text-muted">
                    PE {fmt(erp.latest_pe, 2)} · 10Y {fmt(erp.latest_bond_yield, 2)}% · 样本 {erp.samples} · {erp.bond_source}
                  </p>
                </div>
              ) : <Notice empty={erp?.reason} />}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
            <MetricCard label="20 日动量" value={metrics?.momentum_20d} unit="%" tone={(metrics?.momentum_20d ?? 0) >= 0 ? 'text-bull' : 'text-bear'} />
            <MetricCard label="60 日动量" value={metrics?.momentum_60d} unit="%" tone={(metrics?.momentum_60d ?? 0) >= 0 ? 'text-bull' : 'text-bear'} />
            <MetricCard label="20 日年化波动" value={metrics?.volatility_20d} unit="%" />
            <MetricCard label="52 周回撤" value={metrics?.drawdown_52w} unit="%" tone="text-bear" />
            <MetricCard label="RSI(14)" value={metrics?.rsi_14} />
            <MetricCard label="相对 20 日均线" value={metrics?.ma20_deviation} unit="%" tone={(metrics?.ma20_deviation ?? 0) >= 0 ? 'text-bull' : 'text-bear'} />
          </div>

          <p className="text-[10px] leading-4 text-muted">
            数据来源：日线 {data.sources.daily.join('、') || '未同步'} · 估值 {data.sources.valuation.join('、') || '未同步'} · 债券 {data.sources.bond.join('、') || '未同步'}。缺数据时请到「数据源」启用并同步对应来源。
          </p>
        </div>
      )}
    </section>
  )
}
