import { Link } from 'react-router-dom'
import type { IndexRelativeAnalysis } from '@/lib/pbcioTypes'
import { ComparisonChart, Notice, inputClass } from '../ui'
import { MonthlyExcessAnalysis } from './MonthlyExcessAnalysis'
import { RollingLinkageChart } from './RollingLinkageChart'

export const RELATIVE_BENCHMARKS = [
  ['000300.SH', '沪深300'],
  ['000905.SH', '中证500'],
  ['HSI.HK', '恒生指数'],
  ['SPX.US', '标普500'],
  ['NDX.US', '纳斯达克100'],
] as const

function fmt(value: number | null | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function signed(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}`
}

function Metric({ label, value, hint, tone }: { label: string; value: string; hint: string; tone?: string }) {
  return <div className="rounded-md border border-border bg-base/30 p-2">
    <div className="text-[10px] text-muted">{label}</div>
    <div className={`mt-1 font-mono text-sm font-semibold ${tone || 'text-foreground'}`}>{value}</div>
    <div className="mt-0.5 text-[9px] text-muted">{hint}</div>
  </div>
}

export function RelativeStrengthCard({
  data, loading, error, symbol, benchmark, onBenchmarkChange,
}: {
  data?: IndexRelativeAnalysis
  loading: boolean
  error: unknown
  symbol: string
  benchmark: string
  onBenchmarkChange: (value: string) => void
}) {
  const sourceLink = '/settings?' + new URLSearchParams({
    tab: 'data-sources', source_view: 'routing', dataset: 'daily', symbol,
  })
  return (
    <section className="rounded-lg border border-border p-3" aria-label="指数相对强弱">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-xs font-medium text-foreground">相对强弱</h3>
          <p className="mt-1 text-[10px] leading-4 text-secondary">与基准只在双方共同已发布交易日比较；回撤、Beta、相关系数和跟踪误差均按该共同区间计算。</p>
        </div>
        <label className="text-[10px] text-secondary">比较基准
          <select aria-label="相对强弱基准" className={inputClass} value={benchmark} onChange={event => onBenchmarkChange(event.target.value)}>
            {RELATIVE_BENCHMARKS.map(([value, label]) => <option key={value} value={value}>{label} · {value}</option>)}
          </select>
        </label>
      </div>
      <Notice error={error} loading={loading} />
      {data?.available ? (
        <div className="mt-3 space-y-3">
          <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
            <Metric label="当前指数收益" value={`${signed(data.asset_return_pct)}%`} hint={data.common_start && data.common_end ? `${data.common_start} 至 ${data.common_end}` : '共同区间'} tone={(data.asset_return_pct ?? 0) >= 0 ? 'text-bull' : 'text-bear'} />
            <Metric label="基准收益" value={`${signed(data.benchmark_return_pct)}%`} hint={benchmark} />
            <Metric label="超额收益" value={`${signed(data.excess_return_pct)}%`} hint="当前指数 − 基准" tone={(data.excess_return_pct ?? 0) >= 0 ? 'text-bull' : 'text-bear'} />
            <Metric label="Beta" value={fmt(data.beta)} hint="对基准日收益敏感度" />
            <Metric label="相关系数" value={fmt(data.correlation)} hint="共同日收益相关性" />
            <Metric label="跟踪误差" value={`${fmt(data.tracking_error_pct)}%`} hint="年化共同日收益差" />
          </div>
          <div className="grid grid-cols-2 gap-2 text-[10px] text-secondary md:grid-cols-4">
            <span>指数波动 <b className="font-mono text-foreground">{fmt(data.asset_volatility_20d)}%</b></span>
            <span>基准波动 <b className="font-mono text-foreground">{fmt(data.benchmark_volatility_20d)}%</b></span>
            <span>相对波动 <b className="font-mono text-foreground">{fmt(data.relative_volatility)}×</b></span>
            <span>共同观察 <b className="font-mono text-foreground">{data.observations ?? '—'} 日</b></span>
          </div>
          {data.series && data.series.length >= 2 && <ComparisonChart series={data.series} scope={`relative-${symbol}-${benchmark}`} />}
          <RollingLinkageChart data={data.rolling_linkage} />
          <MonthlyExcessAnalysis data={data.monthly_relative} symbol={symbol} benchmark={benchmark} />
          <p className="text-[10px] leading-4 text-muted">{data.note}</p>
          {data.warnings?.map(warning => <p key={warning} className="text-[10px] text-warning">{warning}</p>)}
        </div>
      ) : <div className="space-y-2">
        <Notice empty={data?.reason || (loading ? undefined : '相对强弱数据不足')} />
        <Link to={sourceLink} className="inline-flex text-xs text-accent underline">查看当前指数来源与更新 ↗</Link>
      </div>}
    </section>
  )
}
