import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { ErpMatrixCell, FearGreedMatrixCell, IndexRiskMatrix } from '@/lib/pbcioTypes'
import { Notice, inputClass } from '../ui'
import { SentimentErpScatter } from './SentimentErpScatter'

const BOND_LABELS = { CN: '中债 10Y', US: '美债 10Y' } as const
type BondMarket = keyof typeof BOND_LABELS
type Benchmark = IndexRiskMatrix['benchmarks'][number]

function fmt(value: number | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function signed(value: number | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}σ`
}

function percentileColor(percentile: number | undefined): string {
  if ((percentile ?? 50) >= 66) return '#d97706'
  if ((percentile ?? 50) <= 33) return '#2563eb'
  return '#64748b'
}

function missingDataset(cell: ErpMatrixCell): 'index_valuation' | 'yield_curve' {
  return cell.reason?.includes('市盈率') || cell.reason?.includes('估值') ? 'index_valuation' : 'yield_curve'
}

function sourceLink(benchmark: Benchmark, cell: ErpMatrixCell): string {
  const dataset = missingDataset(cell)
  return '/settings?' + new URLSearchParams({
    tab: 'data-sources',
    source_view: 'routing',
    dataset,
    symbol: dataset === 'index_valuation' ? benchmark.symbol : '',
  })
}

type MissingDataset = NonNullable<FearGreedMatrixCell['missing_datasets']>[number]

const DATASET_LABELS: Record<MissingDataset, string> = {
  daily: '指数日线',
  yield_curve: '收益率曲线',
}

function routingSourceLink(dataset?: MissingDataset, symbol?: string): string {
  const params = new URLSearchParams({
    tab: 'data-sources',
    source_view: 'routing',
  })
  if (dataset) params.set('dataset', dataset)
  if (symbol) params.set('symbol', symbol)
  return '/settings?' + params
}

function sentimentSourceLinks(benchmark: Benchmark, sentiment?: FearGreedMatrixCell) {
  if (!sentiment || sentiment.missing_datasets === undefined) {
    return [{ key: 'general', label: '通用数据源', to: routingSourceLink() }]
  }
  return sentiment.missing_datasets.map(dataset => ({
    key: dataset,
    label: DATASET_LABELS[dataset],
    to: routingSourceLink(dataset, dataset === 'daily' ? benchmark.symbol : undefined),
  }))
}

function CombinationDetail({ benchmark, bondMarket, cell }: {
  benchmark: Benchmark
  bondMarket: BondMarket
  cell?: ErpMatrixCell
}) {
  if (!cell?.available) {
    return (
      <div className="rounded-lg border border-warning/30 bg-warning/5 p-3">
        <div className="text-[10px] text-muted">{benchmark.name} × {BOND_LABELS[bondMarket]}</div>
        <div className="mt-2 text-sm text-secondary">暂不可算</div>
        <p className="mt-1 text-xs leading-5 text-secondary">{cell?.reason || '估值或债券数据不足'}</p>
        <Link to={sourceLink(benchmark, cell || { available: false })}
          className="mt-2 inline-flex text-xs text-accent underline">补齐{missingDataset(cell || { available: false }) === 'index_valuation' ? '指数估值' : '国债数据'} ↗</Link>
      </div>
    )
  }
  const earningsYield = typeof cell.latest_pe === 'number' && cell.latest_pe > 0 ? 100 / cell.latest_pe : undefined
  const warm = (cell.percentile ?? 50) >= 66
  return (
    <div className={`rounded-lg border p-3 ${warm ? 'border-accent/30 bg-accent/5' : 'border-border bg-base/40'}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="text-[10px] text-muted">{benchmark.name} × {BOND_LABELS[bondMarket]}</div>
          <div className="mt-1 font-mono text-3xl font-semibold text-foreground">{fmt(cell.latest)}%</div>
        </div>
        <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">ERP 截止 {cell.latest_date || '—'}</span>
      </div>
      <div className="mt-3 grid grid-cols-2 gap-2 text-xs md:grid-cols-5">
        <div><div className="text-muted">盈利收益率</div><div className="mt-1 font-mono text-foreground">{fmt(earningsYield)}%</div></div>
        <div><div className="text-muted">{BOND_LABELS[bondMarket]}收益率</div><div className="mt-1 font-mono text-foreground">{fmt(cell.latest_bond_yield)}%</div></div>
        <div><div className="text-muted">历史分位</div><div className="mt-1 font-mono text-foreground">{fmt(cell.percentile, 1)}%</div></div>
        <div><div className="text-muted">Z 值</div><div className="mt-1 font-mono text-foreground">{signed(cell.zscore)}</div></div>
        <div><div className="text-muted">PE</div><div className="mt-1 font-mono text-foreground">{fmt(cell.latest_pe)}</div></div>
      </div>
    </div>
  )
}

function ComparisonLadder({ benchmarks, bondMarket }: { benchmarks: Benchmark[]; bondMarket: BondMarket }) {
  const rows = benchmarks.flatMap(benchmark => {
    const cell = benchmark.combinations[bondMarket]
    return cell.available && typeof cell.latest === 'number' ? [{ benchmark, cell, value: cell.latest }] : []
  })
  if (!rows.length) return <Notice empty={`${BOND_LABELS[bondMarket]}暂时没有可横向比较的宽基 ERP。`} />
  const values = rows.map(row => row.value)
  const low = Math.min(0, ...values) - 0.5
  const high = Math.max(0, ...values) + 0.5
  const width = 640
  const left = 120
  const right = 58
  const top = 18
  const rowHeight = 30
  const height = top + rows.length * rowHeight + 28
  const x = (value: number) => left + (value - low) / Math.max(0.1, high - low) * (width - left - right)
  const zero = x(0)
  return (
    <div className="rounded-lg border border-border p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-foreground">宽基 ERP 横向比较</h4>
        <span className="text-[10px] text-muted">{BOND_LABELS[bondMarket]} · 条形颜色表示历史分位</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full" role="img"
        aria-label={`${BOND_LABELS[bondMarket]}宽基股债收益差横向比较`}>
        <line x1={zero} x2={zero} y1={top - 5} y2={height - 22} className="stroke-muted/60" />
        {[low, 0, high].map(value => (
          <text key={value} x={x(value)} y={height - 6} textAnchor={value === low ? 'start' : value === high ? 'end' : 'middle'}
            className="fill-current text-[9px] text-muted">{value.toFixed(1)}%</text>
        ))}
        {rows.map(({ benchmark, cell, value }, index) => {
          const y = top + index * rowHeight
          const barX = Math.min(x(0), x(value))
          const barWidth = Math.max(2, Math.abs(x(value) - x(0)))
          return <g key={benchmark.symbol}>
            <text x={left - 10} y={y + 12} textAnchor="end" className="fill-current text-[10px] text-secondary">{benchmark.name}</text>
            <rect x={barX} y={y + 2} width={barWidth} height={14} rx={3} fill={percentileColor(cell.percentile)} opacity={0.82} />
            <text x={width - right + 5} y={y + 13} className="fill-current text-[9px] text-foreground">{fmt(value)}%</text>
          </g>
        })}
      </svg>
    </div>
  )
}

export function RiskMatrix({ matrix, loading, error }: {
  matrix?: IndexRiskMatrix
  loading: boolean
  error: unknown
}) {
  const [bondMarket, setBondMarket] = useState<BondMarket>('CN')
  const [symbol, setSymbol] = useState('')
  const benchmarks = matrix?.benchmarks ?? []
  const selected = benchmarks.find(item => item.symbol === symbol) || benchmarks[0]
  const missing = benchmarks.filter(item => !item.combinations[bondMarket].available)
  const sentimentIssues = benchmarks.flatMap(benchmark => {
    const sentiment = benchmark.sentiment?.[bondMarket]
    if (sentiment?.available && !sentiment.missing_datasets?.length) return []
    return [{
      benchmark,
      sentiment,
      links: sentimentSourceLinks(benchmark, sentiment),
    }]
  })
  return (
    <section className="rounded-lg border border-border p-3" aria-label="宽基股债收益差自由组合">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-xs font-medium text-foreground">宽基股债收益差组合</h3>
          <p className="mt-1 text-[10px] leading-4 text-secondary">选择 A股或美股宽基指数，再切换中债、美债 10 年期收益率。各组合保留自己的估值日和来源。</p>
        </div>
        {matrix && <span className="text-[10px] text-muted">代际 {matrix.generation}</span>}
      </div>
      <Notice error={error} loading={loading} />
      {matrix && benchmarks.length > 0 && (
        <div className="mt-3 space-y-3">
          <div className="flex flex-wrap items-end gap-3 rounded-lg border border-border bg-base/30 p-3">
            <label className="text-xs text-secondary">宽基指数
              <select aria-label="ERP宽基指数" className={inputClass} value={selected?.symbol || ''} onChange={event => setSymbol(event.target.value)}>
                <optgroup label="A股宽基">
                  {benchmarks.filter(item => item.market === 'CN').map(item => <option key={item.symbol} value={item.symbol}>{item.name} · {item.symbol}</option>)}
                </optgroup>
                <optgroup label="美股宽基">
                  {benchmarks.filter(item => item.market === 'US').map(item => <option key={item.symbol} value={item.symbol}>{item.name} · {item.symbol}</option>)}
                </optgroup>
              </select>
            </label>
            <label className="text-xs text-secondary">国债基准
              <select aria-label="ERP国债基准" className={inputClass} value={bondMarket} onChange={event => setBondMarket(event.target.value as BondMarket)}>
                <option value="CN">中国国债 10Y</option>
                <option value="US">美国国债 10Y</option>
              </select>
            </label>
          </div>
          {selected && <CombinationDetail benchmark={selected} bondMarket={bondMarket} cell={selected.combinations[bondMarket]} />}
          <ComparisonLadder benchmarks={benchmarks} bondMarket={bondMarket} />
          <SentimentErpScatter benchmarks={benchmarks} bondMarket={bondMarket} />
          {missing.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-[10px] text-secondary">
              <span>当前债券基准下缺估值：</span>
              {missing.map(item => <Link key={item.symbol} className="rounded-full border border-warning/30 bg-warning/5 px-2 py-1 text-warning hover:underline"
                to={sourceLink(item, item.combinations[bondMarket])}>{item.name} · 去补数 ↗</Link>)}
            </div>
          )}
          {sentimentIssues.length > 0 && (
            <div className="space-y-1 text-[10px] text-secondary">
              <div>恐贪输入待补：</div>
              <div className="flex flex-wrap items-center gap-2">
                {sentimentIssues.map(({ benchmark: item, sentiment, links }) => (
                  <div key={item.symbol} className="flex flex-wrap items-center gap-2 rounded-lg border border-warning/30 bg-warning/5 px-2 py-1 text-warning">
                    <span>{item.name}</span>
                    {sentiment?.reason && <span className="max-w-72 text-secondary">{sentiment.reason}</span>}
                    {links.map(link => (
                      <Link
                        key={link.key}
                        to={link.to}
                        aria-label={`${item.name} · ${link.key === 'general' ? link.label : `补${link.label}`}`}
                        className="underline hover:no-underline"
                      >
                        {link.key === 'general' ? link.label : `补${link.label}`} ↗
                      </Link>
                    ))}
                  </div>
                ))}
              </div>
            </div>
          )}
          <p className="text-[10px] leading-4 text-muted">{matrix.note}</p>
        </div>
      )}
    </section>
  )
}
