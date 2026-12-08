import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '@/lib/api'
import { ComparisonChart, Notice } from '../ui'

function fmt(value: number | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function signed(value: number | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}`
}

export function IndexMarketOverview() {
  const query = useQuery({
    queryKey: ['pbcio', 'index-market-overview'],
    queryFn: api.pbcioIndexMarketOverview,
    staleTime: 300_000,
  })
  const data = query.data
  const availableMarkets = data?.markets.filter(market => market.available) ?? []
  return (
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
  )
}
