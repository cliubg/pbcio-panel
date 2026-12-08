import { Link } from 'react-router-dom'
import type { ErpMatrixCell, IndexRiskMatrix } from '@/lib/pbcioTypes'
import { Notice } from '../ui'

const BOND_LABELS = { CN: '中债 10Y', US: '美债 10Y' } as const

function fmt(value: number | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function signed(value: number | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}σ`
}

function Cell({ cell, label }: { cell: ErpMatrixCell; label: string }) {
  if (!cell.available) {
    return (
      <div className="rounded-md border border-border bg-base/40 p-3">
        <div className="text-[10px] text-muted">{label}</div>
        <div className="mt-2 text-sm text-secondary">暂不可算</div>
        <p className="mt-1 text-[10px] leading-4 text-muted">{cell.reason}</p>
      </div>
    )
  }
  const warm = (cell.percentile ?? 50) >= 66
  return (
    <div className={`rounded-md border p-3 ${warm ? 'border-accent/30 bg-accent/5' : 'border-border bg-base/40'}`}>
      <div className="text-[10px] text-muted">{label}</div>
      <div className="mt-1 flex items-end justify-between gap-2">
        <span className="font-mono text-2xl font-semibold text-foreground">{fmt(cell.latest)}%</span>
        <span className="text-[10px] text-secondary">{cell.latest_date || '—'}</span>
      </div>
      <div className="mt-2 grid grid-cols-2 gap-1 text-[10px] text-muted">
        <span>历史分位 {fmt(cell.percentile, 1)}%</span>
        <span className="text-right">Z {signed(cell.zscore)}</span>
        <span>PE {fmt(cell.latest_pe)}</span>
        <span className="text-right">债券 {fmt(cell.latest_bond_yield)}%</span>
      </div>
    </div>
  )
}

export function RiskMatrix({ matrix, loading, error }: {
  matrix?: IndexRiskMatrix; loading: boolean; error: unknown
}) {
  return (
    <section className="rounded-lg border border-border p-3" aria-label="宽基股债收益差四组合">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-xs font-medium text-foreground">宽基基准四组合</h3>
          <p className="mt-1 text-[10px] leading-4 text-secondary">沪深300与标普500分别对照中债、美债10年期收益率；各格保留自己的最新估值日。</p>
        </div>
        {matrix && <span className="text-[10px] text-muted">代际 {matrix.generation}</span>}
      </div>
      <Notice error={error} loading={loading} />
      {matrix && (
        <div className="mt-3 space-y-3">
          {matrix.benchmarks.map(benchmark => (
            <div key={benchmark.symbol} className="grid gap-2 md:grid-cols-[8.5rem_minmax(0,1fr)]">
              <div className="flex items-center md:block">
                <Link to={`/research/indices?market=${benchmark.market}&symbol=${encodeURIComponent(benchmark.symbol)}`}
                  className="text-sm font-medium text-accent hover:underline">{benchmark.name}</Link>
                <div className="ml-2 font-mono text-[10px] text-muted md:ml-0 md:mt-1">{benchmark.symbol}</div>
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                <Cell cell={benchmark.combinations.CN} label={BOND_LABELS.CN} />
                <Cell cell={benchmark.combinations.US} label={BOND_LABELS.US} />
              </div>
            </div>
          ))}
          <p className="text-[10px] leading-4 text-muted">{matrix.note}</p>
        </div>
      )}
    </section>
  )
}
