import { useEffect } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { useResearchContext } from '@/lib/researchContext'
import type { ResearchRow, ResearchSource } from '@/lib/pbcioTypes'
import {
  ActionableError, Button, CatalogEntries, CatalogLayout, ComparisonChart, DateRange, Metrics,
  actionError, buttonClass, inputClass, initialDates, LineChart, Notice, Records, ResearchHeader,
  Tabs, displayValue, formatNumber, openPageAssistant, signedNumber, useAssistantAvailability,
  useSelection,
} from './ui'

const PROFILE_FIELDS: readonly (readonly [string, string])[] = [
  ['name', '基金名称'], ['symbol', '份额代码'], ['fund_type', '投资类型'], ['invest_type', '投资风格'],
  ['management', '基金管理人'], ['custodian', '基金托管人'], ['inception_date', '成立日'], ['operation_type', '运作类型'],
  ['benchmark', '业绩比较基准'], ['m_fee', '管理费（%）'], ['c_fee', '托管费（%）'],
  ['fund_market', '登记市场（E场内/O场外）'], ['status', '源报存续状态'], ['source', '来源'],
]

const DATASETS: Record<string, string> = { profile: 'fund_profiles', nav: 'fund_nav', managers: 'fund_managers', dividends: 'fund_dividends', holdings: 'fund_holdings', assets: 'fund_assets', filings: 'fund_filings' }

type FundQuestion = { id: string; title: string; prompt: string; disabledReason?: string }
type FundQueryIssue = { title: string; error: unknown; retry: () => void }

const VIEW_LABELS: Record<string, string> = {
  profile: '基金档案',
  nav: '净值与收益',
  managers: '基金经理',
  dividends: '基金分红',
  holdings: '披露持仓',
  assets: '披露规模',
  filings: '基金公告',
}

const DATASET_LABELS: Record<string, string> = {
  fund_profiles: '基金档案',
  fund_nav: '基金份额净值',
  fund_money_yield: '货币基金收益',
  fund_managers: '基金经理',
  fund_dividends: '基金分红',
  fund_holdings: '披露持仓',
  fund_assets: '披露规模',
  fund_filings: '基金公告',
}

function formatFundFrequency(value: unknown): string {
  if (value === undefined || value === null || value === '') return '—'
  return (({ daily: '日频', weekly: '周频', monthly: '月频' } as Record<string, string>)[String(value)] || String(value))
}

function fundSourceLabel(sources: ResearchSource[] | undefined, source: unknown): string {
  const key = String(source || '')
  return sources?.find(item => item.name === key)?.display_name || key || '未返回'
}

function fundSourceLink(dataset: string, source: string, symbol: string, start: string, end: string) {
  return '/research/sources?' + new URLSearchParams({
    dataset, ...(source ? { source } : {}), symbol, start_date: start, end_date: end,
  })
}

function FundQueryErrors({ errors }: { errors: FundQueryIssue[] }) {
  return <>{errors.filter(item => item.error).map(item => (
    <div key={item.title} className="space-y-2">
      <ActionableError title={item.title} action="可单独重试当前查询，已成功的模块不会被清空。" error={item.error} />
      <Button onClick={item.retry}>重试{item.title}</Button>
    </div>
  ))}</>
}

function FundSourceCoverage({ dataset, source, sourceLabel, latestDate, frequency, generation, coverage, issues = [], errors = [], loading = false, empty, symbol, start, end }: {
  dataset: string
  source?: string
  sourceLabel: string
  latestDate?: string
  frequency?: string
  generation?: unknown
  coverage?: { rows?: number; first_date?: string | null; last_date?: string | null }
  issues?: ResearchRow[]
  errors?: FundQueryIssue[]
  loading?: boolean
  empty?: string
  symbol: string
  start: string
  end: string
}) {
  const hasError = errors.some(item => item.error)
  return (
    <section aria-label="来源与覆盖" className="space-y-3 rounded-lg border border-border p-3">
      <h2 className="font-medium">来源与覆盖</h2>
      <Metrics items={[
        { label: '数据集', value: DATASET_LABELS[dataset] || dataset },
        { label: '来源', value: sourceLabel },
        { label: '最新发布日期', value: latestDate || '—' },
        { label: '频率', value: frequency || '—' },
        { label: '数据版本', value: generation === undefined || generation === null ? '—' : String(generation) },
      ]} />
      {coverage?.rows ? (
        <p className="text-xs text-secondary">
          当前已发布覆盖 {coverage.rows} 条 · {coverage.first_date || '—'} 至 {coverage.last_date || '—'}。仅报告已发布数据，不代表全市场。
        </p>
      ) : (
        <p className="text-xs text-secondary">当前已发布覆盖未返回，不代表该数据集没有数据。</p>
      )}
      {issues.map(issue => <Notice key={String(issue.id || issue.symbol || issue.message)} error={String(issue.message || '该来源存在已登记数据问题，请查看数据源管理。')} />)}
      <FundQueryErrors errors={errors} />
      {!hasError && <Notice loading={loading} empty={empty} />}
      <div className="flex flex-wrap gap-3 text-sm">
        <Link className="text-accent underline" to={fundSourceLink(dataset, source || '', symbol, start, end)}>来源与更新</Link>
        <Link className="text-accent underline" to={'/research/sources?dataset=' + encodeURIComponent(dataset)}>查看缺口与补数</Link>
      </div>
    </section>
  )
}

function FundPageAi({ questions, contextReady, loading = false, error, sourceLoading = false, sourceError, benchmarkError, benchmarkRetry }: {
  questions: FundQuestion[]
  contextReady: boolean
  loading?: boolean
  error?: unknown
  sourceLoading?: boolean
  sourceError?: unknown
  benchmarkError?: unknown
  benchmarkRetry?: () => void
}) {
  const assistant = useAssistantAvailability()
  const assistantReady = assistant.data?.configured === true
  const commonReason = !assistantReady
    ? '配置模型后可运行下方问题；问题预览仍可查看。'
    : !contextReady
      ? '正在同步当前页面的 AI 上下文…'
      : loading
        ? '当前数据仍在读取，问题暂不可发送。'
        : error
          ? '当前查询失败，修复或重试后再发送问题。'
          : sourceLoading
            ? '来源状态仍在读取，问题暂不可发送。'
            : sourceError
              ? '来源状态读取失败，重试后再发送问题。'
              : undefined
  return (
    <section aria-label="页面 AI" className="space-y-3 rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-medium">页面 AI</h2>
        <span className="text-xs text-secondary">{commonReason || '基于当前对象、日期和已发布数据提问'}</span>
      </div>
      <div aria-label="页面 AI 问题" className="grid gap-2">
        {questions.map(question => {
          const disabledReason = commonReason || question.disabledReason
          return (
            <button
              key={question.id}
              type="button"
              data-prompt={question.prompt}
              className={`${buttonClass} min-h-11 w-full justify-start whitespace-normal text-left`}
              disabled={!!disabledReason}
              title={disabledReason}
              onClick={() => !disabledReason && openPageAssistant(question.prompt)}
            >
              {question.title}
            </button>
          )
        })}
      </div>
      {benchmarkError != null && benchmarkRetry && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-secondary">参考指数比较查询失败，其它问题仍可使用。</span>
          <Button onClick={benchmarkRetry}>重试参考指数比较</Button>
        </div>
      )}
      {!assistantReady && (
        <Link className="text-sm text-accent underline" to="/settings?tab=ai">去配置模型</Link>
      )}
    </section>
  )
}

function FundConclusion({ view, rows, reason, loading, error, retry, shareLabel, shareRequired, holdingPeriod, managerAsOf, emptyText, onSync, syncDisabled, benchmark }: {
  view: string
  rows: ResearchRow[]
  reason?: string
  loading: boolean
  error?: unknown
  retry: () => void
  shareLabel: string
  shareRequired: boolean
  holdingPeriod: string
  managerAsOf: string
  emptyText: string
  onSync: () => void
  syncDisabled: boolean
  benchmark: string
}) {
  const latest = rows.at(-1)
  const first = rows[0]
  const latestDate = String(latest?.date ?? latest?.announcement_date ?? latest?.ex_date ?? latest?.period_end ?? '')
  const firstDate = String(first?.date ?? first?.announcement_date ?? first?.ex_date ?? first?.period_end ?? '')
  const change = view === 'nav' && typeof first?.value === 'number' && typeof latest?.value === 'number' && first.value !== 0
    ? ((latest.value - first.value) / first.value) : null
  return (
    <section aria-label="当前结论" className="space-y-3 rounded-lg border border-border p-3">
      <h2 className="font-medium">当前结论</h2>
      {loading && <Notice loading />}
      {!loading && error != null && (
        <div className="space-y-2">
          <ActionableError title={`${VIEW_LABELS[view] || view}查询`} action="可重试当前模块，其它已发布结果保持不变。" error={error} />
          <Button onClick={retry}>重试{VIEW_LABELS[view] || view}</Button>
        </div>
      )}
      {!loading && !error && (() => {
        if (shareRequired) return <p className="text-sm text-secondary">{shareLabel === '未选择' ? '请选择披露份额：同一代码存在多个已披露份额，选择份额后再查看收益或净值结论。' : `份额类别 ${shareLabel}：${emptyText}`}</p>
        if (!rows.length) return (
          <div className="space-y-2">
            <p className="text-sm text-secondary">份额类别 {shareLabel} · {reason || emptyText}</p>
            <Button disabled={syncDisabled} onClick={onSync}>同步当前资料</Button>
          </div>
        )
        if (view === 'nav') return (
          <div className="space-y-1 text-sm">
            <p>份额类别 {shareLabel} · 最新净值日 {latestDate || '—'} · 来源记录 {rows.length} 条</p>
            {change !== null && <p>区间变化 {(change * 100).toFixed(2)}%</p>}
            <p className="text-xs text-secondary">{firstDate} 至 {latestDate}，仅按当前已发布记录计算。</p>
          </div>
        )
        if (view === 'managers') return <p className="text-sm">份额类别 {shareLabel} · {managerAsOf ? `观察日 ${managerAsOf} · 现任与历任任期按来源公告分列。` : '经理任期按来源公告分列。'}</p>
        if (view === 'holdings') return <p className="text-sm">份额类别 {shareLabel} · 报告期 {holdingPeriod || latestDate || '—'} · 已披露 {rows.length} 项，按来源分母分别列示。</p>
        if (view === 'dividends') return <p className="text-sm">份额类别 {shareLabel} · 最新除息日 {latestDate || '—'} · 已发布分红记录 {rows.length} 条。</p>
        if (view === 'assets') return <p className="text-sm">份额类别 {shareLabel} · 最新披露报告期 {latestDate || '—'} · 已发布规模记录 {rows.length} 条。</p>
        if (view === 'filings') return <p className="text-sm">份额类别 {shareLabel} · 最新公告日 {latestDate || '—'} · 已发布公告 {rows.length} 条。</p>
        return <p className="text-sm">份额类别 {shareLabel} · {latest?.name ? `${latest.name} · ` : ''}最新档案发布日 {latestDate || '—'} · 当前对象 {rows.length ? '已有已发布档案' : ''}</p>
      })()}
      {view === 'nav' && <p className="text-xs text-secondary">参考指数不是产品正式业绩基准，仅用于共同有效日比较；当前参考指数 {benchmark}。</p>}
    </section>
  )
}

export function Funds() {
  const { params, update } = useSelection()
  const location = useLocation()
  const liveResearchContext = useResearchContext()
  const defaults = initialDates()
  const q = params.get('q') || ''
  const category = params.get('category') || ''
  const operation = params.get('operation') || ''
  const investment = params.get('investment') || ''
  const investType = params.get('invest_type') || ''
  const symbol = params.get('symbol') || ''
  const start = params.get('start') || defaults.start
  const end = params.get('end') || defaults.end
  const view = params.get('view') || 'profile'
  const benchmark = params.get('benchmark') || '000300.SH'
  const offset = Number(params.get('offset') || 0)
  const query = { q, asset_type: 'fund', category, operation, investment, invest_type: investType, market: 'CN', offset, limit: 40 }
  const catalog = useQuery({ queryKey: QK.pbcioCatalog(query), queryFn: () => api.pbcioCatalog(query) })
  const qc = useQueryClient()
  const selectedQuery = { symbol }
  const identityQuery = { q: symbol, asset_type: 'fund', limit: 5 }
  const identity = useQuery({ queryKey: QK.pbcioCatalog(identityQuery), queryFn: () => api.pbcioCatalog(identityQuery), enabled: !!symbol })
  const peerQuery = { q: symbol.split('.')[0], asset_type: 'fund', limit: 20 }
  const sameCode = useQuery({ queryKey: QK.pbcioCatalog(peerQuery), queryFn: () => api.pbcioCatalog(peerQuery), enabled: !!symbol })
  const profile = useQuery({ queryKey: QK.pbcioObservations('fund_profiles', selectedQuery), queryFn: () => api.pbcioObservations('fund_profiles', selectedQuery), enabled: !!symbol })
  const managers = useQuery({ queryKey: QK.pbcioObservations('fund_managers', selectedQuery), queryFn: () => api.pbcioObservations('fund_managers', selectedQuery), enabled: !!symbol })
  const classification = useQuery({ queryKey: QK.pbcioObservations('fund_classifications', selectedQuery), queryFn: () => api.pbcioObservations('fund_classifications', selectedQuery), enabled: !!symbol })
  const sourceStatus = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources, staleTime: 30000, retry: false })
  const coverage = useQuery({ queryKey: QK.pbcioCoverage, queryFn: api.pbcioCoverage, staleTime: 30000, retry: false })
  const latest = profile.data?.rows.at(-1)
  const known = identity.data?.items.find(item => item.symbol === symbol) || catalog.data?.items.find(item => item.symbol === symbol)
  const fineClass = classification.data?.rows.at(-1)
  const registeredType = String(fineClass?.category || known?.category || latest?.fund_type || '')
  const moneyMarket = registeredType.includes('货币')
  const navQuery = { symbol, start_date: start, end_date: end }
  const nav = useQuery({ queryKey: QK.pbcioObservations('fund_nav', navQuery), queryFn: () => api.pbcioObservations('fund_nav', navQuery), enabled: !!symbol && view === 'nav', refetchInterval: 60000 })
  const earnings = useQuery({ queryKey: QK.pbcioObservations('fund_money_yield', navQuery), queryFn: () => api.pbcioObservations('fund_money_yield', navQuery),
    enabled: !!symbol && view === 'nav' && (moneyMarket || !registeredType || registeredType === '待分类'), refetchInterval: 60000 })
  const yields = earnings.data?.rows ?? []
  const shareClasses = new Map([...(nav.data?.rows ?? []), ...yields].filter(row => row.source_share_class).map(row =>
    [String(row.source_share_class), String(row.source_share_name || row.source_share_class)]))
  const requestedShare = params.get('share_class') || ''
  const shareClass = shareClasses.has(requestedShare) ? requestedShare : shareClasses.size === 1 ? [...shareClasses.keys()][0] : ''
  const earningsRows = shareClasses.size ? yields.filter(row => row.source_share_class === shareClass) : yields
  const convertedIncome = earningsRows.some(row => row.source_income_shares === 100 || row.source_income_shares === 1000000)
  const incomeHeading = convertedIncome ? '折算每万份已实现收益' : '每万份已实现收益'
  const showEarnings = moneyMarket || yields.length > 0
  const chooseNavSource = view === 'nav' && !showEarnings && Boolean(nav.data?.reason && !nav.data.source)
  const compareNav = !showEarnings || Boolean(nav.data?.rows.length)
  const performance = useQuery({ queryKey: ['pbcio', 'fundPerformance', symbol, benchmark, start, end], queryFn: () => api.pbcioFundPerformance(symbol, benchmark, start, end), enabled: !!symbol && view === 'nav' && compareNav })
  const dividends = useQuery({ queryKey: QK.pbcioObservations('fund_dividends', selectedQuery), queryFn: () => api.pbcioObservations('fund_dividends', selectedQuery), enabled: !!symbol && view === 'dividends' })
  const extraDataset = view === 'nav' && showEarnings ? 'fund_money_yield' : DATASETS[view] || 'fund_profiles'
  const extraQuery = { symbol, ...(view === 'filings' ? { start_date: start, end_date: end } : {}) }
  const extra = useQuery({ queryKey: QK.pbcioObservations(extraDataset, extraQuery), queryFn: () => api.pbcioObservations(extraDataset, extraQuery), enabled: !!symbol && ['holdings', 'assets', 'filings'].includes(view), refetchInterval: 15000 })
  const navSource = showEarnings ? earnings.data?.source || 'csrc_eid' : nav.data?.source || ''
  const sync = useMutation({
    mutationFn: () => api.pbcioSync(['holdings', 'assets', 'filings'].includes(view) ? extra.data?.source || 'eastmoney' : view === 'nav' ? navSource || 'tushare' : view === 'managers' ? managers.data?.source || 'tushare' : profile.data?.source || 'tushare', extraDataset, {
      symbol,
      ...(['nav', 'dividends', 'filings'].includes(view) ? { start_date: start, end_date: end } : {}),
      ...(view === 'holdings' && holdingPeriod ? { period_end: holdingPeriod } : {}),
      ...(view === 'filings' && extra.data?.source !== 'csrc_eid' ? { category: 'manager' } : {}),
    }, 0),
    onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioRoot }), onError: actionError,
  })
  const syncJob = useQuery({ queryKey: ['pbcio', 'fundSync', sync.data?.job?.id], queryFn: () => api.pbcioJob(sync.data!.job!.id), enabled: !!sync.data?.job?.id,
    refetchInterval: query => ['queued', 'running'].includes(query.state.data?.job.status || 'queued') ? 3000 : false })
  useEffect(() => {
    if (['succeeded', 'partial'].includes(syncJob.data?.job.status || '')) void qc.invalidateQueries({ queryKey: QK.pbcioRoot })
  }, [syncJob.data?.job.id, syncJob.data?.job.status, qc])
  const currentManagers = (managers.data?.rows ?? []).filter(row => row.appointment_state === 'current')
  const historicalManagers = (managers.data?.rows ?? []).filter(row => row.appointment_state === 'historical')
    .sort((a, b) => String(b.begin_date ?? '').localeCompare(String(a.begin_date ?? '')))
  const otherManagers = (managers.data?.rows ?? []).filter(row => row.appointment_state === 'unverified' || row.appointment_state === 'upcoming')
  const managerNames = Array.isArray(managers.data?.summary.current_managers)
    ? managers.data.summary.current_managers.join('、') : [...new Set(currentManagers.map(row => String(row.manager_name ?? row.name ?? '')))].join('、')
  const managerColumns = [['name', '基金经理'], ['begin_date', '任职日'], ['end_date', '离任日'], ['announcement_date', '公告日'], ['source_url', '来源']] as const
  const managerDates = {
    begin_date: (row: ResearchRow) => <span className="whitespace-nowrap">{row.appointment_start_status === 'unverified' ? '待核实' : displayValue(row.begin_date)}</span>,
    end_date: (row: ResearchRow) => <span className="whitespace-nowrap">{displayValue(row.end_date)}</span>,
    announcement_date: (row: ResearchRow) => <span className="whitespace-nowrap">{displayValue(row.announcement_date)}</span>,
  }
  const reportedOperation = ['ETF', 'LOF', '开放式', '封闭式', '契约型开放式', '契约型封闭式'].includes(String(latest?.operation_type)) ? latest?.operation_type : undefined
  const fields = [
    { label: fineClass || known?.classification_status === 'detailed_published' ? '细分类' : '登记类别',
      value: fineClass?.category ?? known?.category },
    ...PROFILE_FIELDS.map(([key, label]) => ({
      label,
      value: key === 'operation_type' ? known ? known.operation_type : reportedOperation
        : key === 'invest_type' && latest?.classification_basis === 'wind_investment_type_secondary' ? known?.invest_type
        : latest?.[key] ?? known?.[key],
    })),
  ]
  const rawNavRows: ResearchRow[] = (nav.data?.rows ?? []).map(row => ({ ...row, value: row.unit_nav ?? row.net_asset_value ?? row.nav ?? row.value }))
  const navRows: ResearchRow[] = shareClasses.size
    ? (shareClass ? rawNavRows.filter(row => String(row.source_share_class || '') === shareClass) : [])
    : rawNavRows
  const linkedNav = navRows.filter(row => !!row.nav_canonical_symbol).at(-1)
  const navEvidence = linkedNav?.nav_registration_evidence as ResearchRow | undefined
  const navEvidenceUrl = String(navEvidence?.evidence_url ?? '')
  const holdingPeriods = [...new Set((extra.data?.rows ?? []).map(row => String(row.period_end || '')).filter(Boolean))].sort().reverse()
  const holdingPeriod = params.get('report_period') || holdingPeriods[0] || ''
  const holdingRows = (extra.data?.rows ?? []).filter(row => String(row.period_end || '') === holdingPeriod)
  const holdingSummary = ((extra.data?.summary.by_period || {}) as Record<string, ResearchRow>)[holdingPeriod] || {}
  const activeObservation = view === 'nav'
    ? (showEarnings ? earnings : nav)
    : view === 'profile'
      ? profile
      : view === 'managers'
        ? managers
        : view === 'dividends'
          ? dividends
          : extra
  const activeRows: ResearchRow[] = view === 'nav'
    ? (showEarnings ? earningsRows : navRows)
    : view === 'profile'
      ? (profile.data?.rows ?? [])
      : view === 'managers'
        ? (managers.data?.rows ?? [])
        : view === 'dividends'
          ? (dividends.data?.rows ?? [])
          : view === 'holdings'
            ? holdingRows
            : (extra.data?.rows ?? [])
  const activeError = activeObservation.error
  const activeLoading = activeObservation.isLoading
  const activeReason = activeObservation.data?.reason || (view === 'nav' && !showEarnings ? performance.data?.reason : undefined)
  const activeLatest = activeRows.at(-1)
  const activeDataset = extraDataset
  const activeSource = ['holdings', 'assets', 'filings'].includes(view)
    ? extra.data?.source
    : view === 'nav'
      ? navSource
      : view === 'managers'
        ? managers.data?.source
        : profile.data?.source
  const activeSourceLabel = fundSourceLabel(sourceStatus.data?.sources, activeSource)
  const activeLatestDate = String(activeLatest?.date ?? activeLatest?.announcement_date ?? activeLatest?.ex_date ?? activeLatest?.period_end ?? '')
  const activeFrequency = formatFundFrequency(activeLatest?.frequency)
  const activeGeneration = activeObservation.data?.generation
  const coverageRow = activeSource
    ? coverage.data?.datasets.find(item => item.dataset === activeDataset && item.source === activeSource)
    : undefined
  const currentSource = sourceStatus.data?.sources.find(item => item.name === String(activeSource || ''))
  const sourceIssues = currentSource?.issues?.filter(issue => issue.status === 'open' && (!issue.symbol || issue.symbol === symbol)) || []
  const managerAsOf = String(managers.data?.summary.as_of || defaults.end)
  const shareLabel = shareClass
    ? shareClasses.get(shareClass) || shareClass
    : shareClasses.size
      ? '未选择'
      : showEarnings
        ? '货币基金份额收益口径'
        : '未披露份额类别'
  const shareRequired = view === 'nav' && shareClasses.size > 0 && !shareClass
  const syncDisabled = chooseNavSource || sync.isPending || ['queued', 'running'].includes(syncJob.data?.job.status || '')
  const contextSource = ['holdings', 'assets', 'filings'].includes(view)
    ? extra.data?.source || 'eastmoney'
    : view === 'nav'
      ? navSource
      : view === 'managers'
        ? managers.data?.source || ''
        : profile.data?.source || 'tushare'
  const contextFilters: Record<string, string | number | boolean> = {
    category, operation, investment, invest_type: investType, view,
    period_end: view === 'holdings' ? holdingPeriod : '',
    benchmark_symbol: benchmark, manager_as_of: managerAsOf, source: contextSource,
    share_class: shareClass, share_class_label: shareLabel,
    ...(view === 'nav' && shareClass ? { source_share_class: shareClass } : {}),
  }
  const contextReady = Boolean(liveResearchContext
    && liveResearchContext.route === location.pathname
    && liveResearchContext.page_id === 'asset.fund.research'
    && liveResearchContext.symbol === symbol
    && liveResearchContext.dataset === activeDataset
    && liveResearchContext.start_date === start
    && liveResearchContext.end_date === end
    && liveResearchContext.report_period === (view === 'holdings' ? holdingPeriod : '')
    && Object.entries(contextFilters).every(([key, value]) => liveResearchContext.filters?.[key] === value))
  const activeQueryIssue: FundQueryIssue = { title: VIEW_LABELS[view] || '当前视图', error: activeError, retry: () => { void activeObservation.refetch() } }
  const sourceIssue: FundQueryIssue = { title: '来源状态', error: sourceStatus.error, retry: () => { void sourceStatus.refetch() } }
  const coverageIssue: FundQueryIssue = { title: '覆盖状态', error: coverage.error, retry: () => { void coverage.refetch() } }
  const fundQueryErrors = [activeQueryIssue, sourceIssue, coverageIssue]
  const sourcePrompt = `检查当前视图 ${view}、份额类别 ${shareLabel} 的数据集 ${activeDataset}、来源 ${activeSourceLabel}、最新发布日期 ${activeLatestDate || '未返回'}、当前已发布覆盖 ${coverageRow?.rows ?? '未返回'}、generation ${activeGeneration ?? '未返回'} 与已登记问题 ${sourceIssues.length}，说明缺口和补数入口；只用当前页面同源数据。`
  const benchmarkUnavailableReason = !compareNav
    ? showEarnings
      ? '货币基金收益口径没有可比较的净值证据，问题暂不可发送。'
      : '当前没有可比较的净值证据，问题暂不可发送。'
    : performance.isLoading
      ? '参考指数比较仍在读取，问题暂不可发送。'
      : performance.error
        ? '参考指数比较查询失败，重试后再发送问题。'
        : performance.data?.reason
          ? `参考指数比较暂不可用：${performance.data.reason}`
          : !performance.data?.series?.length
            ? '当前没有可比较的共同有效观察日，问题暂不可发送。'
            : undefined
  const benchmarkStatusEnabled = view === 'nav' && compareNav
  const questions: FundQuestion[] = [
    ...(view === 'nav' ? [
      {
        id: 'nav-range',
        title: '净值区间如何变化',
        prompt: `仅使用当前基金 ${symbol}、份额类别 ${shareLabel}、区间 ${start} 至 ${end} 的已发布净值与复权口径，说明区间变化、最大回撤、最新净值日和来源；货币基金使用收益口径，不套用净值复权；缺复权值的日期单独列出。`,
        disabledReason: shareRequired
          ? '请选择已披露份额后再发送净值问题。'
          : !activeRows.length
            ? '当前区间没有已发布净值或收益，问题暂不可发送。'
            : undefined,
      },
      {
        id: 'nav-benchmark',
        title: '与参考指数如何比较',
        prompt: `仅使用当前基金 ${symbol}、份额类别 ${shareLabel} 与参考指数 ${benchmark} 的共同有效观察日，说明双方区间变化与口径差异；参考指数不是产品正式业绩基准，分红与复权因子未匹配时不下超额结论。`,
        disabledReason: benchmarkUnavailableReason
          || (shareRequired
            ? '请选择已披露份额后再发送比较问题。'
            : !activeRows.length
              ? '当前区间没有共同有效观察日，问题暂不可发送。'
              : undefined),
      },
    ] : []),
    ...(view === 'managers' ? [{
      id: 'manager-current',
      title: '现任经理是谁',
      prompt: `仅使用当前基金 ${symbol}、份额类别 ${shareLabel} 的经理档案与观察日 ${managerAsOf}，说明现任经理任职起始与来源公告日；不把不同公司的同名经理合并。`,
      disabledReason: !activeRows.length ? '当前尚无已发布的经理任期，问题暂不可发送。' : undefined,
    }] : []),
    ...(view === 'holdings' ? [{
      id: 'holdings-latest',
      title: '最近披露持仓是什么',
      prompt: `仅使用当前基金 ${symbol}、份额类别 ${shareLabel} 的已披露持仓报告期 ${holdingPeriod || activeLatestDate || '未返回'} 与来源，说明披露口径和权重分母（占净值或占股票资产），不推断公告时点。`,
      disabledReason: !holdingPeriod ? '当前尚无已发布持仓报告期，问题暂不可发送。' : undefined,
    }] : []),
    ...(view === 'profile' ? [{
      id: 'profile-published',
      title: '当前档案有哪些已发布字段',
      prompt: `仅使用当前基金 ${symbol}、份额类别 ${shareLabel} 的已发布基金档案、最新发布日期 ${activeLatestDate || '未返回'}、来源 ${activeSourceLabel} 与数据版本 ${activeGeneration ?? '未返回'}，说明字段依据和缺口；只用当前页面同源数据。`,
      disabledReason: !activeRows.length ? '当前尚无已发布基金档案，问题暂不可发送。' : undefined,
    }] : []),
    ...(view === 'dividends' ? [{
      id: 'dividends-published',
      title: '当前区间有哪些已发布分红',
      prompt: `仅使用当前基金 ${symbol}、份额类别 ${shareLabel}、区间 ${start} 至 ${end} 的已发布分红记录，说明除息日、实施进度、来源与缺口；只用当前页面同源数据。`,
      disabledReason: !activeRows.length ? '当前区间尚无已发布分红，问题暂不可发送。' : undefined,
    }] : []),
    ...(view === 'assets' ? [{
      id: 'assets-published',
      title: '当前披露规模有哪些记录',
      prompt: `仅使用当前基金 ${symbol}、份额类别 ${shareLabel} 的已披露规模报告期、来源与缺口，说明净资产字段口径；只用当前页面同源数据。`,
      disabledReason: !activeRows.length ? '当前尚无已发布规模记录，问题暂不可发送。' : undefined,
    }] : []),
    ...(view === 'filings' ? [{
      id: 'filings-published',
      title: '当前区间有哪些已发布公告',
      prompt: `仅使用当前基金 ${symbol}、份额类别 ${shareLabel}、区间 ${start} 至 ${end} 的已发布公告，说明公告日、标题、原文入口与缺口；只用当前页面同源数据。`,
      disabledReason: !activeRows.length ? '当前区间尚无已发布公告，问题暂不可发送。' : undefined,
    }] : []),
    {
      id: 'source-gaps',
      title: '当前来源与缺口',
      prompt: sourcePrompt,
    },
  ]
  return <>
    <ResearchHeader title="公募基金" path={'资产研究 / 公募基金' + (symbol ? ' / ' + symbol : '')} context={{
      page_id: 'asset.fund.research', action_ids: [],
      domain: '资产研究', asset_type: 'fund', market: 'CN', symbol, start_date: start, end_date: end,
      dataset: extraDataset,
      report_period: view === 'holdings' ? holdingPeriod : '',
      filters: contextFilters,
    }} />
    <div className="pbcio-body space-y-5">
      <div className="pbcio-controls">
        <input aria-label="搜索公募基金或经理" className={inputClass} placeholder="基金代码、名称、经理或管理公司" value={q} onChange={event => update({ q: event.target.value, offset: '' })} />
        <label className="text-sm">分类 <select value={category} className={inputClass} onChange={event => update({ category: event.target.value, offset: '', symbol: '' })}>
          <option value="">全部</option>{(catalog.data?.categories ?? ['股票型', '混合型', '债券型', '货币市场型', 'FOF', 'REITs']).map(value => <option key={value}>{value}</option>)}
        </select></label>
        <label className="text-sm">投资方式（源报） <select aria-label="投资方式（源报）" className={inputClass} value={investType} onChange={event => update({ invest_type: event.target.value, offset: '', symbol: '', report_period: '' })}><option value="">全部</option>{(catalog.data?.investment_types ?? []).map(value => <option key={value}>{value}</option>)}</select></label>
        <label className="text-sm">运作类型 <select className={inputClass} value={operation} onChange={event => update({ operation: event.target.value, offset: '', symbol: '' })}><option value="">全部</option><option>ETF</option><option>LOF</option></select></label>
        <label className="text-sm">投资维度 <select className={inputClass} value={investment} onChange={event => update({ investment: event.target.value, offset: '', symbol: '' })}><option value="">全部</option><option>QDII</option></select></label>
      </div>
      <CatalogLayout selected={symbol} onClear={() => update({ symbol: '', view: '' })} catalog={<section className="min-w-0 space-y-3">
          <div className="text-xs text-secondary">已登记 {catalog.data?.total ?? 0} 项档案</div>
          <Notice error={catalog.error} loading={catalog.isLoading} empty={!catalog.isLoading && !catalog.data?.items.length ? '当前筛选没有匹配份额，可调整分类、经理或关键词。' : undefined} />
          {symbol ? <CatalogEntries rows={catalog.data?.items ?? []} symbol={symbol} onSelect={row => update({ symbol: String(row.symbol), report_period: '', share_class: '' })} /> : <div className="pbcio-directory-full"><Records rows={catalog.data?.items ?? []} columns={[['name', '名称'], ['symbol', '份额代码'], ['category', '细分类']]} onSelect={row => update({ symbol: String(row.symbol), report_period: '', share_class: '' })} /></div>}
          <div className="flex gap-2">
            <button type="button" className="text-sm text-accent disabled:opacity-40" disabled={!offset} onClick={() => update({ offset: String(Math.max(0, offset - 40)) })}>上一页</button>
            <button type="button" className="text-sm text-accent disabled:opacity-40" disabled={offset + 40 >= (catalog.data?.total ?? 0)} onClick={() => update({ offset: String(offset + 40) })}>下一页</button>
          </div>
        </section>}>
        <section className="min-w-0 space-y-4">
          {!symbol ? <Notice empty="选择基金份额，查看分类、基金经理、产品档案和净值。" /> : <>
            <h2 className="text-lg font-semibold">{String(latest?.name ?? known?.name ?? symbol)}</h2>
            <div className="text-sm text-secondary">现任基金经理 {managerNames || (managers.data?.reason ? '读取来源待选择' : '任职记录待核实')}</div>
            {managers.data?.reason && <p className="text-xs text-secondary">{managers.data.reason}</p>}
            <Tabs value={view} choices={[['profile', '基金档案'], ['nav', showEarnings ? '净值与收益' : '净值'], ['managers', '基金经理'], ['dividends', '分红'], ['holdings', '披露持仓'], ['assets', '披露规模'], ['filings', '基金公告']]} onChange={value => update({ view: value })} />
            <FundConclusion
              view={view}
              rows={activeRows}
              reason={activeReason}
              loading={activeLoading}
              error={activeError}
              retry={() => { void activeObservation.refetch() }}
              shareLabel={shareLabel}
              shareRequired={shareRequired}
              holdingPeriod={holdingPeriod}
              managerAsOf={managerAsOf}
              emptyText={
                view === 'nav'
                  ? '所选区间没有已发布净值或收益。'
                  : view === 'managers'
                    ? '当前尚无已发布的经理任期。'
                    : view === 'dividends'
                      ? '所选区间没有已发布分红。'
                      : view === 'holdings'
                        ? '当前尚无已发布持仓报告。'
                        : view === 'assets'
                          ? '当前尚无已发布规模记录。'
                          : view === 'filings'
                            ? '所选区间没有已发布公告。'
                            : '当前尚无已发布基金档案。'
              }
              onSync={() => sync.mutate()}
              syncDisabled={syncDisabled}
              benchmark={benchmark}
            />
            <div className="flex flex-wrap items-center gap-3 text-xs text-secondary">
              <Button disabled={syncDisabled} onClick={() => sync.mutate()}>同步当前资料</Button>
              {chooseNavSource && <Link className="text-accent underline" to={'/research/sources?' + new URLSearchParams({ dataset: 'fund_nav', symbol })}>选择净值来源</Link>}
              {view === 'nav' && nav.data?.source && <Link className="text-accent underline" to={'/research/sources?' + new URLSearchParams({ source: nav.data.source, dataset: 'fund_nav', symbol })}>管理净值来源</Link>}
              {view === 'filings' && <Link className="text-accent underline" to={'/research/sources?' + new URLSearchParams({ source: 'csrc_eid', dataset: 'fund_filings', symbol, start_date: start, end_date: end })}>管理证监会公告来源</Link>}
              {(view === 'profile' || view === 'managers') && <Link className="text-accent underline" to={'/research/sources?' + new URLSearchParams({ source: 'csrc_eid', dataset: extraDataset, symbol })}>从官方概要补资料</Link>}
              {syncJob.data && <span role="status">任务 {syncJob.data.job.status}{syncJob.data.job.error ? ' · ' + syncJob.data.job.error : ''}</span>}
            </div>
            <Notice error={profile.error ?? managers.error} loading={profile.isLoading} />
            {view === 'profile' && latest?.source === 'csrc_eid' && <p className="text-xs text-secondary">
              概要送出日 {displayValue(latest.announcement_date)} · 原文基金类型 {displayValue(latest.fund_type)}
              {typeof latest.source_fund_subtype === 'string' && ' · 原文细分 ' + latest.source_fund_subtype}
              {typeof latest.source_url === 'string' && <> · <a href={latest.source_url} target="_blank" rel="noreferrer" className="text-accent underline">查看原概要</a></>}
            </p>}
            {view === 'profile' && <><dl className="pbcio-profile-grid">{fields.filter(field => !['基金名称', '来源'].includes(field.label)).map(field => <div key={field.label} className={field.label === '业绩比较基准' ? 'pbcio-profile-wide' : ''}><dt>{field.label}</dt><dd>{field.label === '登记市场（E场内/O场外）' ? ({ E: '场内登记（E）', O: '场外登记（O）' } as Record<string, string>)[String(field.value)] || displayValue(field.value) : displayValue(field.value)}</dd></div>)}</dl><p className="text-xs text-secondary">档案来源 {String(profile.data?.source || known?.source || '待发布')}{fineClass?.classification_provider ? ' · 分类来源 ' + String(fineClass.classification_provider) : ''}</p></>}
            {view === 'profile' && (sameCode.data?.items.filter(row => row.symbol !== symbol).length || 0) > 0 && <section className="space-y-2"><h3 className="text-sm font-medium">同码其他登记档案</h3><p className="text-xs text-secondary">按相同六位代码列出档案。只有登记关系已核实的同一份额才共用净值，核验范围在净值页查看。</p><Records rows={sameCode.data?.items.filter(row => row.symbol !== symbol) ?? []} columns={[['name', '名称'], ['symbol', '登记代码'], ['fund_market', '登记市场']]} onSelect={row => update({ symbol: String(row.symbol), report_period: '', share_class: '' })} /></section>}
            {view === 'managers' && <>
              <h3 className="text-sm font-medium">现任经理与任期</h3>
              {!!managers.data?.summary.as_of && <p className="text-xs text-secondary">观察日 {String(managers.data.summary.as_of)}{managers.data.source ? ' · 来源 ' + managers.data.source : ''}</p>}
              {otherManagers.some(row => row.verification_pending_date) && <p className="text-xs text-secondary">部分经理变更尚待核实，原名单暂列在下方。可在基金公告查看变更原文。</p>}
              <Records rows={currentManagers} columns={managerColumns} renderers={managerDates} />
              <ManagerProfiles rows={currentManagers} />
              <details className="space-y-3 rounded-lg border border-border p-3"><summary className="cursor-pointer text-sm font-medium">历任经理与任期（{historicalManagers.length} 条）</summary><Records rows={historicalManagers} columns={managerColumns} renderers={managerDates} /><ManagerProfiles rows={historicalManagers} /></details>
              {otherManagers.length > 0 && <details className="space-y-3 rounded-lg border border-border p-3">
                <summary className="cursor-pointer text-sm font-medium">待核实或未生效的任期（{otherManagers.length} 条）</summary>
                <Records rows={otherManagers} columns={[...managerColumns, ['appointment_state', '任期状态']]}
                  renderers={{ ...managerDates, appointment_state: row => row.appointment_state === 'upcoming' ? '未生效' : '待核实' }} />
              </details>}
            </>}
            {view === 'nav' && <>
              <DateRange start={start} end={end} onChange={update} />
              {showEarnings && <section className="space-y-3 border-b border-border pb-4" aria-label="货币基金收益">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold">货币基金收益</h3>
                  <Link className="text-xs text-accent underline" to={'/research/sources?' + new URLSearchParams({ source: navSource, dataset: 'fund_money_yield', symbol })}>管理收益来源</Link>
                </div>
                {shareClasses.size > 1 && <label className="flex flex-wrap items-center gap-2 text-sm">披露份额
                  <select value={shareClass} className={inputClass} onChange={event => update({ share_class: event.target.value })}>
                    <option value="">选择份额</option>
                    {[...shareClasses].map(([key, name]) => <option key={key} value={key}>{name}</option>)}
                  </select>
                </label>}
                {shareClasses.size === 1 && <p className="text-xs text-secondary">披露份额 {shareClasses.get(shareClass)}</p>}
                <Notice error={earnings.error} loading={earnings.isLoading} empty={!earnings.isLoading && !earningsRows.length
                  ? earnings.data?.reason || (shareClasses.size > 1 ? '请选择要查看收益的披露份额。' : '所选区间暂无已发布收益。') : undefined} />
                {earningsRows.length > 0 && <>
                  <div className="grid min-w-0 gap-4 xl:grid-cols-2">
                    <div className="min-w-0"><h4 className="mb-2 text-xs text-secondary">七日年化收益率</h4>
                      <LineChart rows={earningsRows.filter(row => typeof row.seven_day_annualized_yield === 'number').map(row => ({ ...row, value: Number(row.seven_day_annualized_yield) * 100 }))} scope={symbol + '-annualized-yield'} unit="%" /></div>
                    <div className="min-w-0"><h4 className="mb-2 text-xs text-secondary">{incomeHeading}</h4>
                      <LineChart rows={earningsRows.filter(row => typeof row.income_per_10000 === 'number')} field="income_per_10000" scope={symbol + '-income-per-10000'} unit="披露币种／万份" /></div>
                  </div>
                  <Records rows={earningsRows.slice(-20).reverse()} columns={[
                    ['date', '估值日'], ['income_per_10000', convertedIncome ? '折算每万份收益' : '每万份收益'],
                    ...(convertedIncome ? [['source_income_amount', '原披露收益']] as const : []),
                    ['seven_day_annualized_yield', '七日年化（%）'], ['currency', '币种'], ['source_url', '披露'],
                  ]} renderers={{
                    seven_day_annualized_yield: row => typeof row.seven_day_annualized_yield === 'number' ? (row.seven_day_annualized_yield * 100).toFixed(3) : '—',
                    source_income_amount: row => typeof row.source_income_amount === 'number' && typeof row.source_income_shares === 'number'
                      ? `${row.source_income_amount}／${row.source_income_shares.toLocaleString('zh-CN')}份` : '—',
                    currency: row => String(row.currency || '未披露'),
                    source_url: row => typeof row.source_url === 'string' && /^https?:\/\//.test(row.source_url)
                      ? <a className="text-accent underline" href={row.source_url} target="_blank" rel="noreferrer">基金原披露</a> : '—',
                  }} />
                </>}
              </section>}
              {showEarnings && <h3 className="text-sm font-semibold">基金份额净值</h3>}
              <Notice error={nav.error} loading={nav.isLoading} empty={!nav.isLoading && !navRows.length ? nav.data?.reason || '该份额和区间尚无已发布净值。' : undefined} />
              {linkedNav && <p className="text-xs text-secondary">
                {symbol} 与 {String(linkedNav.nav_canonical_symbol)} 共用已核验的份额净值。当前区间共 {String(nav.data?.summary.nav_registration_dates ?? '—')} 个估值日。
                {/^https?:\/\//.test(navEvidenceUrl) && <a href={navEvidenceUrl} target="_blank" rel="noreferrer" className="ml-1 text-accent underline">登记核验证据</a>}
              </p>}
              {Number(nav.data?.summary.nav_registration_conflicts ?? 0) > 0 && <p role="status" className="text-xs text-secondary">
                {String(nav.data?.summary.nav_registration_conflicts)} 个估值日的登记净值有差异，当前显示原已发布记录。
              </p>}
              {compareNav && <>
              <LineChart rows={navRows} scope={symbol + '-nav'} unit="基金份额净值（按披露币种）" />
              <label className="text-sm">比较参考指数 <select className={inputClass} value={benchmark} onChange={event => update({ benchmark: event.target.value })}><option value="000300.SH">沪深300</option><option value="000905.SH">中证500</option><option value="000852.SH">中证1000</option><option value="000001.SH">上证综指</option></select></label>
              <Notice error={performance.error} loading={performance.isLoading} empty={performance.data?.reason} />
              {performance.data?.fund_summary && <Metrics items={[
                { label: '复权净值区间变化', value: signedNumber(typeof performance.data.fund_summary.change_ratio === 'number' ? performance.data.fund_summary.change_ratio * 100 : null) + '%', note: '来源复权单位净值' },
                { label: '区间最大回撤', value: formatNumber(typeof performance.data.fund_summary.max_drawdown_ratio === 'number' ? performance.data.fund_summary.max_drawdown_ratio * 100 : null) + '%', note: '按共同有效观察日' },
                { label: '参考指数区间变化', value: signedNumber(typeof performance.data.benchmark_summary?.change_ratio === 'number' ? performance.data.benchmark_summary.change_ratio * 100 : null) + '%', note: '参考价格变化，非产品正式业绩基准' },
              ]} />}
              {performance.data && <><ComparisonChart series={performance.data.series} scope={symbol + benchmark + '-comparison'} /><p className="text-xs text-secondary">{performance.data.basis} · 产品正式业绩基准见基金档案。{performance.data.missing_adjusted_nav ? ' 缺复权值 ' + performance.data.missing_adjusted_nav + ' 日。' : ''}</p></>}
              {performance.data?.comparison_note && <p className="text-xs text-secondary">{performance.data.comparison_note}</p>}
              <p className="text-xs text-secondary">累计净值为原始披露字段。此图展示单位净值，收益比较需匹配分红及复权因子。</p>
              {nav.data?.source === 'csrc_eid' && <p className="text-xs text-secondary">披露币种和公告日期为空时保留空值。 <a href="http://eid.csrc.gov.cn/fund/disclose/index.html" target="_blank" rel="noreferrer" className="text-accent underline">查看基金电子披露原站</a></p>}
              <Records rows={navRows.slice(-20).reverse().map(row => ({ ...row, source: row.publication_source || row.source }))} columns={[
                ['date', '净值日'], ['unit_nav', '单位净值'],
                ...((navRows.some(row => row.adj_nav != null) ? [['adj_nav', '复权净值']] : []) as [string, string][]),
                ['accum_nav', '累计净值'], ['announcement_date', '公告日'], ['currency', '币种'], ['source', '来源'],
              ]} />
              </>}
            </>}
            {view === 'dividends' && <><Notice error={dividends.error} loading={dividends.isLoading} />
              <p className="text-xs text-secondary">金额按源披露的每份单位，未报告原币时保留空值，不默认换成人民币。</p>
              <Records rows={[...(dividends.data?.rows ?? [])].sort((a, b) => String(b.ex_date).localeCompare(String(a.ex_date)))} columns={[['announcement_date', '公告日'], ['ex_date', '除息日'], ['cash_per_share', '源每份分红'], ['cash_currency', '原币'], ['distribution_status', '实施进度'], ['pay_date', '派息日']]} /></>}
            {['holdings', 'assets', 'filings'].includes(view) && <>
              {view === 'filings' && <DateRange start={start} end={end} onChange={update} />}
              <Notice error={extra.error} loading={extra.isLoading} empty={!extra.isLoading && !extra.data?.rows.length ?
                (extra.data?.reason || (view === 'filings' ? '所选区间还没有已同步的公告。证监会按基金主代码索引原文。' : '当前份额资料尚未发布，可同步当前资料。')) : undefined} />
              {view === 'holdings' && <>
                <div className="pbcio-controls"><label>披露报告期 <select aria-label="披露报告期" className={inputClass} value={holdingPeriod} onChange={event => update({ report_period: event.target.value })}>{holdingPeriods.map(period => <option key={period}>{period}</option>)}</select></label></div>
                <Metrics items={[
                  { label: '已披露证券', value: (Number(holdingSummary.count ?? holdingRows.length) || 0) > 0 ? String(holdingSummary.count ?? holdingRows.length) + ' 项' : '—', note: holdingPeriod },
                  ...(typeof holdingSummary.nav_weight_sum === 'number' ? [{ label: '披露权重合计／净值', value: formatNumber(holdingSummary.nav_weight_sum * 100) + '%', note: '仅合计已披露、分母为基金净值的记录' }] : []),
                  ...(typeof holdingSummary.stock_assets_weight_sum === 'number' ? [{ label: '披露权重合计／股票资产', value: formatNumber(holdingSummary.stock_assets_weight_sum * 100) + '%', note: '与净值分母分别列示' }] : []),
                ]} />
                <p className="text-xs text-secondary">按所选报告期列示公开股票持仓；东方财富为公开十大股票，不代表完整组合，不合并不同分母。</p>
                <Records rows={[...holdingRows].sort((a, b) => Number(b.weight_nav_ratio || b.weight_stock_assets_ratio || 0) - Number(a.weight_nav_ratio || a.weight_stock_assets_ratio || 0)).map(row => ({ ...row, weight_pct: typeof row.weight_nav_ratio === 'number' ? (row.weight_nav_ratio * 100).toFixed(2) + '%' : typeof row.weight_stock_assets_ratio === 'number' ? (row.weight_stock_assets_ratio * 100).toFixed(2) + '%' : '—', weight_basis: typeof row.weight_nav_ratio === 'number' ? '占净值' : typeof row.weight_stock_assets_ratio === 'number' ? '占股票资产' : '未核' }))} columns={[['holding_name', '证券'], ['holding_code', '代码'], ['weight_pct', '披露权重'], ['weight_basis', '分母'], ['holding_shares', '股数'], ['market_value', '市值（元）']]} />
              </>}
              {view === 'assets' && <Records rows={extra.data?.rows ?? []} columns={[['period_end', '报告期'], ['net_asset', '披露净资产（元）'], ['currency', '币种'], ['source_url', '来源']]} />}
              {view === 'filings' && <><p className="text-xs text-secondary">{extra.data?.source === 'csrc_eid' ? '公告日期为原文送出日。份额代码和任职日期以各公告原文为准。' : '现任和历任经理可在任职表查阅。'}</p><Records rows={[...(extra.data?.rows ?? [])].sort((a, b) => String(b.announcement_date).localeCompare(String(a.announcement_date)))} columns={[['announcement_date', '公告日'], ['title', '公告'], ['source_url', '原文']]} /></>}
            </>}
            <FundSourceCoverage
              dataset={activeDataset}
              source={activeSource}
              sourceLabel={activeSourceLabel}
              latestDate={activeLatestDate}
              frequency={activeFrequency}
              generation={activeGeneration}
              coverage={coverageRow}
              issues={sourceIssues}
              errors={fundQueryErrors}
              loading={activeLoading || sourceStatus.isLoading || coverage.isLoading}
              empty={!activeLoading && !activeError && !activeRows.length ? activeReason || '当前区间没有已发布记录。' : undefined}
              symbol={symbol}
              start={start}
              end={end}
            />
            <FundPageAi
              questions={questions}
              contextReady={contextReady}
              loading={activeLoading}
              error={activeError}
              sourceLoading={sourceStatus.isLoading || coverage.isLoading}
              sourceError={sourceStatus.error || coverage.error}
              benchmarkError={benchmarkStatusEnabled ? performance.error : undefined}
              benchmarkRetry={benchmarkStatusEnabled ? () => { void performance.refetch() } : undefined}
            />
          </>}
        </section>
      </CatalogLayout>
    </div>
  </>
}

function ManagerProfiles({ rows }: { rows: ResearchRow[] }) {
  const profiles = [...new Map(rows.map(row => [String(row.name) + String(row.resume), row])).values()]
  return <>{profiles.map((row, index) => <div key={index} className="space-y-1 text-sm"><h3 className="font-medium">{displayValue(row.name)}</h3><p className="text-secondary">{displayValue(row.resume)}</p></div>)}</>
}
