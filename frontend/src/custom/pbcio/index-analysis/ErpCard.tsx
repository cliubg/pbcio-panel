import { Link } from 'react-router-dom'
import type { ErpResult, ErpSeriesPoint } from '@/lib/pbcioTypes'
import { Notice } from '../ui'

function fmt(value: number | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function signed(value: number | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}`
}

function metricBand(result: ErpResult) {
  const values = (result.series ?? []).map(point => point.erp)
  if (result.mean !== undefined) values.push(result.mean)
  if (result.band_low !== undefined) values.push(result.band_low)
  if (result.band_high !== undefined) values.push(result.band_high)
  values.push(0)
  const low = Math.min(...values)
  const high = Math.max(...values)
  const padding = Math.max(0.25, (high - low) * 0.12)
  return { low: low - padding, high: high + padding }
}

function ErpHistoryChart({ result, bondLabel }: { result: ErpResult; bondLabel: string }) {
  const points: ErpSeriesPoint[] = result.series ?? []
  if (points.length < 2) return null
  const width = 640
  const height = 190
  const left = 48
  const right = 18
  const top = 16
  const bottom = 30
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const domain = metricBand(result)
  const x = (index: number) => left + index / (points.length - 1) * plotWidth
  const y = (value: number) => top + (domain.high - value) / (domain.high - domain.low) * plotHeight
  const line = points.map((point, index) => `${x(index).toFixed(1)},${y(point.erp).toFixed(1)}`).join(' ')
  const zeroY = y(0)
  const bandTop = result.band_high === undefined ? null : y(result.band_high)
  const bandBottom = result.band_low === undefined ? null : y(result.band_low)
  const latest = points[points.length - 1]
  const first = points[0]
  const middle = points[Math.floor((points.length - 1) / 2)]
  return (
    <div className="space-y-1">
      <svg viewBox={`0 0 ${width} ${height}`} className="h-48 w-full" role="img"
        aria-label={`${bondLabel}股债收益差历史曲线，${first.date} 至 ${latest.date}`}>
        {bandTop !== null && bandBottom !== null && <rect x={left} y={bandTop} width={plotWidth} height={Math.max(1, bandBottom - bandTop)} className="fill-accent/10" />}
        {[domain.high, (domain.high + domain.low) / 2, domain.low].map((value, index) => (
          <g key={value}>
            <line x1={left} x2={width - right} y1={y(value)} y2={y(value)} className="stroke-border" strokeDasharray={index === 1 ? '4 5' : undefined} />
            <text x={left - 7} y={y(value) + 3} textAnchor="end" className="fill-current text-[10px] text-muted">{value.toFixed(1)}%</text>
          </g>
        ))}
        {bandTop !== null && bandBottom !== null && (
          <>
            <line x1={left} x2={width - right} y1={bandTop} y2={bandTop} className="stroke-accent/40" strokeDasharray="3 4" />
            <line x1={left} x2={width - right} y1={bandBottom} y2={bandBottom} className="stroke-accent/40" strokeDasharray="3 4" />
          </>
        )}
        {result.mean !== undefined && <line x1={left} x2={width - right} y1={y(result.mean)} y2={y(result.mean)} className="stroke-warning/70" strokeDasharray="6 4" />}
        <line x1={left} x2={width - right} y1={zeroY} y2={zeroY} className="stroke-muted/60" />
        <polyline points={line} fill="none" className="stroke-accent" strokeWidth={2.2} strokeLinejoin="round" strokeLinecap="round" />
        <circle cx={x(points.length - 1)} cy={y(latest.erp)} r={4.5} className="fill-accent stroke-surface" strokeWidth={2} />
        {[first, middle, latest].map((point, index) => (
          <text key={`${point.date}-${index}`} x={x(index === 0 ? 0 : index === 1 ? Math.floor((points.length - 1) / 2) : points.length - 1)}
            y={height - 8} textAnchor={index === 0 ? 'start' : index === 2 ? 'end' : 'middle'} className="fill-current text-[10px] text-muted">
            {point.date}
          </text>
        ))}
      </svg>
      <div className="flex flex-wrap gap-3 text-[10px] text-muted">
        <span className="inline-flex items-center gap-1"><span className="h-0.5 w-4 bg-accent" />股债收益差</span>
        <span className="inline-flex items-center gap-1"><span className="h-0.5 w-4 border-t border-dashed border-warning/70" />全样本均值</span>
        <span className="inline-flex items-center gap-1"><span className="h-2 w-4 bg-accent/10" />均值 ±1σ</span>
      </div>
    </div>
  )
}

function Decomposition({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <div className="rounded-md border border-border bg-base/40 p-2">
      <div className="text-[10px] text-muted">{label}</div>
      <div className="mt-1 font-mono text-sm font-semibold text-foreground">{value}</div>
      <div className="mt-0.5 text-[10px] text-muted">{hint}</div>
    </div>
  )
}

export function ErpCard({
  result, bondMarket, symbol, marketAsOf,
}: {
  result?: ErpResult; bondMarket: 'CN' | 'US'; symbol: string; marketAsOf?: string
}) {
  const bondLabel = bondMarket === 'CN' ? '中债 10Y' : '美债 10Y'
  const earningsYield = result?.latest_pe ? 100 / result.latest_pe : undefined
  const lagged = result?.available && result.latest_date && marketAsOf && result.latest_date !== marketAsOf
  const missingDataset = result?.reason?.includes('市盈率') ? 'index_valuation' : 'yield_curve'
  const sourceLink = '/settings?' + new URLSearchParams({
    tab: 'data-sources', source_view: 'routing', dataset: missingDataset, symbol,
  })
  return (
    <div className="rounded-lg border border-border p-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-xs font-medium text-foreground">股债收益差</h3>
        <span className="text-[10px] text-muted">{bondLabel}</span>
      </div>
      {result?.available ? (
        <div className="mt-2 space-y-3">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div>
              <span className="text-3xl font-semibold text-foreground">{fmt(result.latest)}<span className="text-sm">%</span></span>
              <span className="ml-2 text-xs text-secondary">历史分位 {fmt(result.percentile, 1)}% · Z {signed(result.zscore)}σ</span>
            </div>
            <span className="text-[10px] text-muted">ERP 截止 {result.latest_date || '—'}</span>
          </div>
          <div className="grid grid-cols-3 gap-2">
            <Decomposition label="盈利收益率" value={`${fmt(earningsYield)}%`} hint={`1 / PE ${fmt(result.latest_pe)}`} />
            <Decomposition label={`${bondLabel}收益率`} value={`${fmt(result.latest_bond_yield)}%`} hint={result.bond_source || '国债曲线'} />
            <Decomposition label="股债收益差" value={`${fmt(result.latest)}%`} hint="盈利收益率减债券收益率" />
          </div>
          {lagged && (
            <p className="rounded-md border border-warning/30 bg-warning/5 px-2 py-1.5 text-[10px] leading-4 text-warning">
              估值截止 {result.latest_date}，行情截止 {marketAsOf}；未把月末 PE 外推到最新行情日。
            </p>
          )}
          <ErpHistoryChart result={result} bondLabel={bondLabel} />
          <div className="grid grid-cols-2 gap-2 text-xs md:grid-cols-4">
            <div><div className="text-muted">均值</div><div className="font-mono">{fmt(result.mean)}%</div></div>
            <div><div className="text-muted">-1σ</div><div className="font-mono">{fmt(result.band_low)}%</div></div>
            <div><div className="text-muted">+1σ</div><div className="font-mono">{fmt(result.band_high)}%</div></div>
            <div><div className="text-muted">样本</div><div className="font-mono">{result.samples ?? '—'}</div></div>
          </div>
        </div>
      ) : (
        <div className="space-y-2">
          <Notice empty={result?.reason || '股债收益差数据不足'} />
          <Link to={sourceLink} className="inline-flex text-xs text-accent underline">补齐估值或债券数据 ↗</Link>
        </div>
      )}
    </div>
  )
}
