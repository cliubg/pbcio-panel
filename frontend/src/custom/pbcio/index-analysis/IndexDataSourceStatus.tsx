import { Link } from 'react-router-dom'
import type { IndexAnalysis, IndexInputStatus, ResearchSource } from '@/lib/pbcioTypes'

type DatasetKey = 'daily' | 'valuation' | 'bond'

const ITEMS: {
  key: DatasetKey
  dataset: IndexInputStatus['dataset']
  label: string
  fallbackDate?: (data: IndexAnalysis) => string | undefined
}[] = [
  { key: 'daily', dataset: 'daily', label: '指数日线', fallbackDate: data => data.metrics?.as_of },
  { key: 'valuation', dataset: 'index_valuation', label: '指数估值', fallbackDate: data => data.valuation_history?.latest_date },
  { key: 'bond', dataset: 'yield_curve', label: '国债曲线', fallbackDate: data => data.erp?.available ? data.erp.latest_date : undefined },
]

function sourceNames(input: IndexInputStatus | undefined, legacy: string[]): string[] {
  return [...new Set([
    input?.source || '',
    ...(input?.sources ?? []),
    ...(input?.available_sources ?? []),
    ...legacy,
  ].filter(Boolean))]
}

function rowCountLabel(value: number | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${value.toLocaleString('zh-CN')} 行` : ''
}

function healthLabel(status: unknown): string {
  return ({ succeeded: '同步正常', partial: '同步部分完成', failed: '最近同步失败', running: '同步进行中', queued: '等待同步' } as Record<string, string>)[String(status || '')] || String(status || '')
}

function inputHealth(sources: ResearchSource[] | undefined, source: string, dataset: string) {
  return sources?.find(item => item.name === source)?.health?.[dataset]
}

export function IndexDataSourceStatus({ data, symbol, sources: availableSources }: {
  data: IndexAnalysis
  symbol: string
  sources?: ResearchSource[]
}) {
  return (
    <section className="space-y-2 rounded-lg border border-border p-3" aria-label="指数分析来源状态">
      <div>
        <h3 className="text-xs font-medium text-foreground">数据来源与截止日</h3>
        <p className="mt-1 text-[10px] text-secondary">三类输入分别保留来源、实际读取行数和最近日期；缺口直接进入原数据源配置与同步入口。</p>
      </div>
      <div className="grid gap-2 md:grid-cols-3">
        {ITEMS.map(item => {
          const input = data.inputs?.[item.key]
          const legacy = data.sources[item.key] ?? []
          const sources = sourceNames(input, legacy)
          const available = input?.available ?? legacy.length > 0
          const registered = input?.source_registered ?? legacy.length > 0
          const date = input?.latest_date ?? item.fallbackDate?.(data)
          const count = rowCountLabel(input?.row_count)
          const nativeRepository = sources.includes('tsp')
          const source = nativeRepository ? '' : input?.source || sources[0] || ''
          const health = inputHealth(availableSources, source, item.dataset)
          const healthStatus = String(health?.status || '')
          const status = available ? '已发布' : registered ? '来源已登记' : '缺口'
          const statusClass = available
            ? 'bg-success/10 text-success'
            : registered
              ? 'bg-warning/10 text-warning'
              : 'bg-danger/10 text-danger'
          const link = '/settings?' + new URLSearchParams({
            tab: 'data-sources',
            source_view: nativeRepository ? 'market' : 'routing',
            dataset: item.dataset,
            symbol,
            return_to: 'index-analysis',
            ...(source ? { source } : {}),
          })
          return (
            <div key={item.dataset} className="rounded-md border border-border bg-base/30 p-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-foreground">{item.label}</span>
                <span className={`rounded-full px-1.5 py-0.5 text-[9px] ${statusClass}`}>{status}</span>
              </div>
              <div className="mt-1 text-[10px] text-secondary">
                {sources.length ? sources.join('、') : '未同步来源'}
              </div>
              <div className="mt-1 text-[10px] text-muted">
                {available
                  ? [count, date ? `截至 ${date}` : '日期未确认'].filter(Boolean).join(' · ')
                  : registered
                    ? '尚无已发布记录'
                    : '日期未确认'}
              </div>
              {available && input?.first_date && date && input.first_date !== date && (
                <div className="mt-0.5 text-[9px] text-muted">读取区间 {input.first_date} → {date}</div>
              )}
              {!available && input?.reason && (
                <div className="mt-0.5 text-[9px] leading-4 text-muted">{input.reason}</div>
              )}
              {health && (
                <div className={`mt-1 border-t border-border/60 pt-1 text-[9px] leading-4 ${['failed', 'partial'].includes(healthStatus) ? 'text-warning' : 'text-muted'}`}>
                  <span>{healthLabel(healthStatus)}</span>
                  {typeof health.checked_at === 'string' && <span className="ml-1">· {health.checked_at.slice(0, 16).replace('T', ' ')}</span>}
                  {typeof health.job_id === 'string' && health.job_id && <Link to={'/research/tasks?job=' + encodeURIComponent(health.job_id)} className="ml-1 text-accent underline">查看任务 ↗</Link>}
                  {typeof health.error === 'string' && health.error && <span className="block truncate" title={health.error}>{health.error}</span>}
                </div>
              )}
              <Link to={link} className="mt-1 inline-flex text-[10px] text-accent underline">
                {nativeRepository ? '查看行情来源与同步 ↗' : '打开来源卡片 ↗'}
              </Link>
            </div>
          )
        })}
      </div>
    </section>
  )
}
