import type { ResearchRow } from '@/lib/pbcioTypes'
import { Metrics, Notice } from '../ui'

const BOARD_ORDER = ['沪市主板', '深市主板', '科创板', '创业板', '北交所', '其他'] as const
type Board = typeof BOARD_ORDER[number]

const BOARD_COLORS: Record<Board, string> = {
  沪市主板: '#2563eb',
  深市主板: '#0d9488',
  科创板: '#7c3aed',
  创业板: '#d97706',
  北交所: '#dc2626',
  其他: '#64748b',
}

export function classifyConstituentBoard(row: ResearchRow): Board {
  const symbol = String(row.constituent_symbol || '')
  const code = String(row.constituent_code || symbol.split('.')[0] || '')
  const exchange = String(row.constituent_exchange || symbol.split('.').at(-1) || '').toUpperCase()
  if (exchange === 'BJ' || symbol.endsWith('.BJ')) return '北交所'
  if (exchange === 'SH' && /^(688|689)/.test(code)) return '科创板'
  if (exchange === 'SZ' && /^(300|301)/.test(code)) return '创业板'
  if (exchange === 'SH') return '沪市主板'
  if (exchange === 'SZ') return '深市主板'
  return '其他'
}

function weightPct(row: ResearchRow, ratioScale: boolean): number | null {
  const value = row.weight
  if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return null
  const pct = ratioScale ? value * 100 : value
  return pct > 0 && pct <= 100 ? pct : null
}

export function summarizeIndexConstituents(rows: ResearchRow[]) {
  const dates = rows.map(row => String(row.snapshot_date || row.date || '')).filter(Boolean).sort()
  const snapshotDate = dates.at(-1) || ''
  const latest = rows.filter(row => String(row.snapshot_date || row.date || '') === snapshotDate)
  const unique = [...new Map(latest.map(row => [String(row.constituent_symbol || row.constituent_code), row])).values()]
    .filter(row => row.constituent_symbol || row.constituent_code)
  const boards = BOARD_ORDER.map(board => ({
    board,
    count: unique.filter(row => classifyConstituentBoard(row) === board).length,
  })).filter(item => item.count > 0)
  const rawWeights = unique.flatMap(row =>
    typeof row.weight === 'number' && Number.isFinite(row.weight) && row.weight > 0 ? [row.weight] : [])
  const ratioScale = rawWeights.length > 0 && Math.max(...rawWeights) <= 1.5
  const weighted = unique.flatMap(row => {
    const value = weightPct(row, ratioScale)
    return value === null ? [] : [{
      symbol: String(row.constituent_symbol || row.constituent_code),
      name: String(row.constituent_name || row.constituent_symbol || ''),
      weight_pct: value,
    }]
  }).sort((left, right) => right.weight_pct - left.weight_pct)
  const sourceUrl = unique.find(row => typeof row.source_url === 'string' && row.source_url)?.source_url
  return {
    snapshotDate,
    total: unique.length,
    boards,
    weightsAvailable: weighted.length > 0,
    disclosedWeights: weighted.length,
    disclosedWeightPct: unique.length ? weighted.length / unique.length * 100 : 0,
    topWeights: weighted.slice(0, 10),
    sourceUrl: typeof sourceUrl === 'string' ? sourceUrl : '',
    excludedEarlierSnapshots: rows.length - latest.length,
  }
}

function BoardDistribution({ boards, total }: {
  boards: { board: Board; count: number }[]
  total: number
}) {
  return <section className="rounded-lg border border-border bg-base/20 p-3" aria-label="指数成分板块分布">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h4 className="text-xs font-medium text-foreground">板块分布</h4>
      <span className="text-[10px] text-muted">按证券代码和交易所分类</span>
    </div>
    <div className="mt-2 flex h-3 overflow-hidden rounded-full bg-elevated" role="img" aria-label="指数成分板块分布堆叠条">
      {boards.map(item => <span key={item.board} title={`${item.board} ${item.count} 只 · ${(item.count / total * 100).toFixed(1)}%`}
        style={{ width: `${item.count / total * 100}%`, backgroundColor: BOARD_COLORS[item.board] }} />)}
    </div>
    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
      {boards.map(item => <span key={item.board} className="inline-flex items-center gap-1 text-[10px] text-secondary">
        <span className="h-2 w-2 rounded-sm" style={{ backgroundColor: BOARD_COLORS[item.board] }} />
        {item.board} {item.count} 只 · {(item.count / total * 100).toFixed(1)}%
      </span>)}
    </div>
  </section>
}

export function IndexConstituentOverview({ rows }: { rows: ResearchRow[] }) {
  const summary = summarizeIndexConstituents(rows)
  if (!summary.total) return null
  const maxWeight = Math.max(1, ...summary.topWeights.map(item => item.weight_pct))
  return <section className="space-y-3 rounded-lg border border-border p-3" aria-label="指数成分结构快照">
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h3 className="text-xs font-medium text-foreground">成分结构快照</h3>
        <p className="mt-1 text-[10px] leading-4 text-secondary">先看当前快照的成分数量和板块结构，再查看下方成分明细；当前快照不能反推历史成分或单只证券加入日。</p>
      </div>
      <div className="flex items-center gap-2">
        <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">快照日 {summary.snapshotDate || '—'}</span>
        {summary.sourceUrl && <a href={summary.sourceUrl} target="_blank" rel="noreferrer" className="text-[10px] text-accent underline">原始成分表 ↗</a>}
      </div>
    </div>

    <Metrics items={[
      { label: '当前成分', value: `${summary.total} 只`, note: summary.excludedEarlierSnapshots ? `已排除 ${summary.excludedEarlierSnapshots} 条较早快照记录` : '当前快照去重后' },
      { label: '覆盖板块', value: `${summary.boards.length} 个`, note: summary.boards.map(item => item.board).join('、') },
      { label: '披露权重', value: `${summary.disclosedWeights} 只`, note: `覆盖 ${summary.disclosedWeightPct.toFixed(1)}% 当前成分` },
      { label: '权重口径', value: summary.weightsAvailable ? '按原披露' : '未披露', note: summary.weightsAvailable ? '不自行等权或市值加权' : '不推算等权或市值权重' },
    ]} />

    <BoardDistribution boards={summary.boards} total={summary.total} />

    {summary.weightsAvailable ? <section className="rounded-lg border border-border bg-base/20 p-3" aria-label="指数成分权重前十">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-foreground">已披露权重前十</h4>
        <span className="text-[10px] text-muted">仅展示来源已披露权重</span>
      </div>
      <div className="mt-2 space-y-1.5">
        {summary.topWeights.map((item, index) => <div key={`${item.symbol}-${index}`} className="grid grid-cols-[1.6rem_minmax(0,1fr)_4rem] items-center gap-2 text-[10px]">
          <span className="text-muted">{index + 1}</span>
          <span className="min-w-0 truncate text-secondary">{item.name} <span className="font-mono text-muted">{item.symbol}</span></span>
          <div className="flex items-center justify-end gap-2">
            <span className="h-1.5 rounded-full bg-accent" style={{ width: `${Math.max(3, item.weight_pct / maxWeight * 42)}px` }} />
            <span className="w-12 text-right font-mono text-foreground">{item.weight_pct.toFixed(2)}%</span>
          </div>
        </div>)}
      </div>
    </section> : <Notice empty="当前来源只披露成分名单，未披露个券权重；页面不推算等权或市值权重。" />}
  </section>
}
