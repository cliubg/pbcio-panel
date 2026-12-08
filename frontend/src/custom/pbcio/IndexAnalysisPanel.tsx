import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '@/lib/api'
import type { IndexAnalysis } from '@/lib/pbcioTypes'
import { ErpCard } from './index-analysis/ErpCard'
import { DrawdownAnalysisCard } from './index-analysis/DrawdownAnalysisCard'
import { FearGreedCard } from './index-analysis/FearGreedCard'
import { HoldingPeriodDistribution } from './index-analysis/HoldingPeriodDistribution'
import { IndexAnalysisOverview } from './index-analysis/IndexAnalysisOverview'
import { MonthlyReturnHeatmap } from './index-analysis/MonthlyReturnHeatmap'
import { RelativeStrengthCard } from './index-analysis/RelativeStrengthCard'
import { RiskMatrix } from './index-analysis/RiskMatrix'
import { SentimentValuationQuadrant } from './index-analysis/SentimentValuationQuadrant'
import { TrendRiskCard } from './index-analysis/TrendRiskCard'
import { ValuationHistoryCard } from './index-analysis/ValuationHistoryCard'
import { Notice, Tabs } from './ui'

function fmt(value: number | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function signed(value: number | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}`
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

function AnalysisSummary({ data, bondMarket }: { data: IndexAnalysis; bondMarket: 'CN' | 'US' }) {
  const statements = []
  if (data.fear_greed.available) {
    statements.push(`恐贪 ${fmt(data.fear_greed.score, 1)}（${data.fear_greed.label}）`)
  }
  if (data.erp.available) {
    statements.push(
      `股债收益差 ${fmt(data.erp.latest)}%（${bondMarket === 'CN' ? '中债' : '美债'} 10Y，历史分位 ${fmt(data.erp.percentile, 1)}%，Z ${signed(data.erp.zscore)}σ）`,
    )
  }
  if (data.metrics.available) {
    statements.push(
      `20 日动量 ${signed(data.metrics.momentum_20d)}%，年化波动 ${fmt(data.metrics.volatility_20d)}%，52 周回撤 ${signed(data.metrics.drawdown_52w)}%`,
    )
  }
  if (!statements.length) return null
  return (
    <div className="rounded-lg border border-accent/20 bg-accent/5 p-3">
      <div className="text-[10px] font-medium uppercase tracking-wide text-muted">当前读数</div>
      <p className="mt-1 text-sm leading-6 text-foreground">{statements.join('；')}。</p>
      <p className="mt-1 text-[10px] leading-4 text-muted">分位和 Z 值描述历史位置，不构成买卖信号；各指标严格使用页面标明的截止日。</p>
    </div>
  )
}

function SourceStatus({ data, symbol }: { data: IndexAnalysis; symbol: string }) {
  const items = [
    { label: '指数日线', values: data.sources.daily, dataset: 'daily', date: data.metrics?.as_of },
    { label: '指数估值', values: data.sources.valuation, dataset: 'index_valuation', date: data.valuation_history?.latest_date },
    { label: '国债曲线', values: data.sources.bond, dataset: 'yield_curve', date: data.erp?.available ? data.erp.latest_date : undefined },
  ]
  return (
    <section className="space-y-2 rounded-lg border border-border p-3" aria-label="指数分析来源状态">
      <div>
        <h3 className="text-xs font-medium text-foreground">数据来源与截止日</h3>
        <p className="mt-1 text-[10px] text-secondary">三个输入分别保留来源和日期；缺口直接进入原数据源配置与同步入口。</p>
      </div>
      <div className="grid gap-2 md:grid-cols-3">
        {items.map(item => {
          const link = '/settings?' + new URLSearchParams({
            tab: 'data-sources', source_view: 'routing', dataset: item.dataset, symbol,
          })
          const available = item.values.length > 0
          return (
            <div key={item.dataset} className="rounded-md border border-border bg-base/30 p-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-foreground">{item.label}</span>
                <span className={`rounded-full px-1.5 py-0.5 text-[9px] ${available ? 'bg-success/10 text-success' : 'bg-warning/10 text-warning'}`}>
                  {available ? item.date ? '已发布' : '来源已登记' : '缺口'}
                </span>
              </div>
              <div className="mt-1 text-[10px] text-secondary">{available ? item.values.join('、') : '未同步来源'}</div>
              <div className="mt-1 text-[10px] text-muted">{item.date ? `截至 ${item.date}` : '日期未确认'}</div>
              <Link to={link} className="mt-1 inline-flex text-[10px] text-accent underline">打开来源卡片 ↗</Link>
            </div>
          )
        })}
      </div>
    </section>
  )
}

function preferredBenchmark(symbol: string): string {
  if (symbol.endsWith('.US')) return symbol === 'SPX.US' ? 'NDX.US' : 'SPX.US'
  if (symbol.endsWith('.HK')) return 'HSI.HK'
  return symbol === '000300.SH' ? '000905.SH' : '000300.SH'
}

export function IndexAnalysisPanel({ symbol, name, start, end }: {
  symbol: string
  name?: string
  start?: string
  end?: string
}) {
  const [bondMarket, setBondMarket] = useState<'CN' | 'US'>('CN')
  const [relativeBenchmark, setRelativeBenchmark] = useState(() => preferredBenchmark(symbol))
  useEffect(() => {
    setRelativeBenchmark(preferredBenchmark(symbol))
  }, [symbol])
  const query = useQuery({
    queryKey: ['pbcio', 'index-analysis', symbol, bondMarket],
    queryFn: () => api.pbcioIndexAnalysis(symbol, bondMarket),
    enabled: Boolean(symbol),
    staleTime: 60_000,
  })
  const matrix = useQuery({
    queryKey: ['pbcio', 'index-risk-matrix'],
    queryFn: api.pbcioIndexRiskMatrix,
    enabled: Boolean(symbol),
    staleTime: 300_000,
  })
  const relative = useQuery({
    queryKey: ['pbcio', 'index-relative', symbol, relativeBenchmark, start || '', end || ''],
    queryFn: () => api.pbcioIndexRelative(symbol, relativeBenchmark, start, end),
    enabled: Boolean(symbol && relativeBenchmark),
    staleTime: 60_000,
  })
  const data = query.data
  const asOf = data?.metrics?.as_of || data?.fear_greed?.as_of

  return (
    <section className="space-y-3 rounded-card border border-border bg-surface p-4" aria-label="指数分析">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-foreground">指数分析</h2>
          <p className="mt-0.5 text-xs text-secondary">{name || symbol} · {asOf || '读取中'} · 恐贪、股债收益差与趋势风险</p>
        </div>
        <Tabs value={bondMarket} choices={[['CN', '中国国债 10Y'], ['US', '美国国债 10Y']]}
          onChange={value => setBondMarket(value as 'CN' | 'US')} />
      </div>

      <Notice error={query.error} loading={query.isLoading} />
      {data && (
        <div className="space-y-3">
          <IndexAnalysisOverview data={data} />
          <AnalysisSummary data={data} bondMarket={bondMarket} />
          <SourceStatus data={data} symbol={symbol} />
          <div className="grid gap-3 xl:grid-cols-2">
            <FearGreedCard result={data.fear_greed} />
            <ErpCard result={data.erp} bondMarket={bondMarket} symbol={symbol} marketAsOf={data.metrics?.as_of} />
          </div>
          <SentimentValuationQuadrant fear={data.fear_greed} erp={data.erp} />
          <ValuationHistoryCard result={data.valuation_history} symbol={symbol} />

          <section className="space-y-2" aria-label="趋势与风险指标">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-xs font-medium text-foreground">趋势与风险</h3>
              <span className="text-[10px] text-muted">{data.metrics?.available ? `${data.metrics.observations ?? '—'} 个观察日` : ''}</span>
            </div>
            {data.metrics?.available ? (
              <div className="space-y-2">
                <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
                  <MetricCard label="20 日动量" value={data.metrics.momentum_20d} unit="%" tone={(data.metrics.momentum_20d ?? 0) >= 0 ? 'text-bull' : 'text-bear'} />
                  <MetricCard label="60 日动量" value={data.metrics.momentum_60d} unit="%" tone={(data.metrics.momentum_60d ?? 0) >= 0 ? 'text-bull' : 'text-bear'} />
                  <MetricCard label="20 日年化波动" value={data.metrics.volatility_20d} unit="%" />
                  <MetricCard label="52 周回撤" value={data.metrics.drawdown_52w} unit="%" tone="text-bear" />
                  <MetricCard label="RSI(14)" value={data.metrics.rsi_14} />
                  <MetricCard label="相对 20 日均线" value={data.metrics.ma20_deviation} unit="%" tone={(data.metrics.ma20_deviation ?? 0) >= 0 ? 'text-bull' : 'text-bear'} />
                </div>
                <TrendRiskCard metrics={data.metrics} />
                <DrawdownAnalysisCard data={data.drawdown} />
              </div>
            ) : <Notice empty={data.metrics?.reason || '趋势与风险数据不足'} />}
          </section>

          <HoldingPeriodDistribution result={data.holding_periods} />
          <MonthlyReturnHeatmap result={data.monthly_returns} />
          <RelativeStrengthCard data={relative.data} loading={relative.isLoading} error={relative.error}
            symbol={symbol} benchmark={relativeBenchmark} onBenchmarkChange={setRelativeBenchmark} />
        </div>
      )}

      <RiskMatrix matrix={matrix.data} loading={matrix.isLoading} error={matrix.error} />
    </section>
  )
}
