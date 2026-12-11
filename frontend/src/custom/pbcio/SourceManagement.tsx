import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useLocation } from 'react-router-dom'
import { NATIVE_DATASET_LABELS, NATIVE_PIPELINE_FOOTNOTE, NativePipelineProjectionBanner, SettingsDataSourcesPanel, pipelineErrorLabel } from '@/pages/settings/DataSources'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { NativePipelineHealthEntry, ResearchRow } from '@/lib/pbcioTypes'
import { toast } from '@/components/Toast'
import { Button, inputClass, initialDates, Notice, PagedRecords, Records, ResearchHeader, actionError, basisLabel, usePageContext, useSelection } from './ui'

export const DATASET_LABELS: Record<string, string> = {
  catalog: '证券及序列目录', daily: '历史日线', financials: '结构化财报', filings: '原始披露目录',
  fund_profiles: '公募档案', fund_managers: '基金经理', fund_nav: '基金净值', fund_money_yield: '货币基金收益', fund_dividends: '基金分红',
  fund_classifications: '公募细分类', fund_holdings: '基金披露持仓', fund_assets: '基金规模与份额', fund_filings: '基金公告',
  index_constituents: '指数成分截面', adj_factor: '复权因子',
  trading_status: '停复牌状态', company_profiles: '发行人档案', issuer_reference: '发行人代码参考',
  etf_profiles: '场内基金运作类型', price_limits: '实际涨跌停价', bond_profiles: '债券档案', bond_valuation: '债券估值', capabilities: '协议能力检查',
  futures_contracts: '期货合约', futures_daily: '期货日线', yield_curve: '收益率曲线', series: '研究时间序列',
}
export const STATUS_LABELS: Record<string, string> = {
  queued: '排队',
  running: '运行中',
  succeeded: '完成',
  dispatched: '已分派',
  failed: '失败',
  partial: '部分完成',
  cancelled: '已取消',
  skipped: '已跳过',
  stale: '数据陈旧',
  missing: '缺失',
  not_synced: '未同步',
  not_enabled: '未启用',
  not_configured: '未配置',
  not_tested: '未试拉',
  permission_failed: '权限失败',
  upstream_failed: '上游失败',
  projection_error: '投影失败',
}

const NATIVE_PIPELINE_DATASETS = ['daily', 'index_daily', 'instruments', 'adj_factor', 'enriched']

export function NativePipelinePanel() {
  const sources = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources, refetchInterval: 15000 })
  const status = useQuery({ queryKey: QK.dataStatus, queryFn: api.dataStatus, refetchInterval: 30000 })
  const run = useMutation({
    mutationFn: api.pipelineRun,
    onSuccess: result => {
      window.setTimeout(() => {
        void sources.refetch()
        void status.refetch()
      }, 500)
      toast(`原生管道任务已提交：${result.job_id}`)
    },
    onError: error => toast(error.message, 'error'),
  })
  const health = sources.data?.native_pipeline_health ?? {}
  const projectionError = health['_projection_error']
  const rows = NATIVE_PIPELINE_DATASETS.map(dataset => {
    const entry: NativePipelineHealthEntry = health[dataset] ?? { status: 'not_synced' }
    const failed = entry.status === 'failed' || entry.status === 'projection_error'
    return {
      // 管道表行值走共享的原生管道映射（两入口同一份口径）；
      // 不并入 DATASET_LABELS——它同时是套用范围下拉的选项源（SourceRouting:144）。
      dataset: NATIVE_DATASET_LABELS[dataset] || dataset,
      status: STATUS_LABELS[entry.status] || entry.status,
      job_id: entry.job_id || '—',
      job_id_raw: entry.job_id || '',
      failed,
      target_date: entry.target_date || '—',
      rows_received: entry.rows_received ?? '—',
      latest_date: entry.latest_date || '—',
      error: entry.error || pipelineErrorLabel(entry.error_category),
      error_raw: entry.error_category || '',
      checked_at: entry.checked_at || '—',
      action: failed ? '失败重跑' : '',
    }
  })
  return (
    <section className="mb-4 rounded-lg border border-border bg-elevated/20 p-4" aria-label="原生数据管道回执">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-medium">原生数据管道</h2>
          <p className="text-xs text-secondary">
            最近运行 {status.data?.last_pipeline_run || '—'} · 下次计划 {status.data?.next_pipeline_run || '—'}
          </p>
        </div>
        <Button onClick={() => run.mutate()} disabled={run.isPending}>{run.isPending ? '提交中…' : '立即运行'}</Button>
      </div>
      <Notice error={sources.error || status.error || run.error} loading={sources.isLoading} />
      <NativePipelineProjectionBanner entry={projectionError} />
      <Records
        rows={rows}
        columns={[
          ['dataset', '数据内容'],
          ['status', '状态'],
          ['job_id', '任务'],
          ['target_date', '目标日'],
          ['rows_received', '本次行数'],
          ['latest_date', '最新日期'],
          ['checked_at', '回执时间'],
          ['error', '错误'],
          ['action', '操作'],
        ]}
        renderers={{
          job_id: row => row.job_id_raw
            ? <Link className="whitespace-nowrap text-accent underline" to={`/data?job=${encodeURIComponent(String(row.job_id_raw))}`}>{String(row.job_id)}</Link>
            : String(row.job_id),
          error: row => <span title={String(row.error_raw || '')}>{String(row.error)}</span>,
          action: row => row.action
            ? <Button onClick={() => run.mutate()} disabled={run.isPending}>{run.isPending ? '提交中…' : String(row.action)}</Button>
            : '—',
        }}
      />
      <p className="mt-2 text-xs text-secondary">{NATIVE_PIPELINE_FOOTNOTE}</p>
    </section>
  )
}

export function Sources() {
  return <><ResearchHeader title="数据源" path="数据管理 / 数据源" context={{ page_id: 'data.sources', action_ids: [], domain: '数据管理', dataset: 'sources' }} /><div className="space-y-4 p-4 md:p-6"><NativePipelinePanel /><SourceManager /></div></>
}

export function SourceManager({ highlight }: { highlight?: string } = {}) {
  usePageContext({
    page: '数据源',
    page_id: 'data.sources',
    action_ids: [],
    domain: '数据管理',
    dataset: 'sources',
  }, true, 100)
  return <SettingsDataSourcesPanel highlight={highlight} hideNativePipeline />
}

export function SourceRouting({ fixedSource, datasets, labels, marketScope = true }: { fixedSource?: string; datasets?: string[]; labels?: Record<string, string>; marketScope?: boolean } = {}) {
  const { params, update } = useSelection()
  const location = useLocation()
  const routingPageId = location.pathname.startsWith('/settings')
    ? 'settings.workspace'
    : location.pathname === '/research/sources'
      ? 'data.sources'
      : 'data.sources'
  const sources = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources, refetchInterval: 15000 })
  const events = useQuery({ queryKey: ['pbcio', 'routeEvents'], queryFn: api.pbcioRouteEvents })
  const qc = useQueryClient()
  const route = params.get('route') || ''
  const selectable = Object.entries({ ...DATASET_LABELS, ...labels }).filter(([key]) => !['catalog', 'issuer_reference', 'fund_classifications', 'futures_contracts', 'capabilities'].includes(key) && (!datasets || datasets.includes(key)))
  const requested = route.split(':')[0] || params.get('dataset') || ''
  const initialDataset = selectable.some(([key]) => key === requested) ? requested : (selectable[0]?.[0] || '')
  const [dataset, setDataset] = useState(initialDataset)
  const hasDaily = marketScope && selectable.some(([key]) => key === 'daily')
  const [scope, setScope] = useState(route === 'daily:US' && hasDaily ? 'us_stocks' : 'symbol')
  const [symbol, setSymbol] = useState(route && route !== 'daily:US' ? route.slice(route.indexOf(':') + 1) : params.get('symbol') || '')
  const [provider, setProvider] = useState(fixedSource || (params.get('source') || '').split(':').at(-1) || '')
  const [acknowledged, setAcknowledged] = useState(false)
  const [updateSchedule, setUpdateSchedule] = useState(true)
  const [eventId, setEventId] = useState('')
  const request = { dataset, source: provider, symbol, scope }
  const preview = useMutation({ mutationFn: () => api.pbcioRoutePreview(request), onError: actionError })
  const reset = () => { preview.reset(); setAcknowledged(false) }
  const refresh = () => { void qc.invalidateQueries({ queryKey: QK.pbcioRoot }); void qc.invalidateQueries({ queryKey: QK.dataSources }) }
  const save = useMutation({ mutationFn: () => api.pbcioRouteApply({ ...request, preview_token: preview.data!.preview_token, acknowledge_changes: acknowledged, update_schedule: updateSchedule }), onSuccess: refresh, onError: actionError })
  const restore = useMutation({ mutationFn: () => api.pbcioRouteRollback(eventId), onSuccess: refresh, onError: actionError })
  usePageContext({ page: '数据源设置 / 套用', page_id: routingPageId, action_ids: [], domain: '数据管理', dataset, symbol, filters: { scope, target_source: provider, route_key: dataset + ':' + (scope === 'us_stocks' ? 'US' : symbol) } })
  const providerName = sources.data?.sources.find(source => source.name === provider)?.display_name || provider
  const futures = dataset === 'futures_daily'
  return <section className="space-y-4">
    <h2 className="font-medium">选择哪些数据使用这个来源</h2>
    <p className="text-sm text-secondary">选择数据内容和标的，检查已有数据后确认套用。</p>
    <details className="rounded-btn border border-border p-3"><summary className="cursor-pointer text-sm text-secondary">查看当前数据来源</summary><div className="mt-3"><PagedRecords title="当前数据来源" rows={Object.entries(sources.data?.routes ?? {}).filter(([key]) => selectable.some(([dataset]) => dataset === key.split(':')[0])).map(([key, source]) => ({ key, scope: key === 'daily:US' ? '全部美股' : key.split(':').slice(1).join(':') || '数据集默认', dataset: DATASET_LABELS[key.split(':')[0]] || key.split(':')[0], source, name: sources.data?.sources.find(item => item.name === source)?.display_name || source }))} columns={[["scope", "读取范围"], ["dataset", "数据"], ["name", "当前来源"]]} onSelect={row => { const key = String(row.key); setDataset(key.split(':')[0]); setScope(key === 'daily:US' ? 'us_stocks' : 'symbol'); setSymbol(key === 'daily:US' || !key.includes(':') ? '' : key.slice(key.indexOf(':') + 1)); if (!fixedSource) setProvider(String(row.source)); reset() }} /></div></details>
    <div className="space-y-4 rounded-lg border border-border p-4">
      <h3 className="font-medium">套用范围</h3>
      <div className="flex flex-wrap gap-3"><label className="text-sm">范围 <select className={inputClass} value={scope} onChange={event => { setScope(event.target.value); if (event.target.value === 'us_stocks') setDataset('daily'); reset() }}><option value="symbol">{futures ? '指定实际合约' : '指定股票、基金或指标'}</option>{hasDaily && <option value="us_stocks">全部美股</option>}</select></label><label className="text-sm">数据内容 <select className={inputClass} value={dataset} onChange={event => { setDataset(event.target.value); setProvider(fixedSource || ''); reset() }} disabled={scope === 'us_stocks'}>{selectable.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>{scope === 'symbol' && <input aria-label="读取路由标的" className={inputClass} value={symbol} placeholder={futures ? '例如 IF2612.CFX' : '例如 AAPL.US、000300.SH、DXY'} onChange={event => { setSymbol(event.target.value); reset() }} />}</div>
      {fixedSource ? <p className="text-sm">使用来源 <strong>{providerName}</strong></p> : <label className="text-sm">使用来源 <select className={inputClass} value={provider} onChange={event => { setProvider(event.target.value); reset() }}><option value="">选择数据源</option>{sources.data?.sources.filter(source => source.datasets.includes(dataset)).map(source => <option key={source.name} value={source.name}>{source.display_name}{source.enabled ? '' : '（未启用）'}</option>)}</select></label>}
      <div className="flex flex-wrap gap-3"><Button disabled={!dataset || !provider || (scope === 'symbol' && !symbol) || preview.isPending} onClick={() => preview.mutate()}>检查可用数据</Button>{provider && <Button onClick={() => update({ source_view: 'config', source: provider, dataset, symbol, route: dataset + ':' + (scope === 'us_stocks' ? 'US' : symbol), sync_params: JSON.stringify(symbol ? { symbol } : { all_symbols: true, follow_routes: true, market: 'US', asset_type: 'stock' }) })}>返回连接配置</Button>}</div>
      <Notice error={preview.error ?? save.error} />
      {preview.data && <section className="space-y-3"><Records rows={[preview.data]} columns={[["previous_source", "当前读取来源"], ["target_source", "目标来源"], ["affected_entities", "涉及序列"], ["target_entities_with_history", "已有数据"], ["first_date", "数据开始日期"], ["last_date", "数据结束日期"]]} />{preview.data.warnings.map(warning => <p key={warning} className="text-sm text-secondary">{warning}</p>)}{!!Object.keys(preview.data.changes).length && <Records rows={Object.entries(preview.data.changes).map(([field, value]) => ({ field: ({ price_basis: '价格调整口径', currency: '币种', unit: '单位', available_fields: '可用字段', scope: '影响范围' } as Record<string, string>)[field] || field, ...(value as ResearchRow), ...(field === 'price_basis' ? { before: basisLabel((value as ResearchRow).before), after: basisLabel((value as ResearchRow).after) } : {}) }))} columns={[["field", "变化项目"], ["before", "切换前"], ["after", "切换后"]]} />}
        {preview.data.requires_acknowledgement && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={acknowledged} onChange={event => setAcknowledged(event.target.checked)} />我已了解上述口径或范围变化</label>}
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={updateSchedule} onChange={event => setUpdateSchedule(event.target.checked)} />同时让自动更新跟随使用来源；已有相同计划不重复，否则创建每日更新</label>
        <Button disabled={!preview.data.can_apply || (preview.data.requires_acknowledgement && !acknowledged) || save.isPending} onClick={() => save.mutate()}>确认套用</Button>
      </section>}
      {save.isSuccess && <p role="status" className="text-sm text-secondary">已套用读取来源。</p>}
    </div>
    <PagedRecords title="切换记录与恢复" rows={[...(events.data?.events ?? [])].reverse().map(row => ({ ...row, source: row.source || '跟随默认', status_label: row.status === 'prepared' ? '需核对中断状态' : '已保存' }))} columns={[["changed_at", "变更时点"], ["key", "范围"], ["previous_source", "原来源"], ["source", "新来源"], ["status_label", "状态"]]} onSelect={row => setEventId(String(row.id))} />
    {eventId && <div className="flex flex-wrap items-center gap-3"><span className="text-xs text-secondary">已选变更 {eventId}</span><Button disabled={restore.isPending} onClick={() => restore.mutate()}>恢复这次切换前的读取来源</Button></div>}
    {restore.isSuccess && <p role="status" className="text-sm text-secondary">已恢复原数据来源，并暂停本次新增的自动计划。</p>}
    <Notice error={restore.error ?? events.error} />
  </section>
}

export function SyncForm({ fixedSource }: { fixedSource?: string }) {
  const { params, update } = useSelection()
  const location = useLocation()
  const syncPageId = location.pathname === '/research/tasks'
    ? 'data.tasks'
    : location.pathname === '/research/coverage'
      ? 'data.coverage'
      : location.pathname.startsWith('/settings')
        ? 'settings.workspace'
        : 'data.sources'
  const initialParams = () => { try { const value = JSON.parse(params.get('sync_params') || '{}'); return value && typeof value === 'object' && !Array.isArray(value) ? value as ResearchRow : {} } catch { return {} } }
  const sources = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources })
  const qc = useQueryClient()
  const [sourceName, setSourceName] = useState(fixedSource || '')
  const source = sources.data?.sources.find(item => item.name === sourceName)
  const [dataset, setDataset] = useState(params.get('dataset') || '')
  const [symbol, setSymbol] = useState(String(initialParams().symbol || ''))
  const dates = initialDates()
  const [start, setStart] = useState(dates.start)
  const [end, setEnd] = useState(dates.end)
  const [additional, setAdditional] = useState(params.get('sync_params') || '{}')
  const [interval, setInterval] = useState(60)
  const [priority, setPriority] = useState(0)
  const [allSymbols, setAllSymbols] = useState(initialParams().all_symbols === true)
  const [market, setMarket] = useState(String(initialParams().market || 'US'))
  const [assetType, setAssetType] = useState(String(initialParams().asset_type || 'stock'))
  const selectedDataset = dataset || source?.datasets[0] || ''
  const safeExtra = () => { try { const allowed = ['market', 'exchange', 'series_id', 'date', 'rolling_days', 'latest_business_days', 'asset_type', 'all_symbols', 'follow_routes', 'catalog_source']; const values = JSON.parse(additional); return JSON.stringify(Object.fromEntries(Object.entries(values).filter(([key]) => allowed.includes(key)))) } catch { return '参数待校正' } }
  usePageContext({ page: '数据管理 / 取数与更新配置', page_id: syncPageId, action_ids: [], domain: '数据管理', dataset: selectedDataset, symbol, start_date: start, end_date: end, filters: { source: sourceName, all_symbols: allSymbols, priority, additional_params: safeExtra() } }, !!sourceName)
  const requestBody = () => {
    const extra = JSON.parse(additional)
    if (!extra || typeof extra !== 'object' || Array.isArray(extra)) throw new Error('附加参数应为 JSON 对象')
    delete extra.symbol
    delete extra.all_symbols
    const grouped = allSymbols && ['daily', 'trading_status'].includes(selectedDataset)
    if (!grouped) delete extra.follow_routes
    return { ...extra, ...(symbol ? { symbol } : {}), start_date: start, end_date: end, ...(grouped ? { all_symbols: true, market, asset_type: assetType } : {}) }
  }
  const sync = useMutation({
    mutationFn: () => api.pbcioSync(sourceName, selectedDataset, requestBody(), priority),
    onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioJobs }), onError: actionError,
  })
  const syncJobId = sync.data?.job?.id || sync.data?.jobs?.[0]?.id || ''
  const receipt = useQuery({ queryKey: QK.pbcioJob(syncJobId), queryFn: () => api.pbcioJob(syncJobId), enabled: !!syncJobId, refetchInterval: query => ['queued', 'running'].includes(query.state.data?.job.status || 'queued') || (query.state.data?.job.child_progress?.active || 0) > 0 ? 3000 : false })
  const schedule = useMutation({
    mutationFn: () => api.pbcioSchedules([...(sources.data?.schedules ?? []), {
      id: crypto.randomUUID(), enabled: true, interval_minutes: interval, priority,
      request: { source: sourceName, dataset: selectedDataset, params: { ...requestBody(), rolling_days: 7 } },
    }]),
    onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioSources }), onError: actionError,
  })
  return <section id="pbcio-source-sync" className="space-y-3">
    <h3 className="text-sm font-medium">试拉、补数与自动更新</h3>
    <div className="flex flex-wrap gap-3">
      {!fixedSource && <label className="text-sm">来源 <select className={inputClass} value={sourceName} onChange={event => { setSourceName(event.target.value); setDataset('') }}>
        <option value="">选择已启用来源</option>{sources.data?.sources.filter(item => item.enabled).map(item => <option key={item.name} value={item.name}>{item.display_name}</option>)}
      </select></label>}
      <label className="text-sm">数据内容 <select className={inputClass} value={selectedDataset} onChange={event => setDataset(event.target.value)}>
        {source?.datasets.map(value => <option value={value} key={value}>{DATASET_LABELS[value] || value}</option>)}
      </select></label>
      <input aria-label="同步标的" className={inputClass} value={symbol} placeholder="代码或序列 ID，目录可留空" onChange={event => setSymbol(event.target.value)} />
    </div>
    <div className="flex flex-wrap items-center gap-3">
      <label className="text-sm">起始 <input className={inputClass} type="date" value={start} max={end} onChange={event => setStart(event.target.value)} /></label>
      <label className="text-sm">截止 <input className={inputClass} type="date" value={end} min={start} onChange={event => setEnd(event.target.value)} /></label>
      {['daily', 'trading_status'].includes(selectedDataset) && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={allSymbols} onChange={event => setAllSymbols(event.target.checked)} />按目录范围分批</label>}
      {allSymbols && ['daily', 'trading_status'].includes(selectedDataset) && <><label className="text-sm">市场 <select className={inputClass} value={market} onChange={event => setMarket(event.target.value)}><option value="CN">境内</option><option value="HK">港股</option><option value="US">美股</option></select></label><label className="text-sm">对象 <select className={inputClass} value={assetType} onChange={event => setAssetType(event.target.value)}><option value="stock">个股</option><option value="index">指数</option><option value="fund">基金</option></select></label></>}
    </div>
    <details className="rounded-btn border border-border/60 p-3">
      <summary className="cursor-pointer text-sm text-secondary">高级参数</summary>
      <label className="mt-3 block text-sm">附加参数<textarea aria-label="附加同步参数" value={additional} onChange={event => setAdditional(event.target.value)} className={inputClass + ' mt-1 block min-h-20 w-full font-mono'} /></label>
    </details>
    <div className="flex flex-wrap items-center gap-3">
      <label className="text-sm">更新间隔 <input type="number" min={5} value={interval} onChange={event => setInterval(Number(event.target.value))} className={inputClass + ' w-24'} /> 分钟</label>
      <label className="text-sm">优先级 <select value={priority} onChange={event => setPriority(Number(event.target.value))} className={inputClass}>
        <option value={0}>境内与策略</option><option value={1}>常见指数</option><option value={2}>其余境外</option>
      </select></label>
      <Button disabled={!source?.enabled || sync.isPending} onClick={() => sync.mutate()}>提交取数任务</Button>
      <Button disabled={!source?.enabled || schedule.isPending} onClick={() => schedule.mutate()}>启用定时更新</Button>
    </div>
    {sync.isSuccess && <p role="status" className="text-sm text-secondary">已提交 {sync.data.jobs?.length ?? 1} 个任务，请在更新任务中查看实际结果。</p>}
    {receipt.data && <p role="status" className="text-sm">本次实际状态：{STATUS_LABELS[receipt.data.job.status] || receipt.data.job.status} · 返回 {String(receipt.data.job.result?.rows_received ?? '—')} 行{receipt.data.job.error ? ' · ' + receipt.data.job.error : ''}</p>}
    {syncJobId && <div className="flex flex-wrap gap-3"><Link to={'/research/tasks?job=' + encodeURIComponent(syncJobId)} className="text-sm text-accent underline">查看这次试拉的结果、分批进度与重试 ↗</Link>{params.get('route') && <Button onClick={() => update({ source_view: 'routing' })}>返回该标的主源预览</Button>}</div>}
    {schedule.isSuccess && <p role="status" className="text-sm text-secondary">自动更新计划已保存，运行回执可查。</p>}
  </section>
}

