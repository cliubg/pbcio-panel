import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { QuantDashboardCurvePoint, QuantDashboardStrategy, ResearchRow } from '@/lib/pbcioTypes'
import { ComparisonChart, Metrics, Notice, Records, formatNumber, statusLabel } from './ui'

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

function dashboardRows(rows: QuantDashboardStrategy[]): ResearchRow[] {
  return rows.map(row => {
    const latest = row.latest_run || {}
    const curve = row.curve || {}
    const top = row.top_signals?.[0] || {}
    return {
      ...row,
      latest_label: [modeLabel[String(latest.mode)] || latest.mode, statusLabel(String(latest.status || ''))]
        .filter(Boolean).join(' · ') || '尚无运行',
      latest_time: shortTime(latest.finished_at || latest.created_at),
      schedule_label: row.schedule?.enabled === true
        ? `${String(row.schedule.hour ?? 23).padStart(2, '0')}:${String(row.schedule.minute ?? 5).padStart(2, '0')}`
        : '已暂停',
      next_label: shortTime(row.next_daily_at),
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
