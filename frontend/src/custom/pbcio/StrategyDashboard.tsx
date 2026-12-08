import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { QuantDashboardCurvePoint, QuantDashboardStrategy, ResearchRow } from '@/lib/pbcioTypes'
import { ComparisonChart, Metrics, Notice, Records, formatNumber, inputClass, statusLabel } from './ui'

const modeLabel: Record<string, string> = {
  infer: '生成信号',
  refresh: '更新输入',
  replay: '历史回放',
  train: '训练候选',
  activate: '启用候选',
  rollback: '恢复模型',
}

const shortTime = (value: unknown) => typeof value === 'string' && value
  ? value.slice(0, 16).replace('T', ' ')
  : '—'

function DrawdownBars({ rows }: { rows: QuantDashboardStrategy[] }) {
  const available = rows.filter(row => row.curve?.available === true)
  const maximum = Math.max(1, ...available.map(row => Math.abs(Number(row.curve?.max_drawdown_pct || 0))))
  return <section aria-label="策略最大回撤对比" className="space-y-3 rounded-lg border border-border p-4">
    <div><h3 className="font-medium">风险对比：最大回撤</h3><p className="mt-1 text-xs text-secondary">由各来源自身连续净值计算，只比较风险幅度，不合并资金。</p></div>
    <div className="space-y-3">
      {available.map(row => {
        const value = Number(row.curve?.max_drawdown_pct || 0)
        return <div key={row.id} className="grid grid-cols-[5.5rem_1fr_5rem] items-center gap-3 text-sm">
          <span className="font-medium">{row.name}</span>
          <div className="h-2.5 overflow-hidden rounded-full bg-elevated"><div className="h-full rounded-full bg-danger/75" style={{ width: Math.max(2, Math.abs(value) / maximum * 100) + '%' }} /></div>
          <span className="pbcio-cell-number text-right text-danger">{formatNumber(value, 2)}%</span>
        </div>
      })}
    </div>
    {!available.length && <p className="text-sm text-secondary">暂无两日以上连续曲线，等待日更后形成可计算回撤。</p>}
  </section>
}

function SignalChangePanel({ rows }: { rows: QuantDashboardStrategy[] }) {
  const available = rows.filter(row => row.signal_change?.available === true)
  const [chosen, setChosen] = useState('')
  const selected = available.find(row => row.id === chosen) || available[0]
  const change = selected?.signal_change as ResearchRow | undefined
  const changes = Array.isArray(change?.changes) ? change.changes as ResearchRow[] : []
  const entrants = Array.isArray(change?.entrants) ? change.entrants as ResearchRow[] : []
  const exits = Array.isArray(change?.exits) ? change.exits as ResearchRow[] : []
  const maximum = Math.max(0.0001, ...changes.map(row => Math.abs(Number(row.delta_weight || 0))))
  const basis = change?.basis === 'positive_target_weights' ? '按实际目标权重' : change?.basis === 'top_scores' ? '按评分前20名' : '按原始信号记录'
  const hasWeights = change?.basis === 'positive_target_weights'
  const weight = (value: unknown) => typeof value === 'number' ? (value * 100).toFixed(2) + '%' : '—'
  return <section aria-label="策略信号迭代变化" className="space-y-3 rounded-lg border border-border p-4">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h3 className="font-medium">信号变化与迭代</h3><p className="mt-1 text-xs text-secondary">比较相邻两个不同输入日的成功信号，观察换手与持仓迁移。</p></div>
      {available.length > 1 && <label className="text-xs text-secondary">策略 <select aria-label="信号变化策略" className={inputClass} value={selected?.id || ''} onChange={event => setChosen(event.target.value)}>{available.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label>}
    </div>
    {!selected || !change ? <p className="py-6 text-sm text-secondary">至少需要两次不同输入日的成功非 HALT 信号才能计算变化。</p> : <>
      <div className="flex flex-wrap items-center gap-3 text-xs text-secondary"><span className="rounded bg-elevated px-2 py-1">{selected.name}</span><span>{String(change.previous_input_as_of || '—')} → {String(change.current_input_as_of || '—')}</span><span>{basis}</span></div>
      <Metrics items={[
        { label: '信号留存', value: `${formatNumber(change.overlap_pct, 1)}%`, note: `${Number(change.retained_count || 0)} 个共同标的` },
        { label: '单边换手', value: hasWeights ? `${formatNumber(change.turnover_pct, 1)}%` : '不适用', note: hasWeights ? '按两次权重差的一半计算' : '评分信号没有目标权重' },
        { label: '新进', value: `${Number(change.entrants_count ?? entrants.length)} 个`, note: '本次新增目标' },
        { label: '退出', value: `${Number(change.exits_count ?? exits.length)} 个`, note: '上次存在、本次移除' },
      ]} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.2fr)_minmax(18rem,0.8fr)]">
        {hasWeights ? <div className="space-y-2">
          <h4 className="text-sm font-medium">权重变化最大的标的</h4>
          {changes.map(row => {
            const delta = Number(row.delta_weight || 0)
            return <div key={String(row.symbol)} className="grid grid-cols-[6rem_1fr_8rem] items-center gap-2 text-xs">
              <span className="font-medium">{String(row.symbol)}</span>
              <div className="flex h-2.5 overflow-hidden rounded-full bg-elevated"><div className={`h-full ${delta >= 0 ? 'bg-accent/75' : 'bg-success/70'}`} style={{ width: Math.max(2, Math.abs(delta) / maximum * 100) + '%' }} /></div>
              <span className={delta >= 0 ? 'text-accent' : 'text-success'}>{weight(row.previous_weight)} → {weight(row.current_weight)}</span>
            </div>
          })}
        </div> : <div className="rounded-md border border-border bg-overlay/40 p-3 text-xs text-secondary">本次信号没有目标权重，不计算权重变化或单边换手；下方保留新进与退出标的。</div>}
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-1">
          <div><h4 className="mb-2 text-sm font-medium">新进目标</h4><div className="flex flex-wrap gap-1.5">{entrants.map(row => <span key={String(row.symbol)} className="rounded bg-accent/10 px-2 py-1 text-xs text-accent">{String(row.symbol)}{hasWeights ? ' · ' + weight(row.current_weight) : ''}</span>)}{!entrants.length && <span className="text-xs text-secondary">无</span>}</div></div>
          <div><h4 className="mb-2 text-sm font-medium">退出目标</h4><div className="flex flex-wrap gap-1.5">{exits.map(row => <span key={String(row.symbol)} className="rounded bg-success/10 px-2 py-1 text-xs text-success">{String(row.symbol)}{hasWeights ? ' · ' + weight(row.previous_weight) : ''}</span>)}{!exits.length && <span className="text-xs text-secondary">无</span>}</div></div>
        </div>
      </div>
    </>}
  </section>
}

function RunReliabilityPanel({ rows }: { rows: QuantDashboardStrategy[] }) {
  const available = rows.filter(row => row.run_health?.available === true)
  return <section aria-label="策略运行可靠性" className="space-y-3 rounded-lg border border-border p-4">
    <div><h3 className="font-medium">运行可靠性</h3><p className="mt-1 text-xs text-secondary">最近 12 个已结束任务的状态分布；HALT 单独计数，不计为成功。</p></div>
    {available.map(row => {
      const health = row.run_health || {}
      const states = Array.isArray(health.states) ? health.states as ResearchRow[] : []
      const successRate = Number(health.success_rate_pct || 0)
      return <div key={row.id} className="grid gap-2 border-t border-border pt-3 first:border-0 first:pt-0 md:grid-cols-[6rem_minmax(0,1fr)_auto] md:items-center">
        <span className="text-sm font-medium">{row.name}</span>
        <div className="space-y-1.5">
          <div className="flex h-2 overflow-hidden rounded-full bg-elevated"><div className="h-full rounded-full bg-success/70" style={{ width: successRate + '%' }} /></div>
          <div className="flex flex-wrap gap-1" aria-label={row.name + '最近任务状态'}>{states.map(state => {
            const halted = state.health === 'HALT'
            const failed = state.status === 'failed'
            const cancelled = state.status === 'cancelled'
            return <span key={String(state.id)} title={`${modeLabel[String(state.mode)] || state.mode || '任务'} · ${halted ? 'HALT' : statusLabel(String(state.status || ''))} · ${shortTime(state.finished_at || state.created_at)}`} className={`h-3 w-3 rounded-sm ${halted ? 'bg-amber-500' : failed ? 'bg-danger/75' : cancelled ? 'bg-muted/60' : 'bg-success/70'}`} />
          })}</div>
        </div>
        <div className="flex flex-wrap gap-x-3 text-xs text-secondary">
          <span>成功 {Number(health.success_count || 0)}/{Number(health.total || 0)}</span>
          <span>失败 {Number(health.failed_count || 0)}</span>
          <span>HALT {Number(health.halt_count || 0)}</span>
          {Number(health.failure_streak || 0) > 0 && <span className="text-danger">连续异常 {Number(health.failure_streak)}</span>}
        </div>
      </div>
    })}
    {!available.length && <p className="text-sm text-secondary">尚无已结束策略任务。</p>}
  </section>
}

function ModelIterationPanel({ rows }: { rows: QuantDashboardStrategy[] }) {
  const available = rows.filter(row => row.model_iteration?.available === true)
  const pending = available.filter(row => row.model_iteration?.ready_for_activation === true)
  const maximum = Math.max(0.1, ...available.map(row => Math.abs(Number((row.model_iteration?.replay as ResearchRow | undefined)?.simulation_return_pct || 0))))
  const shortHash = (value: unknown) => typeof value === 'string' && value
    ? value.slice(0, 10) + '…' + value.slice(-6)
    : '—'
  const decision = (value: unknown) => value === 'active' ? '候选已启用' : value === 'pending_activation' ? '已验证，待发布' : '需复核'
  return <section aria-label="模型迭代与候选验证" className="space-y-3 rounded-lg border border-border p-4">
    <div><h3 className="font-medium">模型迭代与候选验证</h3><p className="mt-1 text-xs text-secondary">候选通过训练回放验证不等于已替换运行模型；发布与回退仍在单策略详情中人工执行。</p></div>
    <Metrics items={[
      { label: '已验证候选', value: `${available.length} 套`, note: 'V3 / V6 / T5' },
      { label: '待发布', value: `${pending.length} 套`, note: '候选校验通过但当前模型未替换' },
      { label: '治理口径', value: '训练 → 验证 → 人工发布', note: '回退保留原模型指针' },
    ]} />
    <div className="space-y-3">
      {available.map(row => {
        const model = row.model_iteration || {}
        const replay = (model.replay || {}) as ResearchRow
        const value = Number(replay.simulation_return_pct || 0)
        const width = Math.abs(value) / maximum * 50
        const candidateReady = model.ready_for_activation === true
        return <div key={row.id} className="grid gap-3 border-t border-border pt-3 first:border-0 first:pt-0 xl:grid-cols-[6rem_minmax(0,1.1fr)_minmax(0,1fr)_minmax(14rem,0.9fr)] xl:items-center">
          <div><div className="font-medium">{row.name}</div><span className={`mt-1 inline-block rounded px-2 py-1 text-xs ${candidateReady ? 'bg-warning/10 text-warning' : 'bg-elevated text-secondary'}`}>{decision(model.decision)}</span></div>
          <div className="grid gap-1 text-xs">
            <span className="text-secondary">运行模型 <code title={String(model.active_version || '')} className="text-foreground">{shortHash(model.active_version)}</code></span>
            <span className="text-secondary">候选模型 <code title={String(model.candidate_version || '')} className="text-foreground">{shortHash(model.candidate_version)}</code></span>
            <span className="text-secondary">训练输入 {String(model.input_as_of || '—')} · 验证信号日 {String(model.validation_signal_date || '—')}</span>
          </div>
          <div className="space-y-1 text-xs text-secondary">
            <div>回放 {String(replay.start_date || '—')} → {String(replay.end_date || '—')}</div>
            <div>{Number(replay.days || 0)} 个交易日 · {Number(replay.trades || 0).toLocaleString('zh-CN')} 笔成交</div>
            <div>验证状态 {String(model.validation_status || '—')} · 信号 {Number(model.validation_signal_count || 0).toLocaleString('zh-CN')} 条</div>
          </div>
          <div className="space-y-1">
            <div className="relative h-2.5 overflow-hidden rounded-full bg-elevated"><div className="absolute top-0 h-full rounded-full bg-accent/75" style={{ left: value >= 0 ? '50%' : (50 - width) + '%', width: Math.max(2, width) + '%' }} /></div>
            <div className="flex justify-between text-xs"><span className="text-secondary">候选验证回放</span><span className={value >= 0 ? 'text-danger' : 'text-success'}>{value > 0 ? '+' : ''}{formatNumber(value, 2)}%</span></div>
          </div>
        </div>
      })}
    </div>
    {!available.length && <p className="text-sm text-secondary">尚无已验证模型候选。</p>}
  </section>
}

function dashboardRows(rows: QuantDashboardStrategy[]): ResearchRow[] {
  return rows.map(row => {
    const latest = row.latest_run || {}
    const curve = row.curve || {}
    const top = row.top_signals?.[0] || {}
    return {
      ...row,
      latest_label: [modeLabel[String(latest.mode)] || latest.mode, statusLabel(String(latest.status || ''))]
        .filter(Boolean).join(' · ') || '尚无运行',
      latest_time: latest.finished_at || latest.created_at || '',
      schedule_label: row.schedule?.enabled === true
        ? `${String(row.schedule.hour ?? 23).padStart(2, '0')}:${String(row.schedule.minute ?? 5).padStart(2, '0')}`
        : '已暂停',
      next_label: row.next_daily_at || '',
      signal_label: top.symbol
        ? `${String(top.symbol)}${typeof top.weight === 'number' ? ' · ' + (top.weight * 100).toFixed(2) + '%' : ''}`
        : '—',
      curve_label: curve.available === true
        ? `${curve.scope === 'migration_baseline' ? '源记录 ' : ''}${formatNumber(curve.return_pct, 2)}% / ${formatNumber(curve.max_drawdown_pct, 2)}%`
        : '连续数据不足',
    }
  })
}

export function StrategyDashboard({ onSelect }: { onSelect?: (strategyId: string) => void }) {
  const query = useQuery({
    queryKey: QK.pbcioQuantDashboard,
    queryFn: api.pbcioQuantDashboard,
    refetchInterval: 15000,
  })
  const data = query.data
  const summary = data?.summary || {}
  const strategies = data?.strategies || []
  const series = (data?.comparison?.series || []).map(item => ({
    symbol: item.label,
    points: item.points as QuantDashboardCurvePoint[],
  }))
  return <section className="space-y-4 rounded-lg border border-border p-4" aria-label="策略跟踪总览">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 className="font-semibold">六套策略跟踪总览</h2><p className="mt-1 text-xs text-secondary">运行状态、数据截止、信号与风险在同一视图比较；各来源资金不合并。</p></div>
      <span className={`rounded-full px-3 py-1 text-xs ${data?.formal_enabled ? 'bg-success/10 text-success' : 'bg-elevated text-secondary'}`}>{data?.formal_enabled ? '正式账本已接管' : '正式账本只读'}</span>
    </div>
    <Notice error={query.error} loading={query.isLoading} />
    {data && <>
      <Metrics items={[
        { label: '策略就绪', value: `${Number(summary.configured_count || 0)} / ${Number(summary.strategy_count || 0)}`, note: '本地运行入口可用' },
        { label: '日更计划', value: `${Number(summary.scheduled_count || 0)} 套`, note: summary.next_run_at ? '下次 ' + shortTime(summary.next_run_at) : '尚未安排' },
        { label: '最近输入', value: String(summary.latest_input_as_of || '—'), note: '各策略会保留自己的实际截止日' },
        { label: '需关注', value: `${Number(summary.attention_count || 0)} 套`, note: 'WATCH、HALT、失败或未配置' },
      ]} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.55fr)_minmax(20rem,0.8fr)]">
        <section className="min-w-0 space-y-2 rounded-lg border border-border p-4" aria-label="策略净值共同起点对比">
          <div><h3 className="font-medium">研究曲线比较</h3><p className="mt-1 text-xs text-secondary">{data.comparison?.comparison_start ? `共同起点 ${data.comparison.comparison_start}，各曲线首日归一为 100。` : '暂无可比曲线。'} 仅比较形态，不代表同一净值口径。</p></div>
          {data.comparison?.available && series.length >= 2
            ? <ComparisonChart series={series} scope="strategy-dashboard-comparison" />
            : <div className="py-10 text-sm text-secondary">{String(data.comparison?.reason || '等待更多连续曲线')}</div>}
        </section>
        <DrawdownBars rows={strategies} />
      </div>
      <SignalChangePanel rows={strategies} />
      <RunReliabilityPanel rows={strategies} />
      <ModelIterationPanel rows={strategies} />
      <Records
        rows={dashboardRows(strategies)}
        columns={[
          ['id', '策略'], ['status', '状态'], ['input_as_of', '输入截止'], ['latest_label', '最近任务'],
          ['latest_time', '完成时点'], ['schedule_label', '日更'], ['next_label', '下次运行'],
          ['signal_count', '信号数'], ['signal_label', '最高权重信号'], ['curve_label', '区间收益 / 最大回撤'],
        ]}
        onSelect={onSelect ? row => onSelect(String(row.id)) : undefined}
        renderers={{
          id: row => <span className="font-medium">{String(row.name)} · {String(row.id)}</span>,
          status: row => <span className="rounded bg-elevated px-2 py-1 text-xs">{statusLabel(String(row.status || '—'))}</span>,
          input_as_of: row => <span>{String(row.input_as_of || '—')}</span>,
          signal_count: row => <span>{Number(row.signal_count || 0).toLocaleString('zh-CN')}</span>,
        }}
      />
      <details className="rounded-md border border-border p-3">
        <summary className="cursor-pointer text-sm font-medium">口径与来源说明</summary>
        <ul className="mt-2 space-y-1 text-xs text-secondary">{data.notes.map(note => <li key={note}>· {note}</li>)}</ul>
      </details>
    </>}
  </section>
}
