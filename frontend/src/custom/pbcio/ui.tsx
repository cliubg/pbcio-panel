import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Sparkles } from 'lucide-react'
import { FinancialPlot } from '@/components/charts/FinancialPlot'
import { PageHeader } from '@/components/PageHeader'
import { toast } from '@/components/Toast'
import { getResearchContext, setResearchContext, usePageContext, useResearchContext } from '@/lib/researchContext'
import type { AssistantContext } from '@/custom/assistant/client'
import { fetchAssistantStatus } from '@/custom/assistant/client'
import { openAssistant, sendMessage, setPageContext, useAssistantStore } from '@/custom/assistant/store'
import type { PlotSeries } from '@/lib/lightweight-model'
import type { ResearchRow } from '@/lib/pbcioTypes'
import { formatCurveTerm } from './curveChoices'
import './research.css'

export { usePageContext } from '@/lib/researchContext'

export const inputClass = 'min-h-9 rounded-md border border-border bg-surface px-3 py-1.5 text-sm text-foreground max-w-full'
export const buttonClass = 'pbcio-button min-h-9 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-overlay disabled:opacity-50'
export const basisLabel = (value: unknown) => ({ raw: '原始报价', split_adjusted: '拆股调整', split_dividend_adjusted: '拆股及分红调整', price_index: '价格指数', total_return_index: '全收益指数', qfq: '前复权', source_adjustment_basis_unverified: '源调整口径待核', index_return_basis_unverified: '指数收益版本待核' } as Record<string, string>)[String(value)] || String(value || '源未说明')

export function Button({ children, onClick, disabled, active, title, wrap = false, role, ariaSelected }: {
  children: ReactNode; onClick: () => void; disabled?: boolean; active?: boolean; title?: string; wrap?: boolean; role?: string; ariaSelected?: boolean
}) {
  return <button type="button" role={role} aria-selected={ariaSelected} onClick={onClick} disabled={disabled} aria-pressed={active} title={title}
    style={wrap ? { whiteSpace: 'normal', overflowWrap: 'anywhere' } : undefined}
    className={buttonClass + (active ? ' bg-accent/10 text-accent border-accent/30' : '') + (wrap ? ' min-w-0 w-full max-w-full justify-start text-left' : '')}>{children}</button>
}

export function Tabs({ value, choices, onChange }: {
  value: string; choices: readonly (readonly [string, string])[]; onChange: (value: string) => void
}) {
  return <div className="flex flex-wrap gap-2" role="tablist" aria-label="页面内容">
    {choices.map(([id, label]) => <Button key={id} active={value === id} role="tab" ariaSelected={value === id} onClick={() => onChange(id)}>{label}</Button>)}
  </div>
}

/** 截止日徽标（spec 4.4 三级制）：截至日期 + 新鲜度分级（最新 / 滞后 N 天 / 陈旧）。 */
export function AsOfBadge({ date, label = '截至', today }: { date?: string | null; label?: string; today?: string }) {
  if (!date) return null
  const reference = today || new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' })
  const days = Math.round((Date.parse(reference + 'T00:00:00Z') - Date.parse(date + 'T00:00:00Z')) / 86400000)
  const stale = !Number.isFinite(days)
  const grade = stale || days <= 1
    ? { text: '最新', cls: 'border-border bg-elevated text-secondary' }
    : days <= 5
      ? { text: `滞后 ${days} 天`, cls: 'border-warning/30 bg-warning/10 text-warning' }
      : { text: '陈旧', cls: 'border-danger/30 bg-danger/10 text-danger' }
  return <span className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] leading-4 ${grade.cls}`}>
    <time dateTime={date}>{label} {date}</time>
    <span aria-hidden="true">·</span>
    <span>{grade.text}</span>
  </span>
}

export function useSelection() {
  const [params, setParams] = useSearchParams()
  const update = (patch: Record<string, string>) => {
    setParams(previous => {
      const next = new URLSearchParams(previous)
      Object.entries(patch).forEach(([key, value]) => value ? next.set(key, value) : next.delete(key))
      return next
    })
  }
  return { params, update }
}

export function useAssistantAvailability() {
  return useQuery({
    queryKey: ['custom-assistant-status'],
    queryFn: fetchAssistantStatus,
    staleTime: 30_000,
    retry: false,
  })
}

export function openPageAssistant(prompt?: string) {
  const current = getResearchContext()
  if (!current) return
  setPageContext(current)
  setResearchContext(current)
  openAssistant()
  if (prompt) sendMessage(prompt)
}

export function ResearchHeader({ title, path, context }: {
  title: string; path: string; context: AssistantContext
}) {
  const location = useLocation()
  const { sending } = useAssistantStore()
  const assistant = useAssistantAvailability()
  const liveContext = useResearchContext()
  const selectedContext = liveContext?.route === location.pathname ? liveContext : context
  const assistantReady = assistant.data?.configured === true
  const nativeSource = selectedContext.filters?.source === 'tsp' || (selectedContext.market === 'CN' && selectedContext.asset_type === 'stock' && selectedContext.dataset === 'financials')
  const sourceLink = selectedContext.domain === '资产研究' && selectedContext.symbol ? '/settings?' + new URLSearchParams({ tab: 'data-sources', source_view: nativeSource ? 'market' : 'routing', dataset: selectedContext.dataset || 'daily', symbol: selectedContext.symbol, source: nativeSource ? '' : typeof selectedContext.filters?.source === 'string' ? selectedContext.filters.source : '' }) : ''
  usePageContext({ page: path, ...context }, true, 0)
  return <PageHeader title={title} subtitle={path} className="pl-14 md:pl-6" right={
    <div className="flex flex-wrap items-center gap-3">{sourceLink && <Link className="text-sm text-accent underline" to={sourceLink}>来源与更新 ↗</Link>}<Button disabled={sending || !assistantReady} title={assistantReady ? undefined : '配置模型后方可使用页面 AI'} onClick={() => {
      if (!assistantReady) return
      const current = getResearchContext()
      if (current?.route !== location.pathname) setResearchContext({ page: path, ...context, route: location.pathname })
      openPageAssistant('请基于当前页面选中的对象、期间、币种和已发布真实数据做研究分析，先给要点，再列关键依据、实际日期与来源，说明数据缺口。')
    }}><span className="inline-flex items-center gap-2"><Sparkles size={15} />{assistantReady ? 'AI 分析当前内容' : '配置模型后分析'}</span></Button></div>
  } />
}

export function AskAI({ label, prompt }: { label: string; prompt: string }) {
  const { sending } = useAssistantStore()
  const assistant = useAssistantAvailability()
  const assistantReady = assistant.data?.configured === true
  return <Button disabled={sending || !assistantReady} title={assistantReady ? undefined : '配置模型后方可使用页面 AI'} onClick={() => {
    if (!assistantReady) return
    openPageAssistant(prompt)
  }}>{assistantReady ? label : '配置模型后分析'}</Button>
}

export function Notice({ error, loading, empty }: { error?: unknown; loading?: boolean; empty?: string }) {
  if (error) return <div role="alert" className="rounded-md border border-danger/30 bg-danger/5 p-3 text-sm text-danger">{error instanceof Error ? error.message : String(error)}</div>
  if (loading) return <div role="status" className="py-8 text-sm text-secondary">正在读取已发布数据…</div>
  if (empty) return <div className="py-8 text-sm text-secondary">{empty}</div>
  return null
}

export function ActionableError({ title, action, error, technicalLabel = '错误技术详情', actionLink }: {
  title: string
  action: string
  error: unknown
  technicalLabel?: string
  actionLink?: { label: string; to: string }
}) {
  const technicalDetail = error instanceof Error
    ? error.message
    : typeof error === 'string'
      ? error
      : (() => {
          try {
            return JSON.stringify(error)
          } catch {
            return String(error)
          }
        })()
  return <div role="alert" className="rounded-md border border-danger/30 bg-danger/5 p-3 text-sm">
    <div className="font-medium text-danger">{title}</div>
    <div className="mt-1 text-secondary">{action}{actionLink && <> <Link to={actionLink.to} className="text-accent underline">{actionLink.label}</Link></>}</div>
    {technicalDetail && <details aria-label={technicalLabel} className="mt-2 text-xs text-secondary">
      <summary className="cursor-pointer text-accent">查看技术详情</summary>
      <code className="mt-1 block whitespace-pre-wrap break-words">{technicalDetail}</code>
    </details>}
  </div>
}

export function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'number') return Number.isFinite(value) ? value.toLocaleString('zh-CN', { maximumFractionDigits: 6 }) : '—'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

export function Records({ rows, columns, onSelect, renderers = {} }: {
  rows: ResearchRow[]; columns: readonly (readonly [string, string])[]; onSelect?: (row: ResearchRow) => void; renderers?: Record<string, (row: ResearchRow) => ReactNode>
}) {
  return <div className="pbcio-records"><div className="pbcio-table-scroll"><table style={{ minWidth: Math.max(320, columns.length * 112) }}>
    <thead><tr>{columns.map(([key, label]) => <th key={key}>{label}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={String(row.record_id ?? row.id ?? '') + index}>
      {columns.map(([key], columnIndex) => <td key={key} className={typeof row[key] === 'number' ? 'pbcio-cell-number' : ''}>
        {onSelect && columnIndex === 0 ? <button type="button" className="text-left text-accent hover:underline" onClick={() => onSelect(row)}>{renderers[key] ? renderers[key](row) : <RecordValue value={row[key]} field={key} />}</button> : renderers[key] ? renderers[key](row) :
          key === 'source_url' && typeof row[key] === 'string' && /^(?:https:\/\/|http:\/\/eid\.csrc\.gov\.cn\/fund\/disclose\/)/.test(row[key] as string) ?
            <a href={row[key] as string} target="_blank" rel="noreferrer" className="whitespace-nowrap text-accent underline">原始资料 ↗</a> : <RecordValue value={row[key]} field={key} />}
      </td>)}
    </tr>)}</tbody>
  </table></div>{columns.length > 6 && <p className="border-t border-border px-4 py-1.5 text-xs text-muted">可横向滚动查看完整字段</p>}</div>
}

const STATUS_LABELS: Record<string, string> = {
  HEALTHY: '输入可用', WATCH: '需关注', HALT: '暂停买卖', halt: '暂停买卖',
  ready: '已就绪', unconfigured: '待配置', blocked: '等待处理', unavailable: '未就绪',
  succeeded: '已完成', failed: '失败', queued: '排队', running: '运行中',
  cancelled: '已取消', partial: '部分完成', dispatched: '分批执行', skipped: '已跳过',
}

export function statusLabel(value: string): string {
  return Object.hasOwn(STATUS_LABELS, value) ? STATUS_LABELS[value] : value
}

function RecordValue({ value, field }: { value: unknown; field: string }) {
  const text = displayValue(value)
  const modes: Record<string, string> = { infer: '生成信号', refresh: '更新输入', replay: '历史回放', train: '训练候选', activate: '启用候选', rollback: '恢复原模型', migration: '迁移记录' }
  const state = statusLabel(text)
  if (['status', 'health', 'state_label'].includes(field) && state !== text) return <span title={text} className="pbcio-cell-compact rounded bg-elevated px-2 py-1 text-xs">{state}</span>
  if (field === 'mode' && modes[text]) return <span className="pbcio-cell-compact" title={text}>{modes[text]}</span>
  if (field === 'enabled' && typeof value === 'boolean') return <span className="pbcio-cell-compact">{value ? '已启用' : '未启用'}</span>
  if (field === 'day_change_pct' && typeof value === 'number' && Number.isFinite(value)) return <span className="pbcio-cell-compact">{value > 0 ? '+' : ''}{value.toFixed(2)}%</span>
  if (typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T/.test(value) && /(Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value))) {
    const stamp = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date(value))
    return <time className="pbcio-cell-compact" dateTime={value} title={value + ' · 显示北京时间'}>{stamp}</time>
  }
  if (typeof value === 'string' && /^[a-f\d]{20,}$/i.test(value)) return <code className="pbcio-cell-compact text-xs" title={value}>{value.slice(0, 8)}…{value.slice(-4)}</code>
  if (typeof value === 'number' || /^\d{4}-\d{2}-\d{2}$/.test(text) || /^(symbol|.*_symbol|.*_code|currency|unit|date)$/.test(field)) return <span className="pbcio-cell-compact">{text}</span>
  return <span className={'pbcio-cell-text' + (['name', 'label', 'field', 'definition', 'title', 'error', 'issue', 'reason', 'compiler'].includes(field) ? ' pbcio-cell-prose' : '')}>{text}</span>
}

export function PagedRecords({ title, rows, columns, onSelect, size = 12 }: { title: string; rows: ResearchRow[]; columns: readonly (readonly [string, string])[]; onSelect?: (row: ResearchRow) => void; size?: number }) {
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const stateWords: Record<string, string> = { succeeded: '完成 已完成', failed: '失败', queued: '排队', running: '运行中', cancelled: '取消', partial: '部分完成', infer: '生成信号', refresh: '更新输入', replay: '历史回放', train: '训练候选' }
  const filtered = rows.filter(row => !search || ['id', ...columns.map(([key]) => key)].some(key => (displayValue(row[key]) + ' ' + (stateWords[String(row[key])] || '')).toLowerCase().includes(search.toLowerCase())))
  const current = Math.min(page, Math.max(0, Math.ceil(filtered.length / size) - 1))
  return <section className="min-w-0 space-y-3" aria-label={title}>
    <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="font-medium">{title}</h2><input className={inputClass} aria-label={'搜索' + title} placeholder="搜索名称、代码或状态" value={search} onChange={event => { setSearch(event.target.value); setPage(0) }} /></div>
    <Records rows={filtered.slice(current * size, (current + 1) * size)} columns={columns} onSelect={onSelect} />
    <div className="flex flex-wrap items-center gap-3 text-xs text-secondary"><span>当前已加载 {rows.length} 项，符合筛选 {filtered.length} 项 · 第 {current + 1} 页</span><button type="button" aria-label={title + '上一页'} className={buttonClass} disabled={!current} onClick={() => setPage(current - 1)}>上一页</button><button type="button" aria-label={title + '下一页'} className={buttonClass} disabled={(current + 1) * size >= filtered.length} onClick={() => setPage(current + 1)}>下一页</button></div>
  </section>
}

export function CatalogLayout({ selected, catalog, children, onClear, focusDetail = false }: { selected: string; catalog: ReactNode; children: ReactNode; onClear: () => void; focusDetail?: boolean }) {
  const element = useRef<HTMLDivElement>(null)
  const [wide, setWide] = useState(false)
  const [open, setOpen] = useState(true)
  const [mobileOpen, setMobileOpen] = useState(false)
  useEffect(() => {
    if (!element.current) return
    const measure = () => {
      if (element.current) setWide(element.current.clientWidth >= 864)
    }
    measure()
    if (typeof ResizeObserver === 'undefined') { window.addEventListener('resize', measure); return () => window.removeEventListener('resize', measure) }
    const observer = new ResizeObserver(measure)
    observer.observe(element.current)
    return () => observer.disconnect()
  }, [])
  useEffect(() => { setMobileOpen(false) }, [selected])
  useEffect(() => { if (focusDetail) setOpen(false) }, [focusDetail])
  const visible = wide ? open : mobileOpen
  return <div ref={element} className="pbcio-catalog-layout space-y-4">
    {selected && <div className="flex flex-wrap items-center gap-2"><Button onClick={() => wide ? setOpen(!open) : setMobileOpen(!mobileOpen)}>{visible ? '收起标的目录' : '展开标的目录'}</Button><Button onClick={onClear}>返回全目录</Button></div>}
    <div className="pbcio-master-detail" data-selected={!!selected} data-directory-open={visible}>
      {(!selected || visible) && <aside aria-label="标的目录" className="space-y-3">{catalog}</aside>}
      {selected && <section aria-label="标的详情" className="min-w-0 space-y-5">{children}</section>}
    </div>
  </div>
}

export function securityTypeLabel(row: ResearchRow): string {
  const typeNames: Record<string, string> = { stock: '股票', common: '普通股', adr: 'ADR', reit: 'REIT', unclassified: '类型待核' }
  const label = typeNames[String(row.type)] || String(row.type || '')
  return row.issuer_type === 'reit' && row.type !== 'reit' ? label + ' · REIT' : label
}

export function CatalogEntries({ rows, symbol, onSelect }: { rows: ResearchRow[]; symbol: string; onSelect: (row: ResearchRow) => void }) {
  return <div className="pbcio-catalog-list">{rows.map(row => <button type="button" key={String(row.symbol)} aria-current={row.symbol === symbol} className="pbcio-catalog-item" onClick={() => onSelect(row)}>
    <span className="pbcio-catalog-name">{String(row.name || row.symbol)}</span>
    <span className="pbcio-catalog-meta"><span className="pbcio-catalog-code">{String(row.symbol)}</span><span>{String(row.category || securityTypeLabel(row))}</span>{typeof row.day_change_pct === 'number' && Number.isFinite(row.day_change_pct) && <span className="pbcio-catalog-code">{row.day_change_pct > 0 ? '+' : ''}{row.day_change_pct.toFixed(2)}%</span>}</span>
  </button>)}</div>
}

export function Metrics({ items }: { items: { label: string; value: ReactNode; note?: ReactNode }[] }) {
  return <dl className="pbcio-metrics">{items.map(item => <div className="pbcio-metric" key={item.label}><dt>{item.label}</dt><dd>{item.value}</dd>{item.note && <div className="pbcio-metric-note">{item.note}</div>}</div>)}</dl>
}

export const formatNumber = (value: unknown, decimals = 2) => typeof value === 'number' && Number.isFinite(value) ? value.toLocaleString('zh-CN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals }) : '—'
export const signedNumber = (value: unknown, decimals = 2) => typeof value === 'number' && Number.isFinite(value) ? (value > 0 ? '+' : '') + formatNumber(value, decimals) : '—'

export function WindowSummary({ summary, unit = '', rate = false }: { summary?: ResearchRow; unit?: string; rate?: boolean }) {
  if (!summary?.count) return null
  const scale = rate ? 100 : 1
  const last = typeof summary.last === 'number' ? summary.last * scale : null
  const delta = typeof summary.change === 'number' ? summary.change * (rate ? 10000 : 1) : null
  const ratio = typeof summary.change_ratio === 'number' ? summary.change_ratio * 100 : null
  const hasRatio = !rate && ratio !== null
  return <div className="space-y-2"><Metrics items={[
    { label: '最近有效值', value: <>{formatNumber(last, rate || (last !== null && last < 10) ? 4 : 2)} <span className="text-sm font-normal">{rate ? '%' : unit}</span></>, note: String(summary.end_date || '') },
    { label: '所选区间变化', value: <>{signedNumber(hasRatio ? ratio : delta)} <span className="text-sm font-normal">{hasRatio ? '%' : rate ? 'bp' : unit}</span></>, note: summary.comparable === false ? String(summary.reason || '') : '相对首个有效观测，按原指标口径' },
    { label: '有效观察', value: <>{displayValue(summary.count)} <span className="text-sm font-normal">个</span></>, note: <>{String(summary.start_date || '')} 至 {String(summary.end_date || '')}</> },
  ]} />{typeof summary.minimum === 'number' && <p className="text-xs text-secondary">区间最低 {formatNumber(summary.minimum * scale, rate ? 4 : 2)}，最高 {formatNumber(Number(summary.maximum) * scale, rate ? 4 : 2)} {rate ? '%' : unit}；仅使用实际有效观察，不填补未发布日期。</p>}</div>
}

export function LineChart({ rows, field = 'value', scope, unit }: {
  rows: ResearchRow[]; field?: string; scope: string; unit?: string
}) {
  const series = useMemo<PlotSeries[]>(() => {
    const points = new Map<string, number>()
    for (const row of rows) {
      const time = String(row.date ?? '')
      if (row[field] === null || row[field] === undefined || row[field] === '') continue
      const value = Number(row[field])
      if (/^\d{4}-\d{2}-\d{2}$/.test(time) && Number.isFinite(value)) points.set(time, value)
    }
    return [{
      id: scope, type: 'Line', pane: 0,
      data: [...points].sort(([a], [b]) => a.localeCompare(b)).map(([time, value]) => ({ time, value })),
    }]
  }, [rows, field, scope])
  if (!series[0].data.length) return <Notice empty={`暂无${scope}数据`} />
  return <div aria-label={scope + '走势图'} className="min-w-0">
    {unit && <div className="text-xs text-secondary">{unit}</div>}
    <FinancialPlot scope={scope} series={series} height={300} paneHeights={[300]} visibleBars="all" />
  </div>
}

export function DateRange({ start, end, onChange }: { start: string; end: string; onChange: (patch: Record<string, string>) => void }) {
  return <div className="flex flex-wrap items-center gap-2">
    <label className="flex items-center gap-2 text-xs text-secondary">起始<input type="date" aria-label="起始日期" value={start} max={end} className={inputClass} onChange={event => onChange({ start: event.target.value })} /></label>
    <label className="flex items-center gap-2 text-xs text-secondary">截止<input type="date" aria-label="截止日期" value={end} min={start} className={inputClass} onChange={event => onChange({ end: event.target.value })} /></label>
  </div>
}

export function ComparisonChart({ series, scope }: { series: { symbol: string; points: { date: string; value: number }[]; price_basis?: string; currency?: string }[]; scope: string }) {
  const colors = ['#3b82f6', '#e8973c', '#16a085', '#a855f7', '#db7093', '#6b8e23', '#64748b', '#bc8f8f']
  const plots: PlotSeries[] = series.map((item, index) => ({ id: item.symbol, type: 'Line', pane: 0, color: colors[index % colors.length], data: item.points.map(point => ({ time: point.date, value: point.value })) }))
  if (!series.length) return <Notice empty="暂无可比较数据" />
  return <div className="min-w-0 space-y-2"><div className="flex flex-wrap gap-4 text-xs">{series.map((item, index) => <span key={item.symbol} style={{ color: colors[index % colors.length] }}>{item.symbol}{item.price_basis ? ' · ' + basisLabel(item.price_basis) : ''}{item.currency ? ' · ' + item.currency : ''}</span>)}<span className="text-secondary">共同首日为 100</span></div><FinancialPlot scope={scope} series={plots} height={320} paneHeights={[320]} visibleBars="all" /></div>
}

export function YieldCurveChart({ rows, onSelect }: { rows: ResearchRow[]; onSelect: (term: number) => void }) {
  const points = rows.filter(row => typeof row.term_years === 'number' && typeof row.value === 'number').map(row => ({ x: Number(row.term_years), y: Number(row.value) * 100 })).sort((a, b) => a.x - b.x)
  if (!points.length) return <Notice empty="暂无收益率曲线数据" />
  const maxX = Math.max(...points.map(point => point.x), 1)
  const minimum = Math.min(...points.map(point => point.y))
  const maximum = Math.max(...points.map(point => point.y))
  const pad = Math.max((maximum - minimum) * 0.15, 0.05)
  const low = minimum - pad, high = maximum + pad
  const px = (x: number) => 55 + x / maxX * 610
  const py = (y: number) => 215 - (y - low) / (high - low) * 180
  return <svg viewBox="0 0 700 260" className="w-full text-secondary" role="img" aria-label="所选观察日的收益率期限曲线">
    {[0, 1, 2, 3, 4].map(tick => { const value = low + (high - low) * tick / 4; return <g key={tick}><line x1={55} x2={665} y1={py(value)} y2={py(value)} stroke="currentColor" opacity={0.15} /><text x={48} y={py(value) + 4} textAnchor="end" fontSize={11} fill="currentColor">{value.toFixed(2)}%</text></g> })}
    {[1, 3, 5, 10, 20, 30].filter(x => x <= maxX).map(x => <text key={x} x={px(x)} y={237} textAnchor="middle" fontSize={11} fill="currentColor">{x}年</text>)}
    <polyline points={points.map(point => px(point.x) + ',' + py(point.y)).join(' ')} fill="none" stroke="currentColor" className="text-accent" strokeWidth={2} />
    {points.map(point => <circle key={point.x} cx={px(point.x)} cy={py(point.y)} r={3.5} fill="currentColor" className="cursor-pointer text-accent" tabIndex={0} role="button" aria-label={formatCurveTerm(point.x) + '收益率 ' + point.y.toFixed(4) + '%'} onClick={() => onSelect(point.x)} onKeyDown={event => { if (event.key === 'Enter') onSelect(point.x) }}><title>{formatCurveTerm(point.x)} · {point.y.toFixed(4)}%</title></circle>)}
  </svg>
}

export function actionError(error: unknown) {
  toast(error instanceof Error ? error.message : String(error), 'error')
}

export function initialDates() {
  const today = new Date()
  const end = today.toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' })
  const start = new Date(today)
  start.setFullYear(start.getFullYear() - 1)
  return { start: start.toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' }), end }
}
