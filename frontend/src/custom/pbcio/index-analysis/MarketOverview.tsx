import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '@/lib/api'
import type { IndexMarketOverview } from '@/lib/pbcioTypes'
import { ComparisonChart, Notice } from '../ui'
import { IndexCrossSection } from './IndexCrossSection'

function fmt(value: number | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function signed(value: number | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}`
}

const MARKET_COLORS: Record<string, string> = { CN: '#3b82f6', HK: '#e8973c', US: '#16a085' }

function MarketRiskReturnChart({ markets }: { markets: { name: string; market: string; period_return_pct?: number; volatility_20d?: number; drawdown_52w?: number }[] }) {
  const points = markets.filter(market =>
    typeof market.period_return_pct === 'number'
    && typeof market.volatility_20d === 'number'
    && Number.isFinite(market.period_return_pct)
    && Number.isFinite(market.volatility_20d))
  if (points.length < 2) return null
  const width = 640
  const height = 240
  const left = 48
  const right = 20
  const top = 18
  const bottom = 34
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const xValues = points.map(point => Number(point.volatility_20d))
  const yValues = [...points.map(point => Number(point.period_return_pct)), 0]
  const xLow = Math.min(...xValues) - 2
  const xHigh = Math.max(...xValues) + 2
  const yLow = Math.min(...yValues) - 2
  const yHigh = Math.max(...yValues) + 2
  const x = (value: number) => left + (value - xLow) / Math.max(0.01, xHigh - xLow) * plotWidth
  const y = (value: number) => top + (yHigh - value) / Math.max(0.01, yHigh - yLow) * plotHeight
  const maxDrawdown = Math.max(1, ...points.map(point => Math.abs(Number(point.drawdown_52w || 0))))
  return (
    <div className="rounded-lg border border-border p-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-xs font-medium text-foreground">收益—风险象限</h3>
        <span className="text-[10px] text-muted">横轴：20日波动 · 纵轴：区间收益 · 气泡：回撤</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 h-60 w-full" role="img"
        aria-label="三地宽基收益与风险象限图">
        {[0, 0.5, 1].map(ratio => {
          const value = yLow + (yHigh - yLow) * ratio
          return <g key={ratio}>
            <line x1={left} x2={width - right} y1={y(value)} y2={y(value)} className="stroke-border" strokeDasharray="3 5" />
            <text x={left - 7} y={y(value) + 3} textAnchor="end" className="fill-current text-[9px] text-muted">{value.toFixed(1)}%</text>
          </g>
        })}
        <line x1={left} x2={width - right} y1={y(0)} y2={y(0)} className="stroke-muted/60" />
        {points.map(point => {
          const value = Number(point.period_return_pct)
          const volatility = Number(point.volatility_20d)
          const radius = 6 + Math.abs(Number(point.drawdown_52w || 0)) / maxDrawdown * 7
          return <g key={point.market}>
            <circle cx={x(volatility)} cy={y(value)} r={radius} fill={MARKET_COLORS[point.market]} opacity={0.78} />
            <text x={x(volatility)} y={y(value) - radius - 6} textAnchor="middle" className="fill-current text-[10px] font-medium text-foreground">{point.name}</text>
            <text x={x(volatility)} y={y(value) + radius + 12} textAnchor="middle" className="fill-current text-[9px] text-muted">{signed(value)}% · {fmt(volatility)}%</text>
          </g>
        })}
        {[xLow, (xLow + xHigh) / 2, xHigh].map(value => (
          <text key={value} x={x(value)} y={height - 8} textAnchor={value === xLow ? 'start' : value === xHigh ? 'end' : 'middle'} className="fill-current text-[9px] text-muted">{value.toFixed(1)}%</text>
        ))}
      </svg>
      <p className="text-[10px] leading-4 text-muted">位置仅描述所选区间的收益与风险，不构成跨市场买卖建议；不同币种收益未做汇率换算。</p>
    </div>
  )
}

function MarketLeadership({ markets }: { markets: { name: string; period_return_pct?: number; volatility_20d?: number; drawdown_52w?: number }[] }) {
  const available = markets.filter(market => typeof market.period_return_pct === 'number')
  if (!available.length) return null
  const leader = [...available].sort((left, right) => Number(right.period_return_pct) - Number(left.period_return_pct))[0]
  const calmest = [...available].sort((left, right) => Number(left.volatility_20d) - Number(right.volatility_20d))[0]
  const deepest = [...available].sort((left, right) => Number(left.drawdown_52w) - Number(right.drawdown_52w))[0]
  return (
    <div className="grid gap-2 rounded-lg border border-border bg-base/30 p-3 text-xs sm:grid-cols-3">
      <div><span className="text-muted">区间收益领先</span><div className="mt-1 font-medium text-foreground">{leader.name} · <span className={Number(leader.period_return_pct) >= 0 ? 'text-bull' : 'text-bear'}>{signed(leader.period_return_pct)}%</span></div></div>
      <div><span className="text-muted">20日波动最低</span><div className="mt-1 font-medium text-foreground">{calmest.name} · {fmt(calmest.volatility_20d)}%</div></div>
      <div><span className="text-muted">52周回撤最深</span><div className="mt-1 font-medium text-foreground">{deepest.name} · {fmt(deepest.drawdown_52w)}%</div></div>
    </div>
  )
}

function MarketQuality({ markets }: { markets: IndexMarketOverview['markets'] }) {
  const available = markets.filter(market => market.available && market.quality)
  if (!available.length) return null
  return (
    <section className="space-y-2 rounded-lg border border-border bg-base/30 p-3" aria-label="跨市场数据质量">
      <div>
        <h3 className="text-xs font-medium text-foreground">跨市场数据质量</h3>
        <p className="mt-1 text-[10px] leading-4 text-secondary">先核对各市场实际发布范围和共同日样本，再解释归一走势；最新日不同的来源不会被前值填充。</p>
      </div>
      <div className="grid gap-2 md:grid-cols-3">
        {available.map(market => {
          const quality = market.quality!
          const aligned = quality.status === 'aligned'
          return (
            <div key={market.symbol} className="rounded-md border border-border bg-surface/60 p-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-foreground">{market.name}</span>
                <span className={`rounded-full px-1.5 py-0.5 text-[9px] ${aligned ? 'bg-success/10 text-success' : 'bg-warning/10 text-warning'}`}>
                  {aligned ? '共同日对齐' : quality.status === 'insufficient' ? '共同日不足' : `最新日滞后 ${quality.latest_lag_days ?? '—'} 天`}
                </span>
              </div>
              <div className="mt-1 text-[10px] text-secondary">{market.source || '来源未注明'} · {quality.first_date} → {quality.latest_date}</div>
              <div className="mt-1 text-[10px] text-muted">共同日 {quality.common_observations}/{quality.observations} 个观察 · 占本市场样本 {quality.common_coverage_pct.toFixed(1)}%</div>
            </div>
          )
        })}
      </div>
    </section>
  )
}

export function IndexMarketOverview() {
  const query = useQuery({
    queryKey: ['pbcio', 'index-market-overview'],
    queryFn: api.pbcioIndexMarketOverview,
    staleTime: 300_000,
  })
  const data = query.data
  const availableMarkets = data?.markets.filter(market => market.available) ?? []
  return <>
    <section className="rounded-card border border-border bg-surface p-4" aria-label="三地宽基总览">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-foreground">三地宽基总览</h2>
          <p className="mt-1 text-xs leading-5 text-secondary">沪深300、恒生指数与标普500在同一已发布日期集合上归一比较；先看区域相对走势，再进入单一指数拆解。</p>
        </div>
        {data?.common_start && <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">{data.common_start} → {data.common_end} · {data.common_observations} 个共同日</span>}
      </div>
      <Notice error={query.error} loading={query.isLoading} />
      {data && !data.available && <Notice empty={data.reason} />}
      {data && (
        <div className="mt-3 space-y-3">
          <div className="grid gap-2 md:grid-cols-3">
            {data.markets.map(market => (
              <div key={market.symbol} className={`rounded-lg border p-3 ${market.available ? 'border-border bg-base/30' : 'border-warning/30 bg-warning/5'}`}>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <Link to={`/research/indices?market=${market.market}&symbol=${encodeURIComponent(market.symbol)}`}
                      className="text-sm font-medium text-accent hover:underline">{market.name}</Link>
                    <div className="mt-0.5 font-mono text-[10px] text-muted">{market.symbol} · {market.latest_date || '无数据'}</div>
                  </div>
                  <span className="rounded bg-elevated px-1.5 py-0.5 text-[10px] text-secondary">{market.market}</span>
                </div>
                {market.available ? (
                  <>
                    <div className={`mt-3 font-mono text-xl font-semibold ${(market.period_return_pct ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>{signed(market.period_return_pct)}%</div>
                    <div className="mt-0.5 text-[10px] text-muted">区间价格变化 · 共同日期基期</div>
                    <div className="mt-2 grid grid-cols-2 gap-2 border-t border-border pt-2 text-[10px] text-secondary">
                      <span>20日波动 <b className="font-mono text-foreground">{fmt(market.volatility_20d)}%</b></span>
                      <span>52周回撤 <b className="font-mono text-foreground">{fmt(market.drawdown_52w)}%</b></span>
                    </div>
                  </>
                ) : <p className="mt-3 text-xs leading-5 text-secondary">{market.reason}</p>}
              </div>
            ))}
          </div>
          <MarketQuality markets={data.markets} />
          <MarketLeadership markets={data.markets} />
          <MarketRiskReturnChart markets={data.markets} />
          {data.available && data.series.length >= 2 && (
            <div className="rounded-lg border border-border p-3">
              <div className="mb-2 flex items-center justify-between gap-2">
                <h3 className="text-xs font-medium text-foreground">共同日期归一走势</h3>
                <span className="text-[10px] text-muted">首日 = 100</span>
              </div>
              <ComparisonChart series={data.series} scope="index-market-overview" />
            </div>
          )}
          {data.note && <p className="text-[10px] leading-4 text-muted">{data.note}</p>}
          {data.warnings?.map(warning => <p key={warning} className="text-[10px] leading-4 text-warning">{warning}</p>)}
          {availableMarkets.length < data.markets.length && (
            <p className="text-[10px] text-secondary">缺口市场：{[...data.markets].filter(market => !market.available).map(market => market.name).join('、')}。可在对应数据源页同步日线后再比较。</p>
          )}
        </div>
      )}
    </section>
    <IndexCrossSection />
  </>
}
