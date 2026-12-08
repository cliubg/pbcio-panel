import { Link } from 'react-router-dom'
import type { IndexCoverage, ResearchSource } from '@/lib/pbcioTypes'
import { Metrics, Notice } from '../ui'
import { coverageFreshness, coverageFreshnessTone } from './coverageFreshness'
import { collectIndexSourceHealth, datasetLabel, healthLabel, type IndexSourceHealthEntry } from './sourceHealth'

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

function valuationSourceLink(
  source: NonNullable<IndexCoverage['cells'][number]['valuation_sources']>[number],
  market: string,
  category: string,
): string {
  return '/settings?' + new URLSearchParams({
    tab: 'data-sources',
    source_view: 'routing',
    dataset: 'index_valuation',
    source: source.name,
    market,
    category,
  })
}

function sourceHealthLink(entry: IndexSourceHealthEntry): string {
  return '/settings?' + new URLSearchParams({
    tab: 'data-sources',
    source_view: entry.source.name === 'tsp' ? 'market' : 'routing',
    dataset: entry.dataset,
    ...(entry.source.name ? { source: entry.source.name } : {}),
  })
}

function SourceHealthSummary({ sources, loading, error }: {
  sources?: ResearchSource[]
  loading: boolean
  error: unknown
}) {
  const entries = collectIndexSourceHealth(sources)
  const healthy = entries.filter(entry => entry.status === 'succeeded').length
  const issues = entries.filter(entry => ['failed', 'partial'].includes(entry.status))
  const pending = entries.filter(entry => ['running', 'queued'].includes(entry.status)).length
  const latestCheck = entries
    .map(entry => String(entry.health.checked_at || ''))
    .filter(Boolean)
    .sort()
    .at(-1)

  return (
    <section className="rounded-md border border-border bg-surface/60 p-2.5" aria-label="指数来源健康摘要">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="text-[11px] font-medium text-foreground">指数来源健康</h4>
          <p className="mt-0.5 text-[9px] leading-4 text-secondary">来源健康回执描述最近一次同步，不等于目录覆盖或完整历史。</p>
        </div>
        {latestCheck && <span className="text-[9px] text-muted">最近检查 {latestCheck.slice(0, 16).replace('T', ' ')}</span>}
      </div>
      {error ? <Notice error={error} /> : loading ? (
        <p className="mt-1 text-[10px] text-secondary">正在读取来源健康回执…</p>
      ) : entries.length ? (
        <>
          <div className="mt-2 grid grid-cols-3 gap-1.5 text-[10px]">
            <div className="rounded border border-success/20 bg-success/5 px-2 py-1.5">
              <div className="text-success">正常</div>
              <div className="mt-0.5 font-mono text-sm text-foreground">{healthy}</div>
            </div>
            <div className={`rounded border px-2 py-1.5 ${issues.length ? 'border-warning/30 bg-warning/5' : 'border-border bg-base/20'}`}>
              <div className={issues.length ? 'text-warning' : 'text-secondary'}>需处理</div>
              <div className="mt-0.5 font-mono text-sm text-foreground">{issues.length}</div>
            </div>
            <div className="rounded border border-border bg-base/20 px-2 py-1.5">
              <div className="text-secondary">进行中</div>
              <div className="mt-0.5 font-mono text-sm text-foreground">{pending}</div>
            </div>
          </div>
          {issues.length > 0 && (
            <div className="mt-2 divide-y divide-border/60 rounded border border-warning/20 bg-warning/5">
              {issues.slice(0, 4).map(entry => (
                <div key={entry.source.name + ':' + entry.dataset} className="px-2 py-1.5 text-[9px] leading-4">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="font-medium text-foreground">{entry.source.display_name || entry.source.name}</span>
                    <span className="text-secondary">{datasetLabel(entry.dataset)}</span>
                    <span className="text-warning">{healthLabel(entry.status)}</span>
                    {typeof entry.health.job_id === 'string' && entry.health.job_id && (
                      <Link className="text-accent underline" to={'/research/tasks?job=' + encodeURIComponent(entry.health.job_id)}>查看任务 ↗</Link>
                    )}
                    <Link className="text-accent underline" to={sourceHealthLink(entry)}>打开来源卡片 ↗</Link>
                  </div>
                  {typeof entry.health.error === 'string' && entry.health.error && (
                    <div className="truncate text-secondary" title={entry.health.error}>{entry.health.error}</div>
                  )}
                </div>
              ))}
              {issues.length > 4 && <div className="px-2 py-1 text-[9px] text-muted">另有 {issues.length - 4} 条需处理回执，请在数据源管理中查看。</div>}
            </div>
          )}
        </>
      ) : (
        <p className="mt-1 text-[10px] leading-4 text-muted">尚无来源健康回执；覆盖数字仍来自已发布仓库，不代表最近一次同步状态。</p>
      )}
    </section>
  )
}

export function IndexCoverageMatrix({
  coverage, loading, error, sources, sourcesLoading = false, sourcesError, market, category, onSelect,
}: {
  coverage?: IndexCoverage
  loading: boolean
  error: unknown
  sources?: ResearchSource[]
  sourcesLoading?: boolean
  sourcesError?: unknown
  market: string
  category: string
  onSelect: (market: string, category: string) => void
}) {
  const freshness = (coverage?.cells ?? [])
    .filter(cell => cell.total_count > 0)
    .map(cell => ({ cell, state: coverageFreshness(coverage?.as_of, cell.latest_date) }))
  const currentCells = freshness.filter(item => item.state.status === 'current').length
  const laggingCells = freshness.filter(item => item.state.status === 'lagging').length
  const staleCells = freshness.filter(item => item.state.status === 'stale').length
  const unknownCells = freshness.filter(item => item.state.status === 'unknown').length
  return (
    <section className="rounded-lg border border-border bg-base/20 p-3" aria-label="指数覆盖矩阵">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-xs font-medium text-foreground">指数覆盖地图</h3>
          <p className="mt-1 text-[10px] leading-4 text-secondary">先看市场与类别的目录覆盖，再进入对应横截面；行情覆盖只表示已有日线，估值缺口可从格子进入原数据源卡片。</p>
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
            { label: '估值缺口', value: String(coverage.totals.valuation_missing_count ?? 0), note: '仅对有估值来源的市场提供入口' },
            {
              label: '发布新鲜度',
              value: `${currentCells}/${freshness.length}`,
              note: staleCells || laggingCells || unknownCells
                ? `滞后 ${laggingCells} · 陈旧 ${staleCells} · 待确认 ${unknownCells}`
                : `相对 ${coverage.as_of || '基准日'} 最新`,
            },
          ]} />
          <SourceHealthSummary sources={sources} loading={sourcesLoading} error={sourcesError} />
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
                  const valuationSources = cell.valuation_sources ?? []
                  const fresh = coverageFreshness(coverage.as_of, cell.latest_date)
                  return <div key={itemCategory}
                    className={`min-h-16 rounded-md border transition ${cellTone(cell)} ${selected ? 'ring-1 ring-accent/60' : ''}`}>
                    <button type="button"
                      aria-label={`${marketLabel}${itemCategory}覆盖 ${cell.available_count}/${cell.total_count}`}
                      aria-pressed={selected}
                      disabled={!cell.total_count}
                      onClick={() => onSelect(marketId, itemCategory)}
                      className="w-full p-2 text-left transition hover:brightness-110 disabled:cursor-default">
                      <div className="flex items-center justify-between gap-1">
                        <span className="font-mono text-sm font-semibold text-foreground">{cell.total_count ? `${cell.available_count}/${cell.total_count}` : '无目录'}</span>
                        <span className="text-[9px] text-secondary">{cell.total_count ? fmtPct(cell.coverage_pct) : ''}</span>
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-1 text-[9px] text-muted">
                        <span>{cell.missing_count ? `行情缺 ${cell.missing_count}` : '行情完整'}</span>
                        <span className="inline-flex items-center gap-1">
                          <span>{cell.latest_date || '—'}</span>
                          {cell.total_count > 0 && (
                            <span
                              aria-label={`${marketLabel}${itemCategory}发布日期新鲜度`}
                              title={`相对覆盖基准 ${coverage.as_of || '未确认'} 的日历日差`}
                              className={`rounded-full px-1 py-0.5 text-[8px] ${coverageFreshnessTone(fresh.status)}`}
                            >
                              {fresh.label}
                            </span>
                          )}
                        </span>
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-1 border-t border-border/60 pt-1 text-[9px] text-muted">
                        <span>估值 {cell.valuation_available_count ?? 0}/{cell.total_count}</span>
                        <span>{cell.valuation_latest_date || '—'}</span>
                      </div>
                    </button>
                    {!!cell.total_count && (cell.valuation_missing_count ?? 0) > 0 && (
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-border/60 px-2 pb-2 pt-1 text-[9px]">
                        <span className="text-muted">缺 {cell.valuation_missing_count}</span>
                        {valuationSources.length ? valuationSources.map(source => (
                          <Link key={source.name} to={valuationSourceLink(source, marketId, itemCategory)}
                            aria-label={`${marketLabel}${itemCategory}估值：打开${source.display_name}`}
                            title={source.enabled ? `打开 ${source.display_name} 补齐估值` : `${source.display_name} 尚未启用`}
                            className="text-accent underline decoration-accent/40 underline-offset-2 hover:decoration-accent">
                            {source.enabled ? '补齐估值' : '配置并启用'} · {source.display_name} ↗
                          </Link>
                        )) : <span className="text-warning">暂无已注册估值源</span>}
                      </div>
                    )}
                  </div>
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
