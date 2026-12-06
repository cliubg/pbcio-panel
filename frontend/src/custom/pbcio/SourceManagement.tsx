import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { SettingsDataSourcesPanel } from '@/pages/settings/DataSources'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { ResearchRow, ResearchSource } from '@/lib/pbcioTypes'
import { Button, inputClass, initialDates, Notice, PagedRecords, Records, ResearchHeader, Tabs, actionError, basisLabel, usePageContext, useSelection } from './ui'

export const DATASET_LABELS: Record<string, string> = {
  catalog: '证券及序列目录', daily: '历史日线', financials: '结构化财报', filings: '原始披露目录',
  fund_profiles: '公募档案', fund_managers: '基金经理', fund_nav: '基金净值', fund_dividends: '基金分红',
  fund_classifications: '公募细分类', fund_holdings: '基金披露持仓', fund_assets: '基金规模与份额', fund_filings: '基金公告',
  index_constituents: '指数成分截面', adj_factor: '复权因子',
  trading_status: '停复牌状态', company_profiles: '发行人档案', issuer_reference: '发行人代码参考',
  etf_profiles: '场内基金运作类型', price_limits: '实际涨跌停价', bond_profiles: '债券档案', bond_valuation: '债券估值', capabilities: '协议能力检查',
  futures_contracts: '期货合约', futures_daily: '期货日线', yield_curve: '收益率曲线', series: '研究时间序列',
}
export const STATUS_LABELS: Record<string, string> = { queued: '排队', running: '运行中', succeeded: '完成', dispatched: '已分派', failed: '失败', partial: '部分完成', cancelled: '已取消', skipped: '当日暂无发布' }

export function Sources() {
  return <>
    <ResearchHeader title="数据源与同步管理" path="数据管理 / 数据源与同步管理" context={{ domain: '数据管理', dataset: 'sources' }} />
    <div className="p-4 md:p-6"><SourceManager /></div>
  </>
}

export function SourceManager({ highlight: _highlight }: { highlight?: string } = {}) {
  const { params, update } = useSelection()
  const view = params.get('source_view') || (params.get('view') === 'market' || ['fuyao', 'tickflow', 'tdxquant'].includes(params.get('source') || '') ? 'market' : params.get('source') ? 'config' : 'overview')
  usePageContext({ page: '数据管理 / 数据源与同步管理', domain: '数据管理', dataset: 'sources', filters: { view, source: params.get('source') || '', plan_id: params.get('plan') || '' } }, true, 0)
  return <section id={view === 'market' ? undefined : 'data-sources'} className="space-y-5">
    <p className="text-sm text-secondary">在这里查看数据由谁提供、更新安排和实际结果，并完成配置、试拉与主源切换。设置页和数据管理使用同一份配置。</p>
    <Tabs value={view} choices={[['overview', '数据链路与更新'], ['config', '来源配置与试拉'], ['routing', '主源与切换'], ['market', '在用 A 股行情能力']]} onChange={value => update({ source_view: value })} />
    {view === 'market' ? <SettingsDataSourcesPanel highlight={_highlight} /> : view === 'routing' ? <SourceRouting /> : view === 'config' ? <ResearchSourcesPanel /> : <SourceOverview />}
  </section>
}

const SOURCE_METHODS: Record<string, string> = { tushare: '官方 API', sec: '官方 API；可选低频原件补充', alpaca: '官方 API', fred: '官方 API / 公开序列', treasury: '官方 XML', nasdaq: '官方目录 / RSS / 公开报价', chinamoney: '官方公开接口', chinabond: '官方公开曲线', shenwan: '官方公开资料', hsi: '官方公开资料', yahoo: '公开行情接口', eastmoney: '公开资料解析', tickflow_free: '公开历史接口', sina: '公开报价接口', choice: '已有授权 SDK', ifind: '已有授权 MCP', csi: '官方成分文件' }
const CREDENTIAL_STORAGE: Record<string, string> = { tsp: 'TSP 统一凭据文件', legacy_config: '旧研究配置（待迁移）', environment: '环境变量引用', keychain: '系统钥匙串引用', missing: '引用缺失，请重新保存', unset: '未配置' }
const intervalLabel = (minutes: number) => minutes % 1440 === 0 ? `每 ${minutes / 1440} 天` : minutes % 60 === 0 ? `每 ${minutes / 60} 小时` : `每 ${minutes} 分钟`

function SourceOverview() {
  const { params, update } = useSelection()
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const sourceFilter = params.get('source_filter') || ''
  const selectedId = params.get('plan') || ''
  const query = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources, refetchInterval: 15000 })
  const qc = useQueryClient()
  const sources = query.data?.sources ?? []
  const schedules = query.data?.schedules ?? []
  const selected = schedules.find(row => row.id === selectedId)
  const request = selected?.request as { source: string; dataset: string; params: ResearchRow } | undefined
  const toggle = useMutation({ mutationFn: () => api.pbcioSchedules(schedules.map(row => row.id === selectedId ? { ...row, enabled: !row.enabled } : row)), onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioSources }), onError: actionError })
  const sync = useMutation({ mutationFn: () => api.pbcioSync(request!.source, request!.dataset, request!.params, Number(selected?.priority || 0)), onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioJobs }), onError: actionError })
  const rows = schedules.map(row => {
    const job = row.request as { source: string; dataset: string; params: ResearchRow }
    const source = sources.find(item => item.name === job.source)
    const coverage = source?.coverage?.find(item => item.dataset === job.dataset)
    const health = source?.health?.[job.dataset]
    const knownIssue = source?.issues?.find(issue => issue.status === 'open' && (!issue.symbol || issue.symbol === job.params.symbol))
    const scope = query.data?.plan_coverage?.[String(row.id)]
    const lastDate = scope ? scope.last_date : coverage?.last_date
    return { ...row, priority: Number(row.priority ?? 1), name: row.label || row.name || row.id, source_name: source?.display_name || job.source, source: job.source, dataset_label: DATASET_LABELS[job.dataset] || job.dataset, interval: intervalLabel(Number(row.interval_minutes || 60)), enabled_label: row.enabled ? '自动更新已启用' : '尚未启用', last_date: lastDate ? lastDate + (scope?.scope === 'symbol' ? '' : '（来源整体边界）') : '—', result: STATUS_LABELS[String(health?.status)] || health?.status || '尚无真实回执', error: health?.error || knownIssue?.message, dataset: job.dataset }
  }).filter(row => (!sourceFilter || row.source === sourceFilter) && (!search || JSON.stringify(row).toLowerCase().includes(search.toLowerCase()))).sort((a, b) => Number(a.priority ?? 1) - Number(b.priority ?? 1))
  const errors = sources.filter(source => Object.values(source.health || {}).some(row => ['failed', 'partial'].includes(String(row.status))) || source.issues?.some(issue => issue.status === 'open'))
  return <div className="space-y-5">
    <Notice error={query.error} loading={query.isLoading} />
    <div className="grid gap-3 sm:grid-cols-3">{[['研究来源', sources.length], ['启用的研究自动计划', schedules.filter(row => row.enabled).length], ['需处理的来源', errors.length]].map(([label, value]) => <div className="rounded-lg border border-border p-3" key={String(label)}><div className="text-xs text-secondary">{label}</div><div className="mt-1 text-xl font-semibold">{value}</div></div>)}</div>
    <div className="flex flex-wrap gap-4 text-sm"><Button onClick={() => update({ source_view: 'market' })}>在用 A 股行情来源与能力路由</Button><Link className="text-accent underline" to="/data">行情日更与原同步计划 ↗</Link><Link className="text-accent underline" to="/research/strategies">六策略输入、日更与训练计划 ↗</Link></div>
    <div className="flex flex-wrap gap-3"><input aria-label="搜索数据更新安排" className={inputClass} placeholder="搜索资产、指标、来源或代码" value={search} onChange={event => { setSearch(event.target.value); setOffset(0) }} /><label className="text-sm">来源 <select className={inputClass} value={sourceFilter} onChange={event => { update({ source_filter: event.target.value }); setOffset(0) }}><option value="">全部</option>{sources.map(source => <option key={source.name} value={source.name}>{source.display_name}</option>)}</select></label><Link to="/research/tasks" className="text-sm text-accent underline">全部更新任务、补数与失败重试 ↗</Link></div>
    <h2 className="font-medium">数据链路与自动更新安排</h2>
    <p className="text-xs text-secondary">单标的计划按自身历史截止显示；范围计划显示来源整体边界，不代表每个标的都完整。来源最近试拉与计划整批执行分别核对，整批结果查看任务回执。</p>
    <Notice empty={!query.isLoading && !rows.length ? '当前筛选没有更新计划。可在来源配置中完成试拉并建立自动计划。' : undefined} />
    <Records rows={rows.slice(offset, offset + 12)} columns={[["name", "数据与范围"], ["source_name", "采集来源"], ["interval", "更新安排"], ["last_date", "数据截止"], ["result", "来源试拉"], ["error", "需处理事项"]]} onSelect={row => update({ plan: String(row.id) })} renderers={{ name: row => <span className="pbcio-cell-text pbcio-cell-prose text-left"><span className="font-medium">{String(row.name)}</span><span className="mt-1 block text-xs text-secondary">{String(row.dataset_label)}</span></span>, interval: row => <span className="pbcio-cell-compact">{String(row.interval)}<span className="mt-1 block text-xs text-secondary">{String(row.enabled_label)}</span></span> }} />
    <div className="flex items-center gap-3 text-xs text-secondary"><Button disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 12))}>上一页</Button><span>{rows.length} 项安排 · 第 {offset / 12 + 1} 页</span><Button disabled={offset + 12 >= rows.length} onClick={() => setOffset(offset + 12)}>下一页</Button></div>
    {selected && request && <section className="space-y-3 rounded-lg border border-border p-4"><h3 className="font-medium">{String(selected.label || selected.name || selected.id)}</h3><div className="text-sm">{request.source} · {DATASET_LABELS[request.dataset] || request.dataset} · {intervalLabel(Number(selected.interval_minutes))} · {selected.enabled ? '自动更新已启用' : '自动更新尚未启用'}</div><div className="flex flex-wrap gap-3"><Button onClick={() => update({ source_view: 'config', source: request.source, dataset: request.dataset, sync_params: JSON.stringify(request.params) })}>配置来源与补历史</Button><Button onClick={() => sync.mutate()} disabled={sync.isPending || !sources.find(row => row.name === request.source)?.enabled}>立即更新此范围</Button><Button onClick={() => toggle.mutate()} disabled={toggle.isPending}>{selected.enabled ? '暂停此自动计划' : '启用此自动计划'}</Button><Link className="text-sm text-accent underline" to={'/research/tasks?plan=' + encodeURIComponent(selectedId)}>修改频率与查看任务 ↗</Link></div><details><summary className="cursor-pointer text-xs text-secondary">查看实际取数参数</summary><pre className="mt-2 overflow-auto text-xs">{JSON.stringify(request.params, null, 2)}</pre></details>{sync.data?.job && <Link className="text-sm text-accent underline" to={'/research/tasks?job=' + sync.data.job.id}>已提交，查看本次实际执行结果 ↗</Link>}</section>}
    <h2 className="font-medium">研究来源与维护方式</h2>
    <Records rows={sources.map(source => ({ name: source.display_name, id: source.name, method: SOURCE_METHODS[source.name] || '已注册适配器', enabled: source.enabled ? '已启用' : '已停用', history: source.coverage?.length ? '已有发布数据' : '尚无发布数据', issue: Object.values(source.health || {}).find(row => ['failed', 'partial'].includes(String(row.status)))?.error || source.issues?.find(issue => issue.status === 'open')?.message || '' }))} columns={[["name", "来源"], ["method", "接入方式"], ["enabled", "启停"], ["history", "已发布状态"], ["issue", "实际错误"]]} onSelect={row => update({ source_view: 'config', source: String(row.id) })} />
  </div>
}

export function ResearchSourcesPanel() {
  const { params, update } = useSelection()
  const sources = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources, refetchInterval: 15000 })
  const selected = sources.data?.sources.find(item => item.name === params.get('source')) || sources.data?.sources[0]
  const qc = useQueryClient()
  const legacyCount = (sources.data?.sources ?? []).reduce((count, source) => count + Object.values(source.credential_storage ?? {}).filter(storage => storage === 'legacy_config').length, 0)
  const migration = useMutation({ mutationFn: () => api.pbcioMigrateCredentials(false), onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioSources }), onError: actionError })
  return <section className="space-y-4">
    <Notice error={sources.error ?? migration.error} loading={sources.isLoading} />
    <section className="space-y-3 rounded-lg border border-border p-4" aria-label="本机凭据管理">
      <h2 className="font-medium">本机凭据管理</h2>
      <p className="text-sm text-secondary">新保存的密钥进入 TSP 统一凭据文件，来源配置保留引用。环境变量与钥匙串引用继续使用；连接和数据权益按真实试拉结果显示。</p>
      <div className="flex flex-wrap items-center gap-3"><span className="text-sm">旧配置中待迁移凭据 {legacyCount} 项</span><Button onClick={() => migration.mutate()} disabled={migration.isPending || !legacyCount}>迁移旧配置凭据</Button></div>
      {migration.data?.backup_id && <p role="status" className="text-sm text-secondary">已迁移 {migration.data.migrated_fields} 项，原配置恢复副本编号 {migration.data.backup_id}</p>}
    </section>
    <div className="pbcio-controls"><label>维护的数据来源 <select aria-label="维护的数据来源" className={inputClass} value={selected?.name || ''} onChange={event => {
      const next = sources.data?.sources.find(item => item.name === event.target.value)
      const compatible = next?.datasets.includes(params.get('dataset') || '')
      update(compatible ? { source: event.target.value } : { source: event.target.value, dataset: next?.datasets[0] || '', sync_params: '', symbol: '', route: '' })
    }}>{sources.data?.sources.map(item => <option key={item.name} value={item.name}>{item.display_name || item.name} · {item.enabled ? '已启用' : '未启用'}</option>)}</select></label><span className="pbcio-button text-xs text-secondary">共 {sources.data?.sources.length || 0} 项登记来源，实际能力状态见下方</span></div>
    {selected && <SourceEditor key={selected.name} source={selected} />}
  </section>
}

function SourceRouting() {
  const { params, update } = useSelection()
  const sources = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources, refetchInterval: 15000 })
  const events = useQuery({ queryKey: ['pbcio', 'routeEvents'], queryFn: api.pbcioRouteEvents })
  const qc = useQueryClient()
  const route = params.get('route') || ''
  const [dataset, setDataset] = useState(route.split(':')[0] || params.get('dataset') || 'daily')
  const [scope, setScope] = useState(route === 'daily:US' ? 'us_stocks' : 'symbol')
  const [symbol, setSymbol] = useState(route && route !== 'daily:US' ? route.slice(route.indexOf(':') + 1) : params.get('symbol') || '')
  const [provider, setProvider] = useState(params.get('source') || '')
  const [acknowledged, setAcknowledged] = useState(false)
  const [updateSchedule, setUpdateSchedule] = useState(true)
  const [eventId, setEventId] = useState('')
  const request = { dataset, source: provider, symbol, scope }
  const preview = useMutation({ mutationFn: () => api.pbcioRoutePreview(request), onError: actionError })
  const reset = () => { preview.reset(); setAcknowledged(false) }
  const refresh = () => { void qc.invalidateQueries({ queryKey: QK.pbcioRoot }); void qc.invalidateQueries({ queryKey: ['pbcio', 'routeEvents'] }) }
  const save = useMutation({ mutationFn: () => api.pbcioRouteApply({ ...request, preview_token: preview.data!.preview_token, acknowledge_changes: acknowledged, update_schedule: updateSchedule }), onSuccess: refresh, onError: actionError })
  const restore = useMutation({ mutationFn: () => api.pbcioRouteRollback(eventId), onSuccess: refresh, onError: actionError })
  usePageContext({ page: '数据管理 / 主源与切换', domain: '数据管理', dataset, symbol, filters: { scope, target_source: provider, route_key: dataset + ':' + (scope === 'us_stocks' ? 'US' : symbol) } })
  const choices = Object.entries(DATASET_LABELS).filter(([key]) => !['catalog', 'fund_classifications', 'futures_contracts'].includes(key))
  return <section className="space-y-4">
    <h2 className="font-medium">当前页面读取来源</h2>
    <p className="text-sm text-secondary">具体标的优先于美股默认来源。切换前查看目标历史、实际日期与口径；同一标的整段使用一个来源。已验证的自动备源尚未建立时，不自动换源。</p>
    <PagedRecords title="已保存的读取路由" rows={Object.entries(sources.data?.routes ?? {}).map(([key, source]) => ({ key, scope: key === 'daily:US' ? '全市场美股默认' : key.split(':').slice(1).join(':') || '数据集默认', dataset: DATASET_LABELS[key.split(':')[0]] || key.split(':')[0], source, name: sources.data?.sources.find(item => item.name === source)?.display_name || source }))} columns={[["scope", "读取范围"], ["dataset", "数据"], ["name", "当前主源"]]} onSelect={row => { const key = String(row.key); setDataset(key.split(':')[0]); setScope(key === 'daily:US' ? 'us_stocks' : 'symbol'); setSymbol(key === 'daily:US' || !key.includes(':') ? '' : key.slice(key.indexOf(':') + 1)); setProvider(String(row.source)); reset() }} />
    <div className="space-y-4 rounded-lg border border-border p-4">
      <h3 className="font-medium">预览并切换主源</h3>
      <div className="flex flex-wrap gap-3"><label className="text-sm">范围 <select className={inputClass} value={scope} onChange={event => { setScope(event.target.value); if (event.target.value === 'us_stocks') setDataset('daily'); reset() }}><option value="symbol">具体标的或序列</option><option value="us_stocks">全市场美股默认</option></select></label><label className="text-sm">数据集 <select className={inputClass} value={dataset} onChange={event => { setDataset(event.target.value); setProvider(''); reset() }} disabled={scope === 'us_stocks'}>{choices.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>{scope === 'symbol' && <input aria-label="读取路由标的" className={inputClass} value={symbol} placeholder="例如 AAPL.US、000300.SH、DXY" onChange={event => { setSymbol(event.target.value); reset() }} />}</div>
      <label className="text-sm">目标主源 <select className={inputClass} value={provider} onChange={event => { setProvider(event.target.value); reset() }}><option value="">选择支持该数据集的来源</option>{sources.data?.sources.filter(source => source.datasets.includes(dataset)).map(source => <option key={source.name} value={source.name}>{source.display_name}{source.enabled ? '' : '（未启用）'}</option>)}</select></label>
      <div className="flex flex-wrap gap-3"><Button disabled={!provider || (scope === 'symbol' && !symbol) || preview.isPending} onClick={() => preview.mutate()}>预览历史与切换影响</Button>{provider && <Button onClick={() => update({ source_view: 'config', source: provider, dataset, symbol, route: dataset + ':' + (scope === 'us_stocks' ? 'US' : symbol), sync_params: JSON.stringify(symbol ? { symbol } : { all_symbols: true, follow_routes: true, market: 'US', asset_type: 'stock' }) })}>配置、试拉或补齐目标来源</Button>}</div>
      <Notice error={preview.error ?? save.error} />
      {preview.data && <section className="space-y-3"><Records rows={[preview.data]} columns={[["previous_source", "当前读取来源"], ["target_source", "目标来源"], ["affected_entities", "涉及序列"], ["target_entities_with_history", "目标已有历史"], ["first_date", "目标最早日期"], ["last_date", "目标截止日期"]]} />{preview.data.warnings.map(warning => <p key={warning} className="text-sm text-secondary">{warning}</p>)}{!!Object.keys(preview.data.changes).length && <Records rows={Object.entries(preview.data.changes).map(([field, value]) => ({ field: ({ price_basis: '价格调整口径', currency: '币种', unit: '单位', available_fields: '可用字段', scope: '影响范围' } as Record<string, string>)[field] || field, ...(value as ResearchRow), ...(field === 'price_basis' ? { before: basisLabel((value as ResearchRow).before), after: basisLabel((value as ResearchRow).after) } : {}) }))} columns={[["field", "变化项目"], ["before", "切换前"], ["after", "切换后"]]} />}
        {preview.data.requires_acknowledgement && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={acknowledged} onChange={event => setAcknowledged(event.target.checked)} />我已了解上述口径或范围变化</label>}
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={updateSchedule} onChange={event => setUpdateSchedule(event.target.checked)} />同时让自动更新跟随目标主源；已有相同计划不重复，否则创建每日更新</label>
        <Button disabled={!preview.data.can_apply || (preview.data.requires_acknowledgement && !acknowledged) || save.isPending} onClick={() => save.mutate()}>确认保存主源与更新安排</Button>
      </section>}
      {save.isSuccess && <p role="status" className="text-sm text-secondary">主源已保存，当前路由已回读。切换记录和更新安排可在下方与更新任务查看。</p>}
    </div>
    <PagedRecords title="切换记录与恢复" rows={[...(events.data?.events ?? [])].reverse().map(row => ({ ...row, source: row.source || '跟随默认', status_label: row.status === 'prepared' ? '需核对中断状态' : '已保存' }))} columns={[["changed_at", "变更时点"], ["key", "范围"], ["previous_source", "原来源"], ["source", "新来源"], ["status_label", "状态"]]} onSelect={row => setEventId(String(row.id))} />
    {eventId && <div className="flex flex-wrap items-center gap-3"><span className="text-xs text-secondary">已选变更 {eventId}</span><Button disabled={restore.isPending} onClick={() => restore.mutate()}>恢复这次切换前的读取来源</Button></div>}
    {restore.isSuccess && <p role="status" className="text-sm text-secondary">原读取安排已恢复，该次切换新增的更新计划已暂停。</p>}
    <Notice error={restore.error ?? events.error} />
  </section>
}

function SourceEditor({ source }: { source: ResearchSource }) {
  const { params, update } = useSelection()
  const qc = useQueryClient()
  const [config, setConfig] = useState<Record<string, unknown>>(() => {
    const values = Object.fromEntries((source.config_fields ?? []).map(field => [field.name, field.default ?? '']))
    return { ...values, ...source.config }
  })
  const [enabled, setEnabled] = useState(source.enabled)
  const mutation = useMutation({
    mutationFn: () => {
      const values = { ...config }
      for (const field of source.config_fields) {
        if (field.default && typeof field.default === 'object' && typeof values[field.name] === 'string') values[field.name] = JSON.parse(values[field.name] as string)
      }
      return api.pbcioSaveSource(source.name, values, enabled)
    },
    onSuccess: () => {
      setConfig(previous => Object.fromEntries(Object.entries(previous).map(([key, value]) =>
        [key, source.config_fields.some(field => field.name === key && field.secret) && value ? '********' : value],
      )))
      qc.invalidateQueries({ queryKey: QK.pbcioSources })
    },
    onError: actionError,
  })
  return <div className="space-y-4 rounded-lg border border-border p-4">
    <div><h2 className="font-medium">{source.display_name}</h2><p className="mt-1 text-sm text-secondary">{source.description}</p></div>
    {source.issues?.filter(issue => issue.status === 'open').map(issue => <section key={String(issue.id)} className="space-y-2 rounded-lg border border-border p-3"><h3 className="text-sm font-medium">已知数据问题：{String(issue.symbol || issue.dataset)}</h3><p className="text-sm">{String(issue.message)}</p><div className="text-xs text-secondary">已核源端截止 {String(issue.source_latest_date || '—')} · 已发布待同步日期 {Array.isArray(issue.missing_dates) ? issue.missing_dates.join('、') : '—'} · 核验 {String(issue.detected_at || '—')}</div><p className="text-xs text-secondary">{String(issue.handling || '')}</p></section>)}
    <div className="text-sm text-secondary">数据集 {source.datasets.map(dataset => DATASET_LABELS[dataset] || dataset).join('、')}</div>
    {Object.values(source.credential_storage ?? {}).some(storage => storage !== 'unset') && <section className="space-y-2"><h3 className="text-sm font-medium">凭据保存位置</h3><Records rows={Object.entries(source.credential_storage ?? {}).filter(([, storage]) => storage !== 'unset').map(([field, storage]) => ({ field: source.config_fields.find(item => item.name === field)?.label || field, storage: CREDENTIAL_STORAGE[storage] || storage }))} columns={[["field", "凭据字段"], ["storage", "保存位置或引用状态"]]} /></section>}
    <h3 className="text-sm font-medium">各项能力的真实试拉状态</h3><p className="text-xs text-secondary">适配能力与实际账户可用分开显示。点击数据集可准备试拉，未试拉的能力保持待验。</p>
    <div className="max-h-80 overflow-auto"><Records rows={source.datasets.map(dataset => { const row = source.health?.[dataset] || {}; return { ...row, dataset_id: dataset, dataset: DATASET_LABELS[dataset] || dataset, status: STATUS_LABELS[String(row.status)] || row.status || '已适配，尚未真实试拉' } })} columns={[['dataset', '数据集／点击试拉'], ['status', '实际结果'], ['rows_received', '接收记录'], ['checked_at', '检查时点'], ['error', '实际错误']]} onSelect={row => { update({ dataset: String(row.dataset_id), sync_params: '', symbol: '', route: '' }); document.getElementById('pbcio-source-sync')?.scrollIntoView?.({ block: 'start' }) }} /></div>
    {Object.entries(source.health || {}).filter(([, row]) => row.job_id).map(([dataset, row]) => <Link className="mr-4 inline-block text-xs text-accent underline" key={dataset} to={'/research/tasks?job=' + String(row.job_id)}>{DATASET_LABELS[dataset] || dataset} 最近试拉回执 ↗</Link>)}
    <div className="pbcio-form-grid">{source.config_fields.map(field =>
      <label key={field.name} className="flex min-w-0 flex-col gap-1 text-sm">{field.label || field.name}
        <input type={field.secret ? 'password' : typeof field.default === 'boolean' ? 'checkbox' : typeof field.default === 'number' ? 'number' : 'text'} autoComplete="off" className={inputClass}
          checked={typeof field.default === 'boolean' ? config[field.name] === true || config[field.name] === 'true' : undefined}
          value={typeof config[field.name] === 'object' ? JSON.stringify(config[field.name]) : String(config[field.name] ?? '')}
          onChange={event => setConfig(previous => ({ ...previous, [field.name]: typeof field.default === 'boolean' ? event.target.checked : event.target.value }))} />
      </label>)}</div>
    {Object.entries(source.config).filter(([key, value]) => value && (key.endsWith('_env') || key.includes('_keychain_'))).map(([key, value]) => <p key={key} className="text-xs text-secondary">本机凭据引用 {key}：{String(value)}；实际凭据值不展示。</p>)}
    <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} />启用此研究来源</label>
    <div className="flex flex-wrap items-center gap-3">
      <Button onClick={() => mutation.mutate()} disabled={mutation.isPending}>保存配置</Button>
      {mutation.isSuccess && <span role="status" className="text-sm text-secondary">配置已保存</span>}
    </div>
    <SyncForm key={source.name + ':' + (params.get('dataset') || '')} fixedSource={source.name} />
  </div>
}

export function SyncForm({ fixedSource }: { fixedSource?: string }) {
  const { params, update } = useSelection()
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
  usePageContext({ page: '数据管理 / 取数与更新配置', domain: '数据管理', dataset: selectedDataset, symbol, start_date: start, end_date: end, filters: { source: sourceName, all_symbols: allSymbols, priority, additional_params: safeExtra() } }, !!sourceName)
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
      <label className="text-sm">数据集 <select className={inputClass} value={selectedDataset} onChange={event => setDataset(event.target.value)}>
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
    <label className="block text-sm">附加参数<textarea aria-label="附加同步参数" value={additional} onChange={event => setAdditional(event.target.value)} className={inputClass + ' mt-1 block min-h-20 w-full font-mono'} /></label>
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

