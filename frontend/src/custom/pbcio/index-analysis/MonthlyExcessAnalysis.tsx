import type { IndexRelativeAnalysis } from '@/lib/pbcioTypes'
import { Notice } from '../ui'

type MonthlyRow = NonNullable<NonNullable<IndexRelativeAnalysis['monthly_relative']>['rows']>[number]

function signed(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}%`
}

function monthPoint(point?: { year: number; month: number; excess_return_pct: number }): string {
  return point ? `${point.year}年${point.month}月 · ${signed(point.excess_return_pct)}` : '—'
}

function CompactMetric({ label, value, hint, tone }: { label: string; value: string; hint: string; tone?: string }) {
  return <div className="rounded-md border border-border bg-base/30 p-2">
    <div className="text-[10px] text-muted">{label}</div>
    <div className={`mt-1 font-mono text-sm font-semibold ${tone || 'text-foreground'}`}>{value}</div>
    <div className="mt-0.5 text-[9px] text-muted">{hint}</div>
  </div>
}

function ExcessChart({ rows, symbol, benchmark }: { rows: MonthlyRow[]; symbol: string; benchmark: string }) {
  const width = 720
  const top = 30
  const groupHeight = 108
  const excessTop = 180
  const excessHeight = 52
  const left = 34
  const right = 14
  const bottom = 34
  const height = excessTop + excessHeight + bottom
  const plotWidth = width - left - right
  const slot = plotWidth / Math.max(1, rows.length)
  const returnValues = rows.flatMap(row => [row.asset_return_pct, row.benchmark_return_pct])
  const excessValues = rows.map(row => row.excess_return_pct)
  const returnMagnitude = Math.max(1, ...returnValues.map(value => Math.abs(value)))
  const excessMagnitude = Math.max(1, ...excessValues.map(value => Math.abs(value)))
  const topZero = top + groupHeight / 2
  const topY = (value: number) => topZero - value / returnMagnitude * groupHeight / 2
  const excessZero = excessTop + excessHeight / 2
  const excessY = (value: number) => excessZero - value / excessMagnitude * excessHeight / 2
  return (
    <div className="rounded-lg border border-border bg-base/20 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-foreground">月度收益与超额分解</h4>
        <div className="flex flex-wrap gap-3 text-[9px] text-muted">
          <span className="inline-flex items-center gap-1"><span className="h-2 w-3 rounded-sm bg-[#2563eb]" />当前指数</span>
          <span className="inline-flex items-center gap-1"><span className="h-2 w-3 rounded-sm bg-[#f59e0b]" />基准</span>
          <span className="inline-flex items-center gap-1"><span className="h-2 w-3 rounded-sm bg-bull/70" />正超额</span>
          <span className="inline-flex items-center gap-1"><span className="h-2 w-3 rounded-sm bg-bear/70" />负超额</span>
        </div>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 w-full" role="img"
        aria-label="指数相对基准月度超额分解">
        {[-returnMagnitude, 0, returnMagnitude].map(value => (
          <g key={value}>
            <line x1={left} x2={width - right} y1={topY(value)} y2={topY(value)}
              className={value === 0 ? 'stroke-muted/70' : 'stroke-border'} strokeDasharray={value === 0 ? undefined : '3 5'} />
            <text x={left - 5} y={topY(value) + 3} textAnchor="end" className="fill-current text-[8px] text-muted">{value.toFixed(1)}%</text>
          </g>
        ))}
        <text x={left} y={13} className="fill-current text-[9px] text-muted">同月收益对比</text>
        {rows.map((row, index) => {
          const center = left + slot * (index + 0.5)
          const barWidth = Math.min(12, slot * 0.28)
          const assetY = topY(row.asset_return_pct)
          const benchmarkY = topY(row.benchmark_return_pct)
          const assetBarY = row.asset_return_pct >= 0 ? assetY : topZero
          const benchmarkBarY = row.benchmark_return_pct >= 0 ? benchmarkY : topZero
          const excessBarY = row.excess_return_pct >= 0 ? excessY(row.excess_return_pct) : excessZero
          const label = `${String(row.year).slice(-2)}-${String(row.month).padStart(2, '0')}`
          return <g key={label}>
            <rect x={center - barWidth - 2} y={assetBarY} width={barWidth}
              height={Math.max(2, Math.abs(topZero - assetY))} rx={2} fill="#2563eb" opacity="0.82" />
            <rect x={center + 2} y={benchmarkBarY} width={barWidth}
              height={Math.max(2, Math.abs(topZero - benchmarkY))} rx={2} fill="#f59e0b" opacity="0.78" />
            <rect x={center - barWidth / 2} y={excessBarY} width={barWidth}
              height={Math.max(2, Math.abs(excessZero - excessY(row.excess_return_pct)))} rx={2}
              fill={row.excess_return_pct >= 0 ? '#16a34a' : '#dc2626'} opacity="0.78" />
            <text x={center} y={height - 18} textAnchor="middle" className="fill-current text-[8px] text-secondary">{label}</text>
            <text x={center} y={height - 6} textAnchor="middle"
              className={`fill-current text-[8px] ${row.excess_return_pct >= 0 ? 'text-bull' : 'text-bear'}`}>
              {signed(row.excess_return_pct, 1)}
            </text>
            <title>{label} · {symbol} {signed(row.asset_return_pct)} · {benchmark} {signed(row.benchmark_return_pct)} · 超额 {signed(row.excess_return_pct)}</title>
          </g>
        })}
        <text x={left} y={excessTop - 12} className="fill-current text-[9px] text-muted">月度超额（当前指数 − 基准）</text>
        <line x1={left} x2={width - right} y1={excessZero} y2={excessZero} className="stroke-muted/70" />
      </svg>
    </div>
  )
}

export function MonthlyExcessAnalysis({ data, symbol, benchmark }: {
  data?: IndexRelativeAnalysis['monthly_relative']
  symbol: string
  benchmark: string
}) {
  if (!data) return null
  if (!data.available) {
    return <section className="rounded-lg border border-border p-3" aria-label="月度超额分解">
      <h4 className="text-xs font-medium text-foreground">月度超额分解</h4>
      <Notice empty={data.reason || '共同完整月份不足，暂不能分解月度超额'} />
    </section>
  }
  const rows = (data.rows ?? []).slice(-12)
  if (!rows.length) return null
  return (
    <section className="space-y-2 rounded-lg border border-border p-3" aria-label="月度超额分解">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="text-xs font-medium text-foreground">月度超额分解</h4>
          <p className="mt-1 text-[10px] leading-4 text-secondary">逐月比较当前指数与基准的共同完整月份，用月收益差观察超额来自哪些月份；只显示最近 {rows.length} 个月。</p>
        </div>
        <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">{data.samples ?? rows.length} 个完整月份</span>
      </div>
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <CompactMetric label="月度胜率" value={`${data.positive_month_pct?.toFixed(1) ?? '—'}%`} hint="超额为正的月份占比" />
        <CompactMetric label="月均超额" value={signed(data.mean_excess_pct)} hint="月度超额算术平均"
          tone={(data.mean_excess_pct ?? 0) >= 0 ? 'text-bull' : 'text-bear'} />
        <CompactMetric label="最好超额" value={signed(data.best_month?.excess_return_pct)} hint={monthPoint(data.best_month)} tone="text-bull" />
        <CompactMetric label="最差超额" value={signed(data.worst_month?.excess_return_pct)} hint={monthPoint(data.worst_month)} tone="text-bear" />
      </div>
      <ExcessChart rows={rows} symbol={symbol} benchmark={benchmark} />
      {data.note && <p className="text-[10px] leading-4 text-muted">{data.note}</p>}
    </section>
  )
}
