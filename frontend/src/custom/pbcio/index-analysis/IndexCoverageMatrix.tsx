import type { IndexCoverage } from '@/lib/pbcioTypes'
import { Metrics, Notice } from '../ui'

const MARKETS = [['CN', 'A股'], ['HK', '港股'], ['US', '美股']] as const
const CATEGORIES = ['宽基', '行业', '主题'] as const

function fmtPct(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(1)}%` : '—'
}

function cellTone(cell: IndexCoverage['cells'][number]): string {
  if (!cell.total_count) return 'border-border bg-base/20 text-muted'
  const pct = cell.coverage_pct ?? 0
  if (pct >= 80) return 'border-success/30 bg-success/5'
  if (pct >= 50) return 'border-warning/30 bg-warning/5'
  return 'border-danger/30 bg-danger/5'
}

export function IndexCoverageMatrix({
  coverage, loading, error, market, category, onSelect,
}: {
  coverage?: IndexCoverage
  loading: boolean
  error: unknown
  market: string
  category: string
  onSelect: (market: string, category: string) => void
}) {
  return (
    <section className="rounded-lg border border-border bg-base/20 p-3" aria-label="指数覆盖矩阵">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-xs font-medium text-foreground">指数覆盖地图</h3>
          <p className="mt-1 text-[10px] leading-4 text-secondary">先看市场与类别的目录覆盖，再进入对应横截面；覆盖只表示已有日线，不表示每个区间都具备完整历史。</p>
        </div>
        {coverage?.as_of && <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">最新发布 {coverage.as_of}</span>}
      </div>
      <Notice error={error} loading={loading} />
      {coverage && (
        <div className="mt-3 space-y-3">
          <Metrics items={[
            { label: '目录标的', value: String(coverage.totals.total_count), note: '宽基 / 行业 / 主题' },
            { label: '行情覆盖', value: fmtPct(coverage.totals.coverage_pct), note: `${coverage.totals.available_count} 个已有日线` },
            { label: '估值覆盖', value: fmtPct(coverage.totals.valuation_coverage_pct), note: `${coverage.totals.valuation_available_count ?? 0} 个可用于 ERP` },
            { label: '行情缺口', value: String(coverage.totals.missing_count), note: '逐项保留同步入口' },
          ]} />
          <div className="overflow-x-auto">
            <div className="grid min-w-[540px] grid-cols-[5rem_repeat(3,minmax(8rem,1fr))] gap-1.5">
              <div />
              {CATEGORIES.map(item => <div key={item} className="px-2 pb-1 text-center text-[10px] text-muted">{item}</div>)}
              {MARKETS.map(([marketId, marketLabel]) => <div key={marketId} className="contents">
                <div className="flex items-center px-2 text-[10px] text-secondary">{marketLabel}</div>
                {CATEGORIES.map(itemCategory => {
                  const cell = coverage.cells.find(row => row.market === marketId && row.category === itemCategory)
                  if (!cell) return <div key={itemCategory} className="rounded-md border border-border bg-base/20 p-2 text-[10px] text-muted">—</div>
                  const selected = market === marketId && category === itemCategory
                  return <button key={itemCategory} type="button"
                    aria-label={`${marketLabel}${itemCategory}覆盖 ${cell.available_count}/${cell.total_count}`}
                    aria-pressed={selected}
                    disabled={!cell.total_count}
                    onClick={() => onSelect(marketId, itemCategory)}
                    className={`min-h-16 rounded-md border p-2 text-left transition hover:border-accent/60 disabled:cursor-default ${cellTone(cell)} ${selected ? 'ring-1 ring-accent/60' : ''}`}>
                    <div className="flex items-center justify-between gap-1">
                      <span className="font-mono text-sm font-semibold text-foreground">{cell.total_count ? `${cell.available_count}/${cell.total_count}` : '无目录'}</span>
                      <span className="text-[9px] text-secondary">{cell.total_count ? fmtPct(cell.coverage_pct) : ''}</span>
                    </div>
                    <div className="mt-1 flex items-center justify-between gap-1 text-[9px] text-muted">
                      <span>{cell.missing_count ? `行情缺 ${cell.missing_count}` : '行情完整'}</span>
                      <span>{cell.latest_date || '—'}</span>
                    </div>
                    <div className="mt-1 flex items-center justify-between gap-1 border-t border-border/60 pt-1 text-[9px] text-muted">
                      <span>估值 {cell.valuation_available_count ?? 0}/{cell.total_count}</span>
                      <span>{cell.valuation_latest_date || '—'}</span>
                    </div>
                  </button>
                })}
              </div>)}
            </div>
          </div>
          <p className="text-[10px] leading-4 text-muted">{coverage.note}</p>
        </div>
      )}
    </section>
  )
}
