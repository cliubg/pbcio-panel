import { useEffect, useMemo, useRef, type ReactNode } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { Sparkles } from 'lucide-react'
import { FinancialPlot } from '@/components/charts/FinancialPlot'
import { PageHeader } from '@/components/PageHeader'
import { toast } from '@/components/Toast'
import { getResearchContext, setResearchContext, useResearchContext } from '@/lib/researchContext'
import type { AssistantContext } from '@/custom/assistant/client'
import { openAssistant, sendMessage, setPageContext, useAssistantStore } from '@/custom/assistant/store'
import type { PlotSeries } from '@/lib/lightweight-model'
import type { ResearchRow } from '@/lib/pbcioTypes'

export const inputClass = 'min-h-9 rounded-md border border-border bg-surface px-3 py-1.5 text-sm text-foreground max-w-full'
export const buttonClass = 'min-h-9 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-overlay disabled:opacity-50'
export const basisLabel = (value: unknown) => ({ raw: '原始报价', split_adjusted: '拆股调整', split_dividend_adjusted: '拆股及分红调整', price_index: '价格指数', total_return_index: '全收益指数', qfq: '前复权', source_adjustment_basis_unverified: '源调整口径待核', index_return_basis_unverified: '指数收益版本待核' } as Record<string, string>)[String(value)] || String(value || '源未说明')

export function Button({ children, onClick, disabled, active }: {
  children: ReactNode; onClick: () => void; disabled?: boolean; active?: boolean
}) {
  return <button type="button" onClick={onClick} disabled={disabled} aria-pressed={active}
    className={buttonClass + (active ? ' bg-accent/10 text-accent border-accent/30' : '')}>{children}</button>
}

export function Tabs({ value, choices, onChange }: {
  value: string; choices: readonly (readonly [string, string])[]; onChange: (value: string) => void
}) {
  return <div className="flex flex-wrap gap-2" role="group" aria-label="页面内容">
    {choices.map(([id, label]) => <Button key={id} active={value === id} onClick={() => onChange(id)}>{label}</Button>)}
  </div>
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

const pageContexts = new Map<symbol, { context: AssistantContext & { route: string }; priority: number; order: number }>()
let contextOrder = 0
function publishPageContext() {
  const selected = [...pageContexts.values()].sort((a, b) => b.priority - a.priority || b.order - a.order)[0]
  setResearchContext(selected?.context ?? null)
}

export function usePageContext(context: AssistantContext, enabled = true, priority = 1) {
  const location = useLocation()
  const owner = useRef(Symbol('page-context'))
  const serialized = JSON.stringify(context)
  useEffect(() => {
    if (!enabled) return
    const snapshot = { ...JSON.parse(serialized), route: location.pathname }
    const key = owner.current
    pageContexts.set(key, { context: snapshot, priority, order: ++contextOrder })
    publishPageContext()
    return () => { pageContexts.delete(key); publishPageContext() }
  }, [serialized, location.pathname, enabled, priority])
}

export function ResearchHeader({ title, path, context }: {
  title: string; path: string; context: AssistantContext
}) {
  const location = useLocation()
  const { sending } = useAssistantStore()
  const liveContext = useResearchContext()
  const selectedContext = liveContext?.route === location.pathname ? liveContext : context
  const nativeSource = selectedContext.filters?.source === 'tsp' || (selectedContext.market === 'CN' && selectedContext.asset_type === 'stock' && selectedContext.dataset === 'financials')
  const sourceLink = selectedContext.domain === '资产研究' && selectedContext.symbol ? '/settings?' + new URLSearchParams({ tab: 'data-sources', source_view: nativeSource ? 'market' : 'routing', dataset: selectedContext.dataset || 'daily', symbol: selectedContext.symbol, source: nativeSource ? '' : typeof selectedContext.filters?.source === 'string' ? selectedContext.filters.source : '' }) : ''
  usePageContext({ page: path, ...context }, true, 0)
  return <PageHeader title={title} subtitle={path} right={
    <div className="flex flex-wrap items-center gap-3">{sourceLink && <Link className="text-sm text-accent underline" to={sourceLink}>来源与更新 ↗</Link>}<Button disabled={sending} onClick={() => {
      const current = getResearchContext()
      const selection = current?.route === location.pathname ? current : { page: path, ...context, route: location.pathname }
      setPageContext(selection)
      setResearchContext(selection)
      openAssistant()
      sendMessage('请基于当前页面选中的对象、期间、币种和已发布真实数据做研究分析，先给要点，再列关键依据、实际日期与来源，说明数据缺口。')
    }}><span className="inline-flex items-center gap-2"><Sparkles size={15} />AI 分析当前内容</span></Button></div>
  } />
}

export function AskAI({ label, prompt }: { label: string; prompt: string }) {
  const { sending } = useAssistantStore()
  return <Button disabled={sending} onClick={() => { const current = getResearchContext(); if (current) setPageContext(current); openAssistant(); sendMessage(prompt) }}>{label}</Button>
}

export function Notice({ error, loading, empty }: { error?: unknown; loading?: boolean; empty?: string }) {
  if (error) return <div role="alert" className="rounded-md border border-danger/30 bg-danger/5 p-3 text-sm text-danger">{error instanceof Error ? error.message : String(error)}</div>
  if (loading) return <div role="status" className="py-8 text-sm text-secondary">正在读取已发布数据…</div>
  if (empty) return <div className="py-8 text-sm text-secondary">{empty}</div>
  return null
}

export function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'number') return Number.isFinite(value) ? value.toLocaleString('zh-CN', { maximumFractionDigits: 6 }) : '—'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

export function Records({ rows, columns, onSelect }: {
  rows: ResearchRow[]; columns: readonly (readonly [string, string])[]; onSelect?: (row: ResearchRow) => void
}) {
  return <div className="max-w-full overflow-x-auto"><table className="w-full text-left text-sm">
    <thead><tr>{columns.map(([key, label]) => <th key={key} className="whitespace-nowrap border-b border-border px-3 py-2 font-medium text-secondary">{label}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={String(row.record_id ?? row.id ?? '') + index} className="border-b border-border/60 hover:bg-overlay">
      {columns.map(([key], columnIndex) => <td key={key} className={'px-3 py-2 align-top' + (key === 'category' ? ' min-w-28' : '')}>
        {onSelect && columnIndex === 0 ? <button type="button" className="text-accent hover:underline" onClick={() => onSelect(row)}>{displayValue(row[key])}</button> :
          key === 'source_url' && typeof row[key] === 'string' && /^https:\/\//.test(row[key] as string) ?
            <a href={row[key] as string} target="_blank" rel="noreferrer" className="text-accent underline">原始资料 ↗</a> : displayValue(row[key])}
      </td>)}
    </tr>)}</tbody>
  </table></div>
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
  if (!series[0].data.length) return null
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
  if (!series.length) return null
  return <div className="min-w-0 space-y-2"><div className="flex flex-wrap gap-4 text-xs">{series.map((item, index) => <span key={item.symbol} style={{ color: colors[index % colors.length] }}>{item.symbol}{item.price_basis ? ' · ' + basisLabel(item.price_basis) : ''}{item.currency ? ' · ' + item.currency : ''}</span>)}<span className="text-secondary">共同首日为 100</span></div><FinancialPlot scope={scope} series={plots} height={320} paneHeights={[320]} visibleBars="all" /></div>
}

export function YieldCurveChart({ rows, onSelect }: { rows: ResearchRow[]; onSelect: (term: number) => void }) {
  const points = rows.filter(row => typeof row.term_years === 'number' && typeof row.value === 'number').map(row => ({ x: Number(row.term_years), y: Number(row.value) * 100 })).sort((a, b) => a.x - b.x)
  if (!points.length) return null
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
    {points.map(point => <circle key={point.x} cx={px(point.x)} cy={py(point.y)} r={3.5} fill="currentColor" className="cursor-pointer text-accent" tabIndex={0} role="button" aria-label={point.x + '年收益率' + point.y.toFixed(4) + '%'} onClick={() => onSelect(point.x)} onKeyDown={event => { if (event.key === 'Enter') onSelect(point.x) }}><title>{point.x}年 · {point.y.toFixed(4)}%</title></circle>)}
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
