import type { ResearchRow } from '@/lib/pbcioTypes'

type CoverageState = 'available' | 'before_coverage' | 'after_coverage' | 'latest_in_range_but_empty' | 'unknown'

function validDate(value: unknown): value is string {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value + 'T00:00:00Z'))
}

function statusCopy(state: CoverageState): { label: string; detail: string; tone: string } {
  if (state === 'available') {
    return {
      label: '区间有已发布数据',
      detail: '蓝色覆盖条来自所选区间实际返回的已发布观察日；灰色查询窗口不需要重复同步。',
      tone: 'border-accent/25 bg-accent/5 text-accent',
    }
  }
  if (state === 'before_coverage') {
    return {
      label: '所选区间早于最新覆盖',
      detail: '所选区间没有返回已发布日线，但目录或最新行情已经给出更晚的最新发布日期；不需要为最新数据重复同步。',
      tone: 'border-warning/30 bg-warning/5 text-warning',
    }
  }
  if (state === 'after_coverage') {
    return {
      label: '所选区间晚于最新覆盖',
      detail: '所选区间在当前最新发布日期之后；等待后续发布，不补造未来日期。',
      tone: 'border-warning/30 bg-warning/5 text-warning',
    }
  }
  if (state === 'latest_in_range_but_empty') {
    return {
      label: '覆盖日期在区间内但日线为空',
      detail: '目录记录的最新发布日期落在所选区间内，但区间日线没有返回；请核对来源卡片、读取路由和同步日志。',
      tone: 'border-danger/30 bg-danger/5 text-danger',
    }
  }
  return {
    label: '覆盖日期未确认',
    detail: '目录和最新行情都还没有返回可用发布日期；请展开来源与更新核对来源卡片和同步任务。',
    tone: 'border-border text-secondary',
  }
}

function position(day: string, minimum: string, maximum: string): number {
  const start = Date.parse(minimum + 'T00:00:00Z')
  const end = Date.parse(maximum + 'T00:00:00Z')
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return 50
  return Math.max(0, Math.min(100, (Date.parse(day + 'T00:00:00Z') - start) / (end - start) * 100))
}

export function InstrumentCoverageTimeline({ start, end, rows, summary, latestDate, source }: {
  start: string
  end: string
  rows: ResearchRow[]
  summary?: ResearchRow
  latestDate?: string
  source?: string
}) {
  const observedStart: string | undefined = validDate(summary?.start_date)
    ? String(summary.start_date)
    : validDate(rows[0]?.date) ? String(rows[0].date) : undefined
  const observedEnd: string | undefined = validDate(summary?.end_date)
    ? String(summary.end_date)
    : validDate(rows.at(-1)?.date) ? String(rows.at(-1)?.date) : undefined
  const state: CoverageState = rows.length
    ? 'available'
    : validDate(latestDate) && validDate(end) && latestDate > end
      ? 'before_coverage'
      : validDate(latestDate) && validDate(start) && latestDate < start
        ? 'after_coverage'
        : validDate(latestDate)
          ? 'latest_in_range_but_empty'
          : 'unknown'
  const copy = statusCopy(state)
  const dates: string[] = [start, end, observedStart, observedEnd, latestDate].filter(validDate)
  const minimum = dates.slice().sort()[0] || start
  const maximum = dates.slice().sort().at(-1) || end
  const queryStart = position(start, minimum, maximum)
  const queryEnd = position(end, minimum, maximum)
  const observedLeft = observedStart ? position(observedStart, minimum, maximum) : 0
  const observedRight = observedEnd ? position(observedEnd, minimum, maximum) : 0
  const latestPosition = latestDate ? position(latestDate, minimum, maximum) : undefined
  const queryWidth = Math.max(1, queryEnd - queryStart)
  const observedWidth = Math.max(observedStart ? 1 : 0, observedRight - observedLeft)

  return (
    <section className="space-y-3 rounded-lg border border-border bg-base/20 p-3" aria-label="指数区间覆盖诊断">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-xs font-medium text-foreground">指数区间覆盖诊断</h3>
          <p className="mt-1 text-[10px] leading-4 text-secondary">把查询窗口、实际返回的已发布日线和最新覆盖日期放在同一条时间线上，先判断是区间不匹配还是数据缺口。</p>
        </div>
        <span className={`rounded-full border px-2 py-1 text-[10px] ${copy.tone}`}>{copy.label}</span>
      </div>
      <dl className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <div className="rounded-md border border-border bg-surface p-2">
          <dt className="text-[10px] text-muted">查询窗口</dt>
          <dd className="mt-1 font-mono text-xs text-foreground">{start} → {end}</dd>
        </div>
        <div className="rounded-md border border-border bg-surface p-2">
          <dt className="text-[10px] text-muted">实际观察</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-foreground">{rows.length} 日</dd>
        </div>
        <div className="rounded-md border border-border bg-surface p-2">
          <dt className="text-[10px] text-muted">已发布区间</dt>
          <dd className="mt-1 font-mono text-xs text-foreground">{observedStart && observedEnd ? `${observedStart} → ${observedEnd}` : '未返回'}</dd>
        </div>
        <div className="rounded-md border border-border bg-surface p-2">
          <dt className="text-[10px] text-muted">最新发布</dt>
          <dd className="mt-1 font-mono text-xs text-foreground">{latestDate || '未确认'}{source ? ` · ${source}` : ''}</dd>
        </div>
      </dl>
      <div className="space-y-2" role="img" aria-label="指数查询窗口与实际发布覆盖时间线">
        <div className="relative h-8 rounded-md bg-elevated" title="查询窗口">
          <div className="absolute top-1/2 h-3 -translate-y-1/2 rounded-sm border border-secondary/40 bg-secondary/10" style={{ left: `${queryStart}%`, width: `${queryWidth}%` }} />
          <div className="absolute inset-y-0 left-0 flex items-center pl-2 text-[9px] text-muted">查询</div>
          <div className="absolute inset-y-0 right-0 flex items-center pr-2 text-[9px] text-muted">窗口</div>
        </div>
        <div className="relative h-8 rounded-md bg-elevated" title="实际已发布日线">
          {observedStart && observedEnd
            ? <div className="absolute top-1/2 h-3 -translate-y-1/2 rounded-sm bg-accent" style={{ left: `${observedLeft}%`, width: `${observedWidth}%` }} />
            : <div className="absolute inset-x-2 top-1/2 border-t border-dashed border-warning/60" />}
          <div className="absolute inset-y-0 left-0 flex items-center pl-2 text-[9px] text-muted">已发布</div>
          <div className="absolute inset-y-0 right-0 flex items-center pr-2 text-[9px] text-muted">{observedStart && observedEnd ? `${rows.length} 日` : '区间内为空'}</div>
        </div>
        {latestPosition !== undefined && <div className="relative h-5 text-[9px] text-muted"><span className="absolute top-0 -translate-x-1/2" style={{ left: `${latestPosition}%` }}><span className="mx-auto block size-2 rounded-full bg-warning" />最新</span></div>}
      </div>
      <p className={`rounded-md border px-2 py-1.5 text-[10px] leading-4 ${copy.tone}`}>{copy.detail}</p>
    </section>
  )
}
