import { lazy, Suspense, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, pbcioFirstSuccessUrl } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { ResearchRow } from '@/lib/pbcioTypes'
import { DailyReminders } from './Reminders'
import { StrategyDashboard } from './StrategyDashboard'
import { Button, inputClass, LineChart, Metrics, Notice, PagedRecords, Records, ResearchHeader, Tabs, actionError, formatNumber, statusLabel, usePageContext, useSelection } from './ui'
import { researchLink } from './researchLinks'

const Screener = lazy(() => import('@/pages/Screener').then(module => ({ default: module.Screener })))
const Monitor = lazy(() => import('@/custom/monitor/Page').then(module => ({ default: module.Monitor })))
const Paper = lazy(() => import('@/custom/paper/Page').then(module => ({ default: module.Paper })))
const Signals = lazy(() => import('@/custom/signals/Page').then(module => ({ default: module.Signals })))
const Lots = lazy(() => import('@/custom/lots/Page').then(module => ({ default: module.Lots })))

const ACCOUNT_KINDS: Record<string, string> = { legacy_active_tracker: '原在用跟踪账', legacy_engine_exercise: '共享研究演练账', legacy_manual_positions: '原人工头寸账', legacy_research_curve: '原研究曲线', archived_display_cache: '历史页面缓存（非账户）' }
const EXECUTION_POLICIES: Record<string, string> = { original_topk_drop_simulation: '原十股模拟换仓规则', observe_only: '仅观察，不自动记账', manual_mark_only: '人工头寸估值', legacy_cron_research: '旧定时研究输出', research_only: '仅研究回放', archive_only: '只读归档' }
const DPM_DECISIONS = new Map([['confirm', '采纳'], ['reject', '不采纳'], ['defer', '暂缓']])

function DPMDecision({ runs, canRecord }: { runs: ResearchRow[]; canRecord: boolean }) {
  const query = useQuery({ queryKey: ['pbcio', 'dpmDecisions'], queryFn: api.pbcioQuantAcknowledgements, refetchInterval: 15000 })
  const [chosen, setChosen] = useState('')
  const [symbols, setSymbols] = useState('')
  const [note, setNote] = useState('')
  const qc = useQueryClient()
  const eligible = runs.filter(run => run.strategy_id === 'DPM' && run.mode === 'infer' && run.status === 'succeeded')
  const id = chosen || String(eligible[0]?.id || '')
  const save = useMutation({ mutationFn: (decision: string) => api.pbcioQuantAcknowledge({ run_id: id, decision, selected_symbols: symbols.split(/[,，\s]+/).filter(Boolean), note, client_request_id: crypto.randomUUID() }), onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioRoot }), onError: actionError })
  return <section className="space-y-3 rounded-lg border border-border p-4"><h3 className="font-medium">DPM 人工决定与留痕</h3>
    {canRecord ? <>
    <p className="text-xs text-secondary">选择当期真实推理结果，记录对信号的决定。此操作形成确认台账，持仓仍以人工成交记录为准。</p>
    <select aria-label="DPM信号运行" className={inputClass} value={id} onChange={event => setChosen(event.target.value)}><option value="">选择实际成功推理</option>{eligible.map(run => <option key={String(run.id)} value={String(run.id)}>{String(run.finished_at || run.created_at)} · {String(run.id)}</option>)}</select>
    <input aria-label="DPM选定标的" className={inputClass + ' w-full'} placeholder="当期信号列表中的代码，以逗号分隔；暂缓可留空" value={symbols} onChange={event => setSymbols(event.target.value)} />
    <textarea aria-label="DPM决定说明" className={inputClass + ' w-full'} placeholder="人工判断或暂缓原因" value={note} onChange={event => setNote(event.target.value)} />
    <div className="flex flex-wrap gap-2">{[['confirm', '确认所选研究信号'], ['reject', '不采纳本期信号'], ['defer', '暂缓决定']].map(([decision, label]) => <Button key={decision} disabled={!id || save.isPending} onClick={() => save.mutate(decision)}>{label}</Button>)}</div>
    </> : <p className="text-sm text-secondary">这里显示历史决定。配置本地策略运行入口后可以记录新决定。</p>}
    <Notice error={query.error} loading={query.isLoading} />
    <Records rows={query.data?.acknowledgements ?? []} columns={[
      ['created_at', '记录时点'], ['decision', '决定'], ['selected_symbols', '选定标的'],
      ['input_as_of', '输入截止'], ['signal_hash', '信号校验'], ['note', '判断说明'], ['test_only', '记录类型'],
    ]} renderers={{
      decision: row => DPM_DECISIONS.get(String(row.decision)) ?? '—',
      test_only: row => row.test_only === true ? '验收演练' : row.test_only === false ? '研究记录' : '—',
    }} />
  </section>
}

function QuantPaperView({ paper, scope }: { paper: ResearchRow; scope: string }) {
  const positions = (Array.isArray(paper.positions) ? paper.positions : []).map((row: ResearchRow) => ({ ...row, symbol: row.symbol ?? row.code ?? row.ts_code, close: row.close ?? row.latest_price, weight_pct: typeof row.weight === 'number' ? (row.weight * 100).toFixed(2) + '%' : row.weight }))
  const nav = Array.isArray(paper.nav_history) ? paper.nav_history as ResearchRow[] : []
  const trades = (Array.isArray(paper.trades) ? paper.trades as ResearchRow[] : []).map(row => ({ ...row, symbol: row.symbol ?? row.code ?? row.ts_code, side: row.side ?? row.action ?? row.type }))
  const pending = paper.pending && !Array.isArray(paper.pending) && typeof paper.pending === 'object' ? paper.pending as ResearchRow : null
  const legacyHistory = String(paper.kind || '').includes('legacy') || paper.historical_authenticity === 'as_reported_unverified'
  return <div className="space-y-3">
    <Records rows={[{ cash: paper.cash, initial_capital: paper.initial_capital, as_of: paper.as_of, trades: paper.trade_count ?? trades.length, kind: paper.kind }]} columns={[['kind', '模拟口径'], ['as_of', '组合日'], ['initial_capital', '初始资金'], ['cash', '现金'], ['trades', '成交笔数']]} />
    {!!nav.length && (legacyHistory ? <details><summary className="cursor-pointer text-sm">原来源历史曲线（按源保留，未作已核账户绩效）</summary><p className="text-xs text-secondary">{String(paper.nav_basis || paper.historical_authenticity || '历史生成及逐日成交链尚未完整核实')}</p><LineChart rows={nav} field="nav" scope={scope + '-nav'} unit="源记录净值，依原始定义" /></details> : <LineChart rows={nav} field="nav" scope={scope + '-nav'} unit="本次研究模拟净值" />)}
    {!!positions.length && <><h3 className="text-sm font-medium">模拟持仓</h3><Records rows={positions} columns={[['symbol', '代码'], ['name', '名称'], ['shares', '数量'], ['weight_pct', '权重'], ['cost', '成本'], ['close', '收盘']]} /></>}
    {!!trades.length && <details><summary className="cursor-pointer text-sm font-medium">成交记录</summary><Records rows={trades} columns={[['date', '日期'], ['symbol', '标的'], ['side', '方向'], ['shares', '股数'], ['price', '价格'], ['reason', '原因']]} /></details>}
    {Array.isArray(paper.pending) && !!paper.pending.length && <Records rows={paper.pending} columns={[['date', '日期'], ['symbol', '标的'], ['side', '方向'], ['reason', '未成交原因']]} />}
    {pending && <><h3 className="text-sm font-medium">待下一可用交易时点撮合</h3><Records rows={[{ ...pending, targets: pending.target_weights && typeof pending.target_weights === 'object' ? Object.keys(pending.target_weights).length : '—' }]} columns={[['signal_date', '信号日'], ['available_on', '实际可用日'], ['targets', '目标数量'], ['model_version', '模型'], ['input_version', '输入版本']]} /></>}
  </div>
}

function LegacyAccounts() {
  const query = useQuery({ queryKey: ['pbcio', 'accounts'], queryFn: api.pbcioQuantAccounts, refetchInterval: 30000 })
  const [selected, setSelected] = useState('')
  const detail = useQuery({ queryKey: ['pbcio', 'account', selected], queryFn: () => api.pbcioQuantAccount(selected), enabled: !!selected })
  const account = detail.data?.account
  const paper = account?.paper as ResearchRow | undefined
  usePageContext({ page: '策略研究 / 跟踪监控 / 原台账', domain: '策略研究', dataset: 'quant_accounts', filters: { account_id: selected } }, !!selected)
  return <section className="space-y-3 rounded-lg border border-border p-4"><h2 className="font-medium">原在用台账与研究演练账户</h2>
    <p className="text-xs text-secondary">不同来源独立保留，不合并资金。研究曲线、旧页面缓存与实际已记账状态分开标识。正式接管 {query.data?.formal_enabled ? '已启用' : '尚未启用，当前只读验收'}。</p>
    <Notice error={query.error ?? detail.error} loading={query.isLoading} />
    <Records rows={query.data?.accounts ?? []} columns={[['name', '来源名称'], ['strategies', '策略'], ['account_kind', '台账类型'], ['execution_policy', '原运行口径']]} onSelect={row => setSelected(String(row.id))} renderers={{
      strategies: row => Array.isArray(row.strategies) ? row.strategies.join('、') || '—' : String(row.strategies || '—'),
      account_kind: row => ACCOUNT_KINDS[String(row.account_kind)] || String(row.account_kind || '—'),
      execution_policy: row => EXECUTION_POLICIES[String(row.execution_policy)] || String(row.execution_policy || '—'),
    }} />
    <details><summary className="cursor-pointer text-xs text-secondary">来源类型与原始运行参数</summary><Records rows={query.data?.accounts ?? []} columns={[['id', '来源编号'], ['account_kind', '原类型'], ['execution_policy', '原执行口径']]} /></details>
    {account && <><h3 className="font-medium">{String(account.name)}</h3>{(Array.isArray(account.assumptions) ? account.assumptions : []).map((text, index) => <p key={index} className="text-xs text-secondary">{String(text)}</p>)}
      {paper && <><Records rows={[paper]} columns={[['as_of', '源截止日'], ['cash', '源现金或推算值'], ['cash_basis', '现金依据'], ['equity', '含现金权益'], ['nav_basis', '原净值定义']]} /><QuantPaperView paper={paper} scope={selected} /></>}
      {Array.isArray(account.history_runs) && account.history_runs.map((row: ResearchRow) => <details key={String(row.run_id)}><summary className="cursor-pointer text-sm">{String(row.label)} · {String(row.rows)} 条原始历史</summary><QuantHistory id={String(row.run_id)} /></details>)}
    </>}
  </section>
}

function QuantRunView({ id }: { id: string }) {
  const query = useQuery({ queryKey: ['pbcio', 'quantRun', id], queryFn: () => api.pbcioQuantRunDetail(id), refetchInterval: state => ['queued', 'running'].includes(String(state.state.data?.run.status || 'queued')) ? 5000 : false })
  const run = query.data?.run
  const result = run?.result as ResearchRow | undefined
  usePageContext({ page: '策略研究 / 运行任务', domain: '策略研究', symbol: String(run?.strategy_id || ''), dataset: 'quant_runs', filters: { run_id: id, strategy_id: String(run?.strategy_id || '') } })
  return <section className="space-y-3 rounded-lg border border-border p-4"><h2 className="font-medium">任务 {id}</h2><Notice error={query.error} loading={query.isLoading} />
    <Records rows={run ? [{ ...run, input_as_of: result?.input_as_of, model_version: result?.model_version }] : []} columns={[['strategy_id', '策略'], ['mode', '任务'], ['status', '状态'], ['error', '说明'], ['input_as_of', '输入截止'], ['model_version', '模型']]} />
    {!!result?.paper && <QuantPaperView paper={result.paper as ResearchRow} scope={id} />}
    {!!result?.metrics && <Records rows={Object.entries(result.metrics as ResearchRow).map(([field, value]) => ({ field, value }))} columns={[['field', '验证指标'], ['value', '实际结果']]} />}
    {!!result?.validation && <Records rows={[result.validation as ResearchRow]} columns={[['status', '验证状态'], ['signal_date', '验证日'], ['signal_count', '信号数'], ['input_version', '输入版本']]} />}
    {run?.status === 'succeeded' && <QuantHistory id={id} />}
  </section>
}

function QuantHistory({ id }: { id: string }) {
  const [open, setOpen] = useState(false)
  const [kind, setKind] = useState('signals')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [symbol, setSymbol] = useState('')
  const [offset, setOffset] = useState(0)
  const params = { kind, start, end, symbol, offset, limit: 100 }
  const query = useQuery({ queryKey: ['pbcio', 'quantHistory', id, params], queryFn: () => api.pbcioQuantHistory(id, params) })
  const rows = (query.data?.rows ?? []).map(row => ({ ...row, date: row.date ?? row[query.data?.date_field || 'date'], symbol: row.symbol ?? row.code ?? row.ts_code, side: row.side ?? row.action ?? row.type }))
  usePageContext({ page: '策略研究 / 完整历史查询', domain: '策略研究', symbol, start_date: start, end_date: end, dataset: 'quant_history', filters: { run_id: id, kind, offset } }, open, 2)
  return <details className="space-y-3" open={open} onToggle={event => setOpen(event.currentTarget.open)}><summary className="cursor-pointer font-medium">完整历史信号、成交与净值查询</summary>
    <Tabs value={kind} choices={[['signals', '信号'], ['trades', '模拟成交'], ['nav', '净值']]} onChange={value => { setKind(value); setOffset(0) }} />
    <div className="flex flex-wrap gap-3"><label className="text-sm">起始 <input type="date" className={inputClass} value={start} onChange={event => { setStart(event.target.value); setOffset(0) }} /></label><label className="text-sm">截止 <input type="date" className={inputClass} value={end} onChange={event => { setEnd(event.target.value); setOffset(0) }} /></label><input className={inputClass} placeholder="筛选标的代码" value={symbol} onChange={event => { setSymbol(event.target.value); setOffset(0) }} /></div>
    <Notice error={query.error} loading={query.isLoading} /><p className="text-xs text-secondary">过滤后共 {query.data?.total ?? 0} 行 · 第 {offset / 100 + 1} 页 · 完整来源 {String(query.data?.complete_source ?? '—')}</p>
    <Records rows={rows} columns={kind === 'nav' ? [['date', '日期'], ['nav', '净值'], ['equity', '权益'], ['cash', '现金']] : kind === 'trades' ? [['date', '日期'], ['symbol', '标的'], ['side', '方向'], ['shares', '数量'], ['price', '价格']] : [['date', '日期'], ['symbol', '标的'], ['name', '名称'], ['score', '评分'], ['weight', '权重']]} />
    <div className="flex gap-2"><Button disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 100))}>上一页</Button><Button disabled={!query.data?.has_more} onClick={() => setOffset(offset + 100)}>下一页</Button></div>
  </details>
}

export function Strategies() {
  const { params, update } = useSelection()
  const tab = params.get('tab') || 'local'
  const id = params.get('strategy') || 'V6'
  const [date, setDate] = useState('')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [dailyTimes, setDailyTimes] = useState<Record<string, string>>({})
  const [trainingTimes, setTrainingTimes] = useState<Record<string, string>>({})
  const [trainingDays, setTrainingDays] = useState<Record<string, number>>({})
  const [trainingRules, setTrainingRules] = useState<Record<string, string>>({})
  const [modelRun, setModelRun] = useState('')
  const qc = useQueryClient()
  const query = useQuery({ queryKey: QK.pbcioQuant, queryFn: api.pbcioQuant, refetchInterval: 15000 })
  const runs = useQuery({ queryKey: QK.pbcioQuantRuns, queryFn: api.pbcioQuantRuns, refetchInterval: 5000 })
  const overview = query.data?.strategies.find(item => item.id === id)
  const detail = useQuery({
    queryKey: QK.pbcioQuantStrategy(id), queryFn: () => api.pbcioQuantStrategy(id),
    enabled: tab === 'local' && !!overview, refetchInterval: 15000,
  })
  const selected = detail.data ?? overview
  const canRun = selected?.runner_configured !== false
  const scheduleLoaded = !!detail.data && !detail.isError
  const dailyPlan = (selected?.schedule || {}) as ResearchRow
  const trainingPlan = (selected?.training_schedule || {}) as ResearchRow
  const clock = (plan: ResearchRow, fallback: string) => plan.hour == null ? fallback : String(plan.hour).padStart(2, '0') + ':' + String(plan.minute ?? 0).padStart(2, '0')
  const scheduleTime = dailyTimes[id] || clock(dailyPlan, '19:00')
  const trainingTime = trainingTimes[id] || clock(trainingPlan, '08:05')
  const trainingDay = trainingDays[id] || Number(trainingPlan.day || 1)
  const trainingRule = trainingRules[id] || String(trainingPlan.rule || 'first_saturday')
  const submit = useMutation({
    mutationFn: (mode: string) => api.pbcioQuantRun({
      strategy_id: id, mode, ...(date ? { date } : {}),
      ...(start ? { start_date: start } : {}), ...(end ? { end_date: end } : {}),
    }),
    onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioRoot }), onError: actionError,
  })
  const schedule = useMutation({
    mutationFn: ({ enabled, training = false }: { enabled: boolean; training?: boolean }) => {
      const saved = training ? trainingPlan : dailyPlan
      const time = enabled ? (training ? trainingTime : scheduleTime) : clock(saved, training ? '08:05' : '19:00')
      const [hour, minute] = time.split(':').map(Number)
      return api.pbcioQuantSchedule(id, { enabled, hour, minute, ...(training ? { day: enabled ? trainingDay : Number(saved.day || 1), rule: enabled ? trainingRule : String(saved.rule || 'first_saturday') } : {}) }, training)
    }, onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioRoot }), onError: actionError,
  })
  const model = useMutation({
    mutationFn: (operation: 'activate' | 'rollback') => api.pbcioQuantModel(id, operation, modelRun),
    onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioRoot }), onError: actionError,
  })
  const candidates = (Array.isArray(selected?.model_candidates) ? selected.model_candidates : []) as ResearchRow[]
  const signalRows = (Array.isArray(selected?.latest_signals) ? selected.latest_signals : []).map(row => {
    const symbol = String(row.symbol ?? row.code ?? row.ts_code ?? '')
    return { ...row, instrument: row.name ? String(row.name) + (symbol ? ' · ' + symbol : '') : symbol || '未标识',
      score_display: typeof row.score === 'number' ? formatNumber(row.score, 4) : row.score,
      weight_pct: typeof row.weight === 'number' ? (row.weight * 100).toFixed(2) + '%' : row.weight,
      date: row.date ?? row.signal_date }
  })
  const [runId, setRunId] = useState('')
  return <>
    <ResearchHeader title="策略库" path="策略研究 / 策略库" context={{
      domain: '策略研究', symbol: id, dataset: 'quant_strategy', filters: {
        strategy_id: id, tab, date, start_date: start, end_date: end, run_id: runId,
        runner_configured: !!selected && canRun,
      },
    }} />
    <div className="pbcio-body space-y-5">
      <Tabs value={tab} choices={[['local', '本地量化策略'], ['screening', '选股与信号策略']]} onChange={value => update({ tab: value })} />
      {tab === 'screening' ? <Suspense fallback={<Notice loading />}><div className="[&>header]:hidden"><Screener /></div></Suspense> : <>
        <Notice error={query.error} loading={query.isLoading} />
        <StrategyDashboard onSelect={strategyId => update({ strategy: strategyId })} />
        <Records rows={query.data?.strategies ?? []} columns={[['name', '策略'], ['id', 'ID'], ['status', '状态'], ['input_as_of', '输入截止'], ['model_version', '模型版本'], ['reason', '说明']]} onSelect={row => update({ strategy: String(row.id) })} />
        {selected && <section className="space-y-4 rounded-lg border border-border p-4">
          <h2 className="font-semibold">{selected.name === selected.id ? selected.name : selected.name + ' · ' + selected.id}</h2>
          {selected.reason && <p className="text-sm text-secondary">{selected.reason}</p>}
          <Notice error={detail.error} loading={detail.isLoading} />
          <Metrics items={[
            { label: '运行状态', value: statusLabel(selected.status) },
            { label: canRun ? '最近输入截止' : '归档输入截止', value: selected.input_as_of || '—' },
            { label: canRun ? '最近模型版本' : '归档模型版本', value: <code className="text-sm" title={selected.model_version}>{selected.model_version && selected.model_version.length > 24 ? selected.model_version.slice(0, 14) + '…' + selected.model_version.slice(-6) : selected.model_version || '—'}</code>, note: '完整版本见下方模型记录' },
            ...(!canRun && selected.last_inference_health ? [{ label: '上次推理结果', value: statusLabel(selected.last_inference_health) }] : []),
          ]} />
          {canRun && <>
          <div className="flex flex-wrap gap-3">
            <label className="text-sm">目标日期 <input type="date" className={inputClass} value={date} onChange={event => setDate(event.target.value)} /></label>
            <Button disabled={submit.isPending} onClick={() => submit.mutate('infer')}>按有效输入生成信号</Button>
            <Button disabled={submit.isPending} onClick={() => submit.mutate('refresh')}>刷新策略输入</Button>
          </div>
          <div className="flex flex-wrap gap-3">
            <label className="text-sm">回放起始 <input type="date" className={inputClass} value={start} max={end || undefined} onChange={event => setStart(event.target.value)} /></label>
            <label className="text-sm">回放截止 <input type="date" className={inputClass} value={end} min={start || undefined} onChange={event => setEnd(event.target.value)} /></label>
            <Button disabled={submit.isPending} onClick={() => submit.mutate('replay')}>历史回放</Button>
          </div>
          {submit.isSuccess && <p role="status" className="text-sm text-secondary">任务已提交，下面显示执行状态与实际结果。</p>}
          </>}
          <p className="text-xs text-secondary">此处按页预览最新信号，完整来源记录从运行任务进入“完整历史信号、成交与净值查询”。{signalRows.some(row => !row.date) ? ' 源未提供逐条信号日的记录保留空值，不能把输入截止直接当信号日。' : ''}</p>
          <PagedRecords key={id} title="最近信号预览" rows={signalRows} columns={[['instrument', '标的及代码'], ['score_display', '评分'], ['weight_pct', '权重'], ['date', '源报信号日']]} />
          {selected.paper && <QuantPaperView paper={selected.paper} scope={id} />}
          {id === 'DPM' && <DPMDecision runs={runs.data?.runs ?? []} canRecord={canRun} />}
          <details className="space-y-3 rounded-md border border-border p-3"><summary className="cursor-pointer text-sm font-medium">持续更新与模型版本</summary>
            <p className="text-xs text-secondary">信号运行会先检查并刷新原策略所需输入。HALT 时保留持仓和现金，暂停买卖。</p>
            <div className="flex flex-wrap items-center gap-3"><label className="text-sm">每日运行时点（北京时间） <input type="time" value={scheduleLoaded ? scheduleTime : ''} disabled={!scheduleLoaded} className={inputClass} onChange={event => setDailyTimes(previous => ({ ...previous, [id]: event.target.value }))} /></label>
              <Button disabled={!scheduleLoaded || !canRun || schedule.isPending} onClick={() => schedule.mutate({ enabled: true })}>启用日常运行</Button><Button disabled={!scheduleLoaded || schedule.isPending || (!canRun && dailyPlan.enabled !== true)} onClick={() => schedule.mutate({ enabled: false })}>暂停日常运行</Button></div>
            {scheduleLoaded && <Records rows={[
              { name: '信号日常运行', enabled: dailyPlan.enabled, calendar: 'A 股交易日', time: clock(dailyPlan, '—'), next: selected.next_daily_at?.slice(0, 16).replace('T', ' ') },
              { name: '候选模型月度训练', enabled: trainingPlan.enabled, calendar: trainingPlan.rule === 'day_of_month' ? '每月' + String(trainingPlan.day || 1) + '日' : '每月首个周六', time: clock(trainingPlan, '—') },
            ]} columns={[['name', '任务'], ['enabled', '启用'], ['calendar', '日历'], ['time', '时点（北京时间）'], ['next', '下次日更（北京时间）']]} />}
            {['V3', 'V6', 'T5'].includes(id) && <>
              <div className="flex flex-wrap items-center gap-3"><Button disabled={!canRun || submit.isPending} onClick={() => submit.mutate('train')}>按原训练规则生成候选模型</Button>
                <label className="text-sm">训练日历 <select value={scheduleLoaded ? trainingRule : ''} disabled={!scheduleLoaded} className={inputClass} onChange={event => setTrainingRules(previous => ({ ...previous, [id]: event.target.value }))}><option value="first_saturday">每月首个周六</option><option value="day_of_month">每月指定日期</option></select></label>
                {scheduleLoaded && trainingRule === 'day_of_month' && <label className="text-sm">每月 <input type="number" min={1} max={28} value={trainingDay} className={inputClass + ' w-16'} onChange={event => setTrainingDays(previous => ({ ...previous, [id]: Number(event.target.value) }))} /> 日</label>}
                <label className="text-sm">训练时点（北京时间） <input type="time" value={scheduleLoaded ? trainingTime : ''} disabled={!scheduleLoaded} className={inputClass} onChange={event => setTrainingTimes(previous => ({ ...previous, [id]: event.target.value }))} /></label>
                <Button disabled={!scheduleLoaded || !canRun || schedule.isPending} onClick={() => schedule.mutate({ enabled: true, training: true })}>启用月度候选训练</Button><Button disabled={!scheduleLoaded || schedule.isPending || (!canRun && trainingPlan.enabled !== true)} onClick={() => schedule.mutate({ enabled: false, training: true })}>暂停月度候选训练</Button></div>
              <p className="text-xs text-secondary">候选经输入和信号验证后才可发布。训练任务不会覆盖当前使用模型。</p>
              <Records rows={candidates} columns={[['run_id', '候选任务'], ['sha256', '模型校验'], ['created_at', '创建']]} onSelect={row => setModelRun(String(row.run_id))} />
              <div className="flex flex-wrap gap-3"><input aria-label="候选训练任务 ID" className={inputClass + ' min-w-60'} placeholder="选择已通过验证的候选任务" value={modelRun} onChange={event => setModelRun(event.target.value)} />
                <Button disabled={!canRun || model.isPending || !modelRun} onClick={() => model.mutate('activate')}>发布已验证候选</Button><Button disabled={!canRun || model.isPending} onClick={() => model.mutate('rollback')}>回退上个模型</Button></div>
            </>}
          </details>
        </section>}
        {runId && <QuantRunView id={runId} />}
        <PagedRecords title="最近运行记录" rows={(runs.data?.runs ?? []).filter(row => !id || row.strategy_id === id)} columns={[['id', '任务'], ['strategy_id', '策略'], ['mode', '类型'], ['status', '状态'], ['started_at', '开始'], ['finished_at', '结束'], ['error', '错误']]} onSelect={row => setRunId(String(row.id))} />
      </>}
    </div>
  </>
}

export function Tracking() {
  const { params, update } = useSelection()
  const tab = params.get('tab') || 'local'
  const query = useQuery({ queryKey: QK.pbcioQuantRuns, queryFn: api.pbcioQuantRuns, refetchInterval: 5000 })
  const components = { monitor: Monitor, paper: Paper, signals: Signals, lots: Lots }
  const Component = components[tab as keyof typeof components]
  const [expanded, setExpanded] = useState<ResearchRow | null>(null)
  return <>
    <ResearchHeader title="跟踪监控" path="策略研究 / 跟踪监控" context={{ domain: '策略研究', dataset: 'quant_runs', filters: { tab } }} />
    <div className="pbcio-body space-y-5">
      <Tabs value={tab} choices={[['local', '本地策略运行'], ['monitor', '监控规则'], ['signals', '信号库'], ['paper', '模拟盘'], ['lots', '持仓提醒']]} onChange={value => update({ tab: value })} />
      {tab === 'local' ? <>
        <LegacyAccounts />
        <Notice error={query.error} loading={query.isLoading} />
        {expanded && <QuantRunView id={String(expanded.id)} />}
        <PagedRecords title="最近策略运行" rows={query.data?.runs ?? []} columns={[['id', '任务'], ['strategy_id', '策略'], ['status', '状态'], ['finished_at', '结束时点'], ['error', '说明']]} onSelect={setExpanded} />
      </> : Component && <>{tab === 'monitor' && <DailyReminders />}<Suspense fallback={<Notice loading />}><div className="[&>header]:hidden"><Component /></div></Suspense></>}
    </div>
  </>
}

export function Overview() {
  const { params, update } = useSelection()
  const tab = params.get('tab') || 'work'
  const coverage = useQuery({ queryKey: QK.pbcioCoverage, queryFn: api.pbcioCoverage, refetchInterval: 30000 })
  const quant = useQuery({ queryKey: QK.pbcioQuant, queryFn: api.pbcioQuant, refetchInterval: 30000 })
  const favorites = useQuery({ queryKey: QK.pbcioFavorites, queryFn: api.pbcioFavorites })
  const usDirectory = useQuery({ queryKey: QK.pbcioCatalog({ market: 'US', asset_type: 'stock', limit: 1 }), queryFn: () => api.pbcioCatalog({ market: 'US', asset_type: 'stock', limit: 1 }), refetchInterval: 60000 })
  const fundCatalog = useQuery({ queryKey: QK.pbcioCatalog({ market: 'CN', asset_type: 'fund', limit: 1 }), queryFn: () => api.pbcioCatalog({ market: 'CN', asset_type: 'fund', limit: 1 }), refetchInterval: 60000 })
  const jobs = useQuery({ queryKey: QK.pbcioJobs, queryFn: api.pbcioJobs, refetchInterval: 15000 })
  const samples = useQuery({ queryKey: QK.pbcioSamples, queryFn: api.pbcioSamples })
  const firstSuccessUrl = pbcioFirstSuccessUrl(samples.data?.active_bundle_id)
  const datasets = coverage.data?.datasets ?? []
  const usDaily = datasets.find(row => row.dataset === 'daily' && row.source === 'yahoo')
  const failures = (jobs.data?.jobs ?? []).filter(row => ['failed', 'partial'].includes(row.status) || !!row.error)
  const assets = [
    { name: '股票与指数', path: '/research/stocks', detail: '美股挂牌目录 ' + (usDirectory.data?.total?.toLocaleString() || '读取中') + ' 项 · 历史与缺口见数据覆盖' + (usDaily?.last_date ? ' · ' + usDaily.last_date : '') },
    { name: '债券与利差', path: '/research/bonds', detail: '国债、政策债和信用曲线 · 同口径利差' },
    { name: '外汇与商品', path: '/research/fx', detail: '人民币、美元指数 · 黄金、白银和原油' },
    { name: '公募基金', path: '/research/funds', detail: fundCatalog.data ? fundCatalog.data.total.toLocaleString() + ' 项基金登记档案 · 分类、经理与净值' : '基金目录、经理任职与披露资料' },
  ]
  return <>
    <ResearchHeader title="总览" path="总览 / 工作总览" context={{ page_id: 'overview.home', action_ids: [], domain: '总览', dataset: 'overview' }} />
    <div className="pbcio-body space-y-5">
      <Tabs value={tab} choices={[['work', '工作总览'], ['watch', '我的关注']]} onChange={value => update({ tab: value })} />
      <Link
        to={firstSuccessUrl}
        aria-label="打开离线样本研究"
        className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-accent/30 bg-accent/[0.06] p-4 hover:bg-accent/[0.10]"
      >
        <div className="min-w-0">
          <div className="text-sm font-semibold text-foreground">离线样本研究</div>
          <p className="mt-1 text-xs text-secondary">无需私人密钥或 AI，先查看内置演示数据中的 600519.SH 日线、来源、截止日和价格口径。</p>
        </div>
        <span className="rounded-full bg-accent/15 px-2.5 py-1 text-xs font-medium text-accent">开始研究 ↗</span>
      </Link>
      <Notice error={coverage.error ?? quant.error} loading={coverage.isLoading} />
      {tab === 'watch' ? <>
        <h2 className="font-medium">跨市场关注</h2>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{favorites.data?.symbols.map(symbol => <FavoriteResearchLink key={symbol} symbol={symbol} />)}</div>
        {!favorites.isLoading && !favorites.data?.symbols.length && <Notice empty="尚无跨市场关注。可在股票和指数研究页加入关注，再从这里返回同一研究对象。" />}
        <Link className="text-sm text-accent underline" to="/watchlist">在用 A 股自选分组</Link>
      </> : <>
        <h2 className="font-medium">资产研究</h2>
        <div className="grid gap-3 sm:grid-cols-2">{assets.map(asset => <Link key={asset.name} to={asset.path} className="space-y-2 rounded-lg border border-border bg-surface p-4 hover:bg-overlay"><div className="font-semibold">{asset.name} ↗</div><p className="text-xs text-secondary">{asset.detail}</p></Link>)}</div>
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border p-4"><div><h2 className="font-medium">待处理事项</h2><p className="mt-1 text-sm text-secondary">最近 {jobs.data?.jobs.length ?? 0} 项更新中有 {failures.length} 项失败或部分完成</p></div><Link className="text-sm text-accent underline" to="/research/tasks">查看任务与重试 ↗</Link></div>
        <h2 className="font-medium">六套量化策略</h2>
        <Records rows={quant.data?.strategies ?? []} columns={[['name', '策略'], ['status', '状态'], ['input_as_of', '数据截止'], ['reason', '需处理事项']]} />
        <div className="flex flex-wrap gap-4 text-sm"><Link className="text-accent underline" to="/research/strategies">进入策略库 ↗</Link><Link className="text-accent underline" to="/research/coverage">核对完整数据覆盖 ↗</Link></div>
      </>}
    </div>
  </>
}

function FavoriteResearchLink({ symbol }: { symbol: string }) {
  const params = { q: symbol, limit: 10 }
  const query = useQuery({ queryKey: QK.pbcioCatalog(params), queryFn: () => api.pbcioCatalog(params), staleTime: 300000 })
  const entity = query.data?.items.find(row => row.symbol === symbol)
  return entity ? <Link className="space-y-2 rounded-lg border border-border bg-surface p-4 hover:bg-overlay" to={researchLink(entity)}><div className="text-sm font-medium">{entity.name}</div><div className="text-xs text-secondary">{symbol} · {entity.market} ↗</div></Link> : <div className="rounded-lg border border-border p-4 text-sm text-secondary">{symbol} · {query.isLoading ? '正在读取档案…' : '登记资料待核'}</div>
}
