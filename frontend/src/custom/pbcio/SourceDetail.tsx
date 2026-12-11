import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import type { NativeDataSourceProbe } from '@/extensions/types'
import { api, type ManagedDataSourceItem, type PluginDataSourceItem } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { ResearchJob } from '@/lib/pbcioTypes'
import { Button, inputClass, initialDates, Notice, Records, actionError, usePageContext } from './ui'
import { SourceRouting } from './SourceManagement'
import { FundNavReceipt } from './FundNavReceipt'
import { KlineBatchReceipt } from './KlineBatchReceipt'

const STATUS: Record<string, string> = {
  queued: '等待同步',
  running: '正在同步',
  succeeded: '完成',
  dispatched: '正在分批同步',
  partial: '部分完成',
  failed: '失败',
  skipped: '已跳过',
  stale: '数据陈旧',
  missing: '缺失',
  cancelled: '已取消',
  not_synced: '未同步',
  not_enabled: '未启用',
  not_configured: '未配置',
  not_tested: '未试拉',
  permission_failed: '权限失败',
  upstream_failed: '上游失败',
  projection_error: '投影失败',
}
const STORAGE: Record<string, string> = { tsp: '已保存', keychain: '已使用系统钥匙串', environment: '已使用环境变量', legacy_config: '已保存于旧配置', missing: '保存的信息缺失，请重新填写', unset: '未配置' }
const PRIMARY = new Set(['token', 'api_key', 'api_secret', 'username', 'password', 'sdk_path', 'python_executable', 'credential_file', 'http_api', 'refresh_token', 'mcp_config_path', 'user_agent', 'official_h10_gap_fill', 'refresh_fund_catalog', 'bulk_archive_dir'])
const IFIND_MCP_FIELDS = new Set(['mcp_config_path', 'mcp_url', 'server', 'server_mapping', 'authorization', 'authorization_env', 'authorization_keychain_service', 'authorization_keychain_account'])
const IFIND_HTTP_FIELDS = new Set(['refresh_token', 'refresh_token_env'])
const frequency = (minutes: number) => minutes % 1440 === 0 ? (minutes === 1440 ? '每天' : `每 ${minutes / 1440} 天`) : minutes % 60 === 0 ? (minutes === 60 ? '每小时' : `每 ${minutes / 60} 小时`) : `每 ${minutes} 分钟`

type ReturnLink = { to: string; label: string; note: string }

function indexResearchReturn(search: URLSearchParams): ReturnLink | null {
  const explicitIndexReturn = search.get('return_to') === 'index-analysis'
  if (!explicitIndexReturn && search.get('dataset') !== 'index_valuation') return null
  const symbol = search.get('symbol') || ''
  const market = search.get('market') || (symbol.endsWith('.HK') ? 'HK' : symbol.endsWith('.US') ? 'US' : 'CN')
  const category = search.get('category') || ''
  const params = new URLSearchParams({ market })
  if (category) params.set('category', category)
  if (symbol) params.set('symbol', symbol)
  return {
    to: '/research/indices?' + params,
    label: symbol ? '返回当前指数' : '返回指数覆盖地图',
    note: explicitIndexReturn
      ? '同步完成后返回，当前指数分析会重新读取最新发布结果。'
      : '同步完成后返回，覆盖地图会重新读取最新发布结果。',
  }
}

function syncInProgress(job: ResearchJob): boolean {
  return job.status === 'queued' || job.status === 'running' || (job.child_progress?.active ?? 0) > 0
}

const detailPath = (id: string) => '/research/tasks?job=' + encodeURIComponent(id)

function sourceContextPageId(pathname: string): string {
  return pathname.startsWith('/settings') ? 'settings.workspace' : 'data.sources'
}

function publisherCoverage(metadata: unknown) {
  const scope = metadata as Record<string, unknown> | undefined
  if (scope?.coverage_scope !== 'publisher_observations') return ''
  const observed = typeof scope.observed_start === 'string' && typeof scope.observed_end === 'string' &&
    typeof scope.observed_days === 'number'
    ? `源方观察日 ${scope.observed_start} 至 ${scope.observed_end}，共 ${scope.observed_days} 日`
    : ''
  const unavailable = Array.isArray(scope.unavailable_years) ? scope.unavailable_years.filter(Number.isInteger) : []
  return [observed, unavailable.length > 0 ? `未取得年度文件 ${unavailable.join('、')}` : ''].filter(Boolean).join(' · ')
}

function SourceReceipts({ source }: { source: ManagedDataSourceItem }) {
  const rows = source.datasets.map(dataset => {
    const health = source.health?.[dataset] ?? {}
    const symbol = String(health.requested_symbol || '')
    const label = source.dataset_choices?.[dataset]?.find(choice => choice.symbol === symbol)?.label || symbol
    const requestedDates = health.requested_date || [health.requested_start_date, health.requested_end_date].filter(Boolean).join(' 至 ')
    return {
      dataset: source.dataset_labels?.[dataset] || dataset,
      scope: [label, requestedDates && '同步区间 ' + requestedDates].filter(Boolean).join(' · '),
      coverage: publisherCoverage(health),
      status: health.display_status
        ? STATUS[String(health.display_status)] || String(health.display_status)
        : health.status
          ? STATUS[String(health.status)] || String(health.status)
          : '尚未同步',
      rows_received: health.rows_received, checked_at: health.checked_at, error: health.error, job_id: health.job_id,
    }
  })
  return <section className="space-y-3"><h3 className="text-sm font-medium">最近同步结果</h3>
    <Records rows={rows} columns={[["dataset", "数据内容"], ["status", "结果"], ["rows_received", "接收条数"], ["checked_at", "同步时间"], ["error", "任务详情"]]}
      renderers={{
        dataset: row => <><span>{String(row.dataset)}</span>
          {row.scope ? <span className="block pt-1 text-xs text-secondary">{String(row.scope)}</span> : null}
          {row.coverage ? <span className="block pt-1 text-xs text-secondary">{String(row.coverage)}</span> : null}
        </>,
        error: row => <div className="space-y-1">
          {row.error ? <p className="break-words text-danger">{String(row.error)}</p> : null}
          {row.job_id ? <Link className="whitespace-nowrap text-accent underline" to={detailPath(String(row.job_id))}>查看任务</Link> : null}
          {!row.job_id && !row.error ? '—' : null}
        </div>,
      }} />
  </section>
}

function probeContext(probe?: NativeDataSourceProbe): Record<string, string | number> {
  return probe ? { test_dataset: probe.dataset, test_status: probe.status, test_sample_rows: probe.rows, tested_at: probe.testedAt } : {}
}

export function NativeResearchSourceDetail({ plugin, refresh, nativeProbe }: {
  plugin: PluginDataSourceItem; refresh: () => void; nativeProbe?: NativeDataSourceProbe
}) {
  const location = useLocation()
  const result = useQuery({ queryKey: QK.dataSources, queryFn: api.dataSources, enabled: plugin.name === 'fuyao' })
  const source = result.data?.managed?.find(item => item.native_plugin === plugin.name)
  usePageContext({ page: `数据源设置 / ${plugin.display_name}`,
    page_id: sourceContextPageId(location.pathname), action_ids: [],
    domain: '数据管理', dataset: 'sources',
    filters: { source: plugin.name, ...probeContext(nativeProbe) } },
  !source && plugin.origin !== 'external', 101)
  return source ? <SourceDetail source={source} refresh={refresh} nativeAvailable={plugin.available} nativeProbe={nativeProbe} /> : null
}

export function SourceDetail({ source, refresh, nativeAvailable, nativeProbe }: {
  source: ManagedDataSourceItem; refresh: () => void; nativeAvailable?: boolean; nativeProbe?: NativeDataSourceProbe
}) {
  const qc = useQueryClient()
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const [config, setConfig] = useState<Record<string, unknown>>(() => ({ ...Object.fromEntries(source.config_fields.map(field => [field.name, field.default ?? ''])), ...source.config }))
  const [enabled, setEnabled] = useState(source.enabled)
  const embedded = nativeAvailable !== undefined
  const returnLink = indexResearchReturn(params)
  useEffect(() => setEnabled(source.enabled), [source.enabled])
  const showUsage = params.get('source_view') === 'routing' || params.get('use_source') === '1'
  const setShowUsage = (open: boolean) => {
    const next = new URLSearchParams(params)
    next.delete('use_source')
    if (open) next.set('source_view', 'routing')
    else next.delete('source_view')
    setParams(next, { replace: true })
  }
  const useIfindHttp = source.source_name === 'ifind' && config.http_api === true
  const fields = source.source_name !== 'ifind' ? source.config_fields : source.config_fields.filter(
    field => !(useIfindHttp ? IFIND_MCP_FIELDS : IFIND_HTTP_FIELDS).has(field.name),
  )
  const update = () => { refresh(); qc.invalidateQueries({ queryKey: QK.pbcioSources }) }
  usePageContext({ page: '数据源设置',
    page_id: sourceContextPageId(location.pathname), action_ids: [],
    domain: '数据管理', dataset: 'sources',
    filters: { source: source.source_name, ...probeContext(nativeProbe) } },
  true, 101 + source.datasets.length)
  const save = useMutation({ mutationFn: () => {
    const values = { ...config }
    for (const field of source.config_fields) if (field.default && typeof field.default === 'object' && typeof values[field.name] === 'string') values[field.name] = JSON.parse(values[field.name] as string)
    return api.pbcioSaveSource(source.source_name, values)
  }, onSuccess: () => { setConfig(previous => Object.fromEntries(Object.entries(previous).map(([key, value]) => [key, source.config_fields.some(field => field.name === key && field.secret) && value ? '********' : value]))); test.reset(); update() }, onError: actionError })
  const test = useMutation({ mutationFn: () => api.pbcioTestSource(source.source_name), onSuccess: update, onError: actionError })
  const toggleSource = useMutation({
    mutationFn: (active: boolean) => api.pbcioSaveSource(source.source_name, {}, active),
    onSuccess: (result, active) => { setEnabled(result.enabled ?? active); update() },
    onError: actionError,
  })
  const connection = test.data ?? source.connection_test
  const checkedDataset = typeof connection?.dataset === 'string' ? connection.dataset : ''
  const checkedLabel = checkedDataset === 'capabilities' ? '接口权限' : source.dataset_labels?.[checkedDataset]
  const sampleRows = typeof connection?.rows_received === 'number' ? connection.rows_received : null
  const renderField = (field: ManagedDataSourceItem['config_fields'][number]) => typeof field.default === 'boolean' && !field.secret
    ? <label key={field.name} className="flex min-w-0 items-center gap-2 text-sm">
        <input aria-label={field.label || field.name} type="checkbox" className="h-4 w-4 shrink-0" checked={config[field.name] === true || config[field.name] === 'true'}
          onChange={event => setConfig(previous => ({ ...previous, [field.name]: event.target.checked }))} />
        <span>{field.label || field.name}</span>
      </label>
    : <label key={field.name} className="flex min-w-0 flex-col gap-1 text-sm">{field.label || field.name}
        <input aria-label={field.label || field.name} type={field.secret ? 'password' : typeof field.default === 'number' ? 'number' : 'text'} autoComplete="off" className={inputClass}
          value={typeof config[field.name] === 'object' ? JSON.stringify(config[field.name]) : String(config[field.name] ?? '')}
          onChange={event => setConfig(previous => ({ ...previous, [field.name]: event.target.value }))} />
        {field.secret && source.credential_storage?.[field.name] && <span className="text-xs text-secondary">{STORAGE[source.credential_storage[field.name]]}</span>}
      </label>
  return <section className={embedded ? 'mt-5 space-y-5 border-t border-border pt-4' : 'space-y-5 rounded-card border border-border bg-surface p-5'} aria-label={source.display_name + '设置'}>
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0 flex-1"><h2 className="text-sm font-medium">{source.display_name}</h2><p className="mt-2 text-sm text-secondary">{source.description}</p></div>
      <div className="flex items-center gap-2">
        <span className="text-xs text-secondary" aria-live="polite">{enabled ? '已启用' : '已停用'}</span>
        <Button disabled={toggleSource.isPending || save.isPending || (!enabled && nativeAvailable === false)} onClick={() => toggleSource.mutate(!enabled)}>{(enabled ? '停用' : '启用') + (embedded ? '研究同步' : '')}</Button>
      </div>
    </div>
      {returnLink && <div className="flex flex-wrap items-center gap-2 rounded-btn border border-accent/20 bg-accent/5 px-3 py-2 text-xs">
        <Link to={returnLink.to} className="font-medium text-accent underline">{returnLink.label} ↗</Link>
        <span className="text-secondary">{returnLink.note}</span>
      </div>}
    {toggleSource.isSuccess && !enabled && <p className="text-xs text-secondary">该来源的自动更新已暂停，已同步的历史可以继续查询。</p>}
    {source.usage_note && <p className="text-xs leading-relaxed text-secondary">{source.usage_note}
      {source.terms_url && <a className="ml-2 text-accent underline" href={source.terms_url} target="_blank" rel="noreferrer">查看官方使用说明</a>}
    </p>}
    <section className="space-y-3">{!embedded && <><h3 className="text-sm font-medium">连接设置</h3>
      <div className="pbcio-form-grid">{fields.filter(field => PRIMARY.has(field.name)).map(renderField)}</div>
      {useIfindHttp && <p className="text-xs text-secondary">HTTP 目前支持日线。保存后会暂停这张卡片上需要 MCP 的更新计划。</p>}
      {source.source_name === 'csrc_eid' && <p className="text-xs text-secondary">证监会披露无需密钥。开启目录更新后，全市场批次先检查当日扶摇目录，按需使用原扶摇连接刷新。</p>}
      {source.source_name === 'sec' && <p className="text-xs text-secondary">填写文件夹可使用本地 submissions.zip 与 companyfacts.zip。首次证券匹配可在同一目录放入 company_tickers_exchange.json。<a href="https://www.sec.gov/search-filings/edgar-application-programming-interfaces#bulk-data" className="ml-2 text-accent underline" target="_blank" rel="noreferrer">SEC 官方批量文件</a></p>}
      {!fields.some(field => PRIMARY.has(field.name)) && <p className="text-sm text-secondary">该来源不需要密钥。</p>}
      {fields.some(field => !PRIMARY.has(field.name)) && <details className="rounded-btn border border-border/60 p-3"><summary className="cursor-pointer text-sm text-secondary">高级设置</summary><div className="mt-3 pbcio-form-grid">{fields.filter(field => !PRIMARY.has(field.name)).map(renderField)}</div></details>}</>}
      <div className="flex flex-wrap items-center gap-3">{!embedded && <Button onClick={() => save.mutate()} disabled={save.isPending || toggleSource.isPending}>保存配置</Button>}<Button onClick={() => test.mutate()} disabled={save.isPending || test.isPending || nativeAvailable === false}>{embedded ? '测试研究数据' : '测试连接'}</Button><Button onClick={() => setShowUsage(true)} disabled={!enabled || nativeAvailable === false}>套用</Button>{save.isSuccess && <span role="status" className="text-sm text-secondary">已保存</span>}</div>
      <Notice error={save.error ?? test.error ?? toggleSource.error} />
      {connection && <p role="status" className={'text-sm ' + (connection.status === 'failed' ? 'text-danger' : 'text-secondary')}>
        {String(connection.message || '')}
        {connection.transport === 'http' && ' · HTTP 接口'}
        {connection.transport === 'mcp' && ' · MCP 接口'}
        {connection.transport === 'archive' && ' · 本地归档'}
        {typeof connection.archive_latest_filing_date === 'string' && ` · 归档内最新样本申报 ${connection.archive_latest_filing_date}`}
        {checkedLabel && ` · 测试范围 ${checkedLabel}`}
        {sampleRows !== null && ` · 收到 ${sampleRows.toLocaleString('zh-CN')} 条样本`}
      </p>}
      <p className="text-xs text-secondary">测试连接只检查接口，不会写入行情或研究数据。</p>
    </section>
    <SourceSyncControls source={{ ...source, enabled: enabled && nativeAvailable !== false }} refresh={update} returnLink={returnLink} />
    {showUsage && <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"><section role="dialog" aria-modal="true" aria-label="套用数据源" className="max-h-[85vh] w-full max-w-3xl space-y-4 overflow-y-auto rounded-card border border-border bg-base p-5"><div className="flex items-center justify-between"><h2 className="font-medium">套用 {source.display_name}</h2><Button onClick={() => setShowUsage(false)}>关闭</Button></div><SourceRouting fixedSource={source.source_name} datasets={source.datasets} labels={source.dataset_labels} marketScope={!embedded} /></section></div>}
    <SourceReceipts source={source} />
  </section>
}

function SourceSyncControls({ source, refresh, returnLink }: { source: ManagedDataSourceItem; refresh: () => void; returnLink?: ReturnLink | null }) {
  const [search] = useSearchParams()
  const plans = source.update_plans ?? []
  const sourceState = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources, enabled: plans.length > 0 })
  const planCoverage = sourceState.data?.plan_coverage ?? {}
  const requestOf = (plan: Record<string, unknown>) => plan.request as { source: string; dataset: string; params: Record<string, unknown> }
  const datasets = source.datasets.filter(dataset => dataset !== 'capabilities')
  const syncPlans = plans.filter(plan => datasets.includes(requestOf(plan).dataset))
  const requestedDataset = search.get('dataset') || ''
  const explicitDataset = datasets.includes(requestedDataset) ? requestedDataset : ''
  const initialPlan = explicitDataset ? syncPlans.find(plan => requestOf(plan).dataset === explicitDataset) : syncPlans[0]
  const preferredDataset = datasets.find(dataset => source.dataset_choices?.[dataset]?.length)
  const defaultOperation = String(initialPlan?.id || explicitDataset || preferredDataset || datasets[0] || '')
  const [selectedOperation, setOperation] = useState(defaultOperation)
  const operation = datasets.includes(selectedOperation) || syncPlans.some(item => item.id === selectedOperation) ? selectedOperation : defaultOperation
  const plan = syncPlans.find(item => item.id === operation)
  const base = plan ? requestOf(plan) : { source: source.source_name, dataset: operation, params: {} }
  const choices = source.dataset_choices?.[base.dataset] ?? []
  const nativeDirectory = source.native_plugin && base.dataset === 'catalog'
  const bondValuation = base.dataset === 'bond_valuation'
  const bond = bondValuation || base.dataset === 'bond_profiles'
  const futures = base.dataset === 'futures_daily' || base.dataset === 'futures_contracts'
  const fundYield = base.dataset === 'fund_money_yield'
  const officialFund = source.source_name === 'csrc_eid' && (base.dataset === 'fund_nav' || fundYield)
  const officialFilings = source.source_name === 'csrc_eid' && base.dataset === 'fund_filings'
  const officialSummary = source.source_name === 'csrc_eid' && ['fund_profiles', 'fund_managers'].includes(base.dataset)
  const requestedSymbol = search.get('symbol') || String(base.params.symbol || '')
  const [useArchive, setUseArchive] = useState(Boolean(base.params.use_archived_filings && !requestedSymbol))
  const archiveSummary = officialSummary && useArchive
  const announcementRange = officialFilings || archiveSummary
  const requiresSymbol = bond || (officialSummary && !archiveSummary) || Boolean(source.native_plugin && !nativeDirectory)
  const codeLabel = officialFilings ? '基金主代码' : officialFund || officialSummary ? '基金份额代码' : futures ? '实际合约代码' : bond ? '债券代码' : '股票、基金或指标代码'
  const codePlaceholder = officialSummary ? '例如 110022.OF' : fundYield ? '例如 000198.OF，留空同步货币型基金' : officialFund || officialFilings ? '例如 110022.OF，留空同步全市场' : futures ? '例如 IF2612.CFX' : bond ? '输入带市场后缀的完整债券代码' : requiresSymbol ? '例如 000300.SH 或 110022.OF' : '留空使用默认范围'
  const [symbol, setSymbol] = useState(choices.length && !choices.some(choice => choice.symbol === requestedSymbol) ? choices[0].symbol : requestedSymbol)
  const [history, setHistory] = useState(false)
  const [pendingValuationOnly, setPendingValuationOnly] = useState(false)
  const dates = initialDates()
  const linkedDate = (key: string) => {
    const value = bondValuation || officialFilings ? search.get(key) || '' : ''
    return /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : ''
  }
  const recentNoticeStart = new Date(Date.now() - 4 * 86400000).toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' })
  const [start, setStart] = useState(String(linkedDate('start_date') || base.params.start_date || (announcementRange ? recentNoticeStart : dates.start)))
  const [end, setEnd] = useState(String(linkedDate('end_date') || base.params.end_date || dates.end))
  const [jobId, setJobId] = useState('')
  const refreshedJob = useRef('')
  const timed = ['daily', 'series', 'yield_curve', 'fund_nav', 'fund_money_yield', 'fund_dividends', 'futures_daily', 'adj_factor'].includes(base.dataset) || officialFilings
  const useDateRange = archiveSummary || bondValuation || (history && timed) || (officialFilings && !!linkedDate('start_date') && !!linkedDate('end_date'))
  const marketValuationHistory = officialFund && useDateRange && !symbol.trim()
  const excessiveValuationRange = marketValuationHistory && Date.parse(end) - Date.parse(start) >= 366 * 86400000
  const excessiveNoticeRange = (archiveSummary || (officialFilings && !symbol.trim())) && Date.parse(end) - Date.parse(start) > 30 * 86400000
  const sync = useMutation({ mutationFn: () => {
    const params = { ...base.params }
    if (symbol.trim() && !archiveSummary) { params.symbol = symbol.trim(); delete params.symbols; delete params.all_symbols; delete params.follow_routes; delete params.actual_equity_contracts }
    if (officialFund && symbol.trim()) { delete params.rolling_days; delete params.latest_business_days }
    if (officialSummary) {
      delete params.use_archived_filings
      delete params.rolling_days
      if (archiveSummary) {
        delete params.symbol
        params.use_archived_filings = true
      }
    }
    if (choices.length) {
      delete params.series_id
      if (source.source_name === 'chinabond') delete params.curve
      if (!symbol.trim()) delete params.symbol
    }
    if (useDateRange) { delete params.rolling_days; delete params.latest_business_days; delete params.date; params.start_date = start; params.end_date = end }
    if (marketValuationHistory && pendingValuationOnly) params.only_pending_valuation_dates = true
    return api.pbcioSync(source.source_name, base.dataset, params, marketValuationHistory ? 2 : Number(plan?.priority ?? 1))
  }, onSuccess: result => setJobId(result.job?.id || result.jobs?.[0]?.id || ''), onError: actionError })
  const job = useQuery({
    queryKey: ['source-sync-job', jobId], queryFn: () => api.pbcioJob(jobId), enabled: !!jobId,
    refetchInterval: ({ state }) => !state.data || syncInProgress(state.data.job) ? 1500 : false,
  })
  const receipt = job.data?.job
  const historyCoverage = publisherCoverage(receipt?.result?.metadata)
  const batchCount = sync.data?.jobs?.length ?? 0
  useEffect(() => {
    if (!receipt || syncInProgress(receipt) || refreshedJob.current === receipt.id) return
    // The server records source health before the job becomes terminal.
    refreshedJob.current = receipt.id
    refresh()
  }, [receipt, refresh])
  const toggle = useMutation({ mutationFn: async (id: unknown) => {
    const state = await api.pbcioSources()
    return api.pbcioSchedules(state.schedules.map(item => item.id === id ? { ...item, enabled: !item.enabled } : item))
  }, onSuccess: refresh, onError: actionError })
  const defaultScope = fundYield ? '按估值日同步目录可确认的货币基金份额' : officialFund ? '按估值日同步目录可确认的基金份额' : officialFilings ? '按公告送出日同步目录可确认的基金产品' : base.dataset === 'catalog' ? '该来源的标的名单' : '按所选数据的默认范围同步'
  const scope = archiveSummary ? '按公告送出日补录已归档的基金产品'
    : choices.find(choice => choice.symbol === symbol)?.label || symbol.trim() || (Array.isArray(base.params.symbols) ? base.params.symbols.join('、') : base.params.all_symbols ? '全部已登记标的' : defaultScope)
  const toggleHistory = (checked: boolean) => {
    if (checked && officialFund && !symbol.trim() && start === dates.start) {
      const yesterday = new Date(Date.now() - 86400000).toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' })
      setStart(yesterday)
      setEnd(yesterday)
    }
    setHistory(checked)
  }
  return <>
    <section className="space-y-3 border-t border-border/60 pt-4"><h3 className="text-sm font-medium">同步数据</h3>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="flex min-w-0 flex-col gap-1 text-sm">同步内容<select aria-label="同步内容" className={inputClass} value={operation} onChange={event => {
          const selected = event.target.value
          const next = syncPlans.find(item => item.id === selected)
          const request = next ? requestOf(next) : undefined
          const nextDataset = request?.dataset || selected
          const options = source.dataset_choices?.[nextDataset] ?? []
          setOperation(selected)
          setSymbol(String(request?.params.symbol || options[0]?.symbol || ''))
          setUseArchive(Boolean(request?.params.use_archived_filings))
          if (source.source_name === 'csrc_eid' && (nextDataset === 'fund_filings' || request?.params.use_archived_filings)) {
            setStart(recentNoticeStart)
            setEnd(dates.end)
          }
          setHistory(false)
          setPendingValuationOnly(false)
        }}>{syncPlans.map(item => {
          const request = requestOf(item)
          const valuation = source.source_name === 'csrc_eid' && ['fund_nav', 'fund_money_yield'].includes(request.dataset)
          const label = request.params.use_archived_filings || valuation ? source.dataset_labels?.[request.dataset] : item.label || item.name
          return <option key={String(item.id)} value={String(item.id)}>{String(label || source.dataset_labels?.[request.dataset] || request.dataset)}</option>
        })}{datasets.filter(dataset => !syncPlans.some(item => requestOf(item).dataset === dataset)).map(dataset => <option key={dataset} value={dataset}>{source.dataset_labels?.[dataset] || dataset}</option>)}</select></label>
        {officialSummary && <label className="flex min-w-0 flex-col gap-1 text-sm">同步范围<select aria-label="同步范围" className={inputClass} value={archiveSummary ? 'archive' : 'single'} onChange={event => {
          const archived = event.target.value === 'archive'
          setUseArchive(archived)
          if (archived) { setStart(recentNoticeStart); setEnd(dates.end) }
        }}><option value="single">指定基金份额</option><option value="archive">按归档公告批量补录</option></select></label>}
        {choices.length ? <label className="flex min-w-0 flex-col gap-1 text-sm">选择指标<select aria-label="选择指标" className={inputClass} value={symbol} onChange={event => setSymbol(event.target.value)}>{choices.map(choice => <option key={choice.symbol} value={choice.symbol}>{choice.label}</option>)}</select></label>
          : !source.dataset_choices && !nativeDirectory && !archiveSummary && <label className="flex min-w-0 flex-col gap-1 text-sm">{codeLabel}{!requiresSymbol && '（可选）'}<input aria-label="指定代码" className={inputClass} value={symbol} onChange={event => setSymbol(event.target.value)} placeholder={codePlaceholder} /></label>}
      </div>
      <p className="text-xs text-secondary">同步范围 {scope}。</p>
      {timed && !(officialFilings && linkedDate('start_date') && linkedDate('end_date')) && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={history} onChange={event => toggleHistory(event.target.checked)} />补齐指定历史区间</label>}
      {useDateRange && <div className="flex flex-wrap gap-3">
        <label className="text-sm">开始日期<input aria-label={bondValuation ? '估值开始日期' : announcementRange ? '公告开始日期' : '历史开始日期'} className={inputClass} type="date" value={start} onChange={event => setStart(event.target.value)} /></label>
        <label className="text-sm">结束日期<input aria-label={bondValuation ? '估值结束日期' : announcementRange ? '公告结束日期' : '历史结束日期'} className={inputClass} type="date" value={end} onChange={event => setEnd(event.target.value)} /></label>
      </div>}
      {marketValuationHistory && <>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={pendingValuationOnly} onChange={event => setPendingValuationOnly(event.target.checked)} />仅补待核估值日</label>
        <p className="text-xs text-secondary">全市场历史按自然日分批，最多 366 日。可沿用已发布分区或已确认接口未返回原始披露的核对回执。</p>
      </>}
      {officialFilings && <p className="text-xs text-secondary">包含产品资料概要和基金经理变更公告。公告按主代码登记，全市场一次可选 31 个自然日。</p>}
      {officialSummary && <p className="text-xs text-secondary">{archiveSummary ? '请先同步基金公告。每批可选 31 个自然日，任务详情会显示各基金的处理结果。'
        : '从最近一年公告中核对所选份额的概要和任职资料，保留原文和公告日期。'}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => sync.mutate()} disabled={sync.isPending || !source.enabled || !base.dataset || (requiresSymbol && !symbol.trim()) ||
          excessiveValuationRange || (announcementRange && useDateRange && excessiveNoticeRange) ||
          ((bondValuation || announcementRange || marketValuationHistory) && useDateRange && (!start || !end || start > end))}>立即同步</Button>
        {returnLink && <Link className="text-xs text-accent underline" to={returnLink.to}>{returnLink.label}并刷新 ↗</Link>}
      </div>
      {!source.enabled && <p className="text-xs text-secondary">启用此数据源后，即可同步。</p>}
      <Notice error={sync.error ?? job.error ?? toggle.error} />
      {batchCount > 1 ? <div role="status" className="rounded-btn bg-elevated/30 p-3 text-sm">
        已提交 {batchCount} 批同步任务 <Link className="ml-2 text-accent underline" to="/research/tasks">查看更新任务</Link>
      </div> : receipt && <div role="status" className="space-y-1 rounded-btn bg-elevated/30 p-3 text-sm">
        <p>{receipt.status === 'dispatched' && !syncInProgress(receipt) ? '分批任务已结束' : STATUS[receipt.status] || receipt.status}{receipt.result?.rows_received != null && ' · 接收 ' + receipt.result.rows_received + ' 条'}</p>
        {historyCoverage && <p className="text-xs text-secondary">{historyCoverage}</p>}
        {(officialFund || officialFilings || officialSummary) && <FundNavReceipt metadata={receipt.result?.metadata} />}
        {typeof receipt.result?.reason === 'string' && <p className="text-xs text-secondary">{receipt.result.reason}</p>}
        {source.source_name === 'tickflow_free' && <KlineBatchReceipt metadata={receipt.result?.metadata} />}
        {receipt.error && <p className="text-danger">{receipt.error}</p>}
        <Link className="text-accent underline" to={detailPath(receipt.id)}>查看任务</Link>
      </div>}
    </section>
    {plans.length > 0 && <section className="space-y-3 border-t border-border/60 pt-4"><h3 className="text-sm font-medium">自动更新</h3><p className="text-xs text-secondary">以下开关控制各项已配置的自动计划，范围按计划名称显示。</p><div className="max-h-64 overflow-auto space-y-2">{plans.map(item => {
      const coverage = planCoverage[String(item.id)]
      return <label key={String(item.id)} className="flex items-start gap-2 text-sm"><input type="checkbox" checked={!!item.enabled} disabled={toggle.isPending || !source.enabled} onChange={() => toggle.mutate(item.id)} /><span>{String(item.label || item.name || item.id)}<span className="ml-2 text-xs text-secondary">{frequency(Number(item.interval_minutes || 60))}</span>{coverage ? <span className="ml-2 text-xs text-secondary">增量截止日 {coverage.last_date || '—'} · 更新 {coverage.updated_at || '—'}</span> : null}</span></label>
    })}</div></section>}
  </>
}
