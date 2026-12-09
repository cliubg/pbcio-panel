import type { ErpMatrixCell, FearGreedMatrixCell, IndexRiskMatrix } from '@/lib/pbcioTypes'
import { Notice } from '../ui'

type BondMarket = 'CN' | 'US'
type Benchmark = IndexRiskMatrix['benchmarks'][number]

const MARKET_COLORS: Record<Benchmark['market'], string> = { CN: '#3b82f6', US: '#e8973c' }

function fmt(value: number | undefined, digits = 1): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function validPair(benchmark: Benchmark, bondMarket: BondMarket): {
  sentiment: FearGreedMatrixCell
  erp: ErpMatrixCell
} | undefined {
  const sentiment = benchmark.sentiment?.[bondMarket]
  const erp = benchmark.combinations[bondMarket]
  if (!sentiment?.available || !erp?.available) return undefined
  if (typeof sentiment.score !== 'number' || !Number.isFinite(sentiment.score)) return undefined
  if (typeof erp.percentile !== 'number' || !Number.isFinite(erp.percentile)) return undefined
  return { sentiment, erp }
}

export function SentimentErpScatter({ benchmarks, bondMarket }: {
  benchmarks: Benchmark[]
  bondMarket: BondMarket
}) {
  const pairs = benchmarks.flatMap(benchmark => {
    const pair = validPair(benchmark, bondMarket)
    return pair ? [{ benchmark, ...pair }] : []
  })
  if (!pairs.length) {
    return <Notice empty="当前债券腿下没有同时具备恐贪与 ERP 的宽基，暂不能绘制联合对比。" />
  }

  const width = 640
  const height = 270
  const left = 52
  const right = 22
  const top = 18
  const bottom = 36
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const x = (score: number) => left + Math.max(0, Math.min(100, score)) / 100 * plotWidth
  const y = (percentile: number) => top + (100 - Math.max(0, Math.min(100, percentile))) / 100 * plotHeight
  const average = (values: number[]) => values.reduce((sum, value) => sum + value, 0) / Math.max(1, values.length)

  return (
    <section className="rounded-lg border border-border p-3" aria-label="恐贪与股债收益差对比">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="text-xs font-medium text-foreground">恐贪与股债收益差联合对比</h4>
          <p className="mt-1 text-[10px] leading-4 text-secondary">横轴为恐贪分，纵轴为 ERP 历史分位；横纵线均为 50，只描述当前位置，不构成买卖信号。</p>
        </div>
        <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">当前债券腿 · {bondMarket === 'CN' ? '中债 10Y' : '美债 10Y'}</span>
      </div>
      <div className="mt-2 grid grid-cols-3 gap-2 text-[10px]">
        <div className="rounded border border-border bg-base/30 px-2 py-1.5">
          <div className="text-muted">可比较宽基</div>
          <div className="mt-0.5 font-mono text-sm text-foreground">{pairs.length}/{benchmarks.length}</div>
        </div>
        <div className="rounded border border-border bg-base/30 px-2 py-1.5">
          <div className="text-muted">平均恐贪</div>
          <div className="mt-0.5 font-mono text-sm text-foreground">{fmt(average(pairs.map(pair => Number(pair.sentiment.score))))}</div>
        </div>
        <div className="rounded border border-border bg-base/30 px-2 py-1.5">
          <div className="text-muted">平均 ERP 分位</div>
          <div className="mt-0.5 font-mono text-sm text-foreground">{fmt(average(pairs.map(pair => Number(pair.erp.percentile))))}%</div>
        </div>
      </div>
      <div className="mt-2">
        <div className="text-[10px] text-muted">编号对应图中点位</div>
        <ol aria-label="散点图例" className="mt-1 flex flex-wrap gap-x-3 gap-y-1.5 text-[10px]">
          {pairs.map((pair, index) => (
            <li key={pair.benchmark.symbol} className="inline-flex items-center gap-1.5 text-secondary">
              <span className="inline-flex size-4 items-center justify-center rounded-full font-mono text-[9px] font-medium text-white" style={{ backgroundColor: MARKET_COLORS[pair.benchmark.market] }}>
                {index + 1}
              </span>
              <span>{pair.benchmark.name}</span>
              <span className="text-muted">{pair.benchmark.market === 'CN' ? 'A股' : '美股'}</span>
            </li>
          ))}
        </ol>
      </div>
      <div className="mt-1 text-[10px] text-muted md:hidden">可横向滚动查看完整坐标</div>
      <div
        role="region"
        aria-label="散点图横向滚动区域"
        tabIndex={0}
        className="mt-2 max-w-full overflow-x-auto overscroll-x-contain rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent"
      >
        <div className="min-w-[640px] md:min-w-0">
          <svg viewBox={`0 0 ${width} ${height}`} className="block w-full" role="img"
            aria-label={`恐贪与股债收益差对比散点，${bondMarket === 'CN' ? '中债 10Y' : '美债 10Y'}`}>
            <rect aria-label="低恐贪、高 ERP 象限" x={left} y={top} width={plotWidth / 2} height={plotHeight / 2} className="fill-sky-500/5" />
            <rect aria-label="高恐贪、高 ERP 象限" x={left + plotWidth / 2} y={top} width={plotWidth / 2} height={plotHeight / 2} className="fill-warning/5" />
            <rect aria-label="低恐贪、低 ERP 象限" x={left} y={top + plotHeight / 2} width={plotWidth / 2} height={plotHeight / 2} className="fill-slate-500/5" />
            <rect aria-label="高恐贪、低 ERP 象限" x={left + plotWidth / 2} y={top + plotHeight / 2} width={plotWidth / 2} height={plotHeight / 2} fill="#12B76A" fillOpacity={0.08} />
            <line x1={x(50)} x2={x(50)} y1={top} y2={height - bottom} className="stroke-muted/60" strokeDasharray="4 4" />
            <line x1={left} x2={width - right} y1={y(50)} y2={y(50)} className="stroke-muted/60" strokeDasharray="4 4" />
            {[0, 50, 100].map(value => (
              <g key={value}>
                <text x={x(value)} y={height - 10} textAnchor={value === 0 ? 'start' : value === 100 ? 'end' : 'middle'}
                  className="fill-current text-[10px] text-muted">{value}</text>
                <text x={left - 7} y={y(value) + 3} textAnchor="end" className="fill-current text-[10px] text-muted">{value}%</text>
              </g>
            ))}
            <text x={left + plotWidth / 2} y={height - 10} textAnchor="middle" className="fill-current text-[10px] text-muted">恐贪分</text>
            {pairs.map((pair, index) => {
              const score = Number(pair.sentiment.score)
              const percentile = Number(pair.erp.percentile)
              const color = MARKET_COLORS[pair.benchmark.market]
              const label = pair.benchmark.name
              return <g key={pair.benchmark.symbol}>
                <circle cx={x(score)} cy={y(percentile)} r={9} fill={color} opacity={0.9}>
                  <title>{label} · 恐贪 {score.toFixed(1)}（{pair.sentiment.label || '未标注'}），恐贪截止 {pair.sentiment.as_of || '未提供'} · ERP 分位 {percentile.toFixed(1)}%，ERP 截止 {pair.erp.latest_date || '未提供'}</title>
                </circle>
                <text data-point-marker={index + 1} x={x(score)} y={y(percentile) + 3} textAnchor="middle" className="pointer-events-none fill-white font-mono text-[9px] font-semibold">{index + 1}</text>
              </g>
            })}
            <text x={left} y={height - 24} className="fill-current text-[9px] text-muted">恐贪低位</text>
            <text x={width - right} y={top + 10} textAnchor="end" className="fill-current text-[9px] text-muted">恐贪高位</text>
          </svg>
        </div>
      </div>
      <ul className="mt-2 divide-y divide-border rounded-lg border border-border" aria-label="散点数据点与截止日期">
        {pairs.map(pair => {
          const score = Number(pair.sentiment.score)
          const percentile = Number(pair.erp.percentile)
          const dateMismatch = Boolean(
            pair.sentiment.as_of
            && pair.erp.latest_date
            && pair.sentiment.as_of !== pair.erp.latest_date,
          )
          return (
            <li key={pair.benchmark.symbol} className="grid gap-1 px-2 py-1.5 text-[10px] leading-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,1.2fr)] md:gap-3">
              <span className="font-medium text-foreground">{pair.benchmark.name}</span>
              <span className="text-secondary">恐贪 {score.toFixed(1)}（{pair.sentiment.label || '未标注'}） · 恐贪截止 {pair.sentiment.as_of || '未提供'}</span>
              <span className="text-secondary">
                ERP 分位 {percentile.toFixed(1)}% · ERP 截止 {pair.erp.latest_date || '未提供'}
                {dateMismatch && <span className="ml-2 text-warning">日期不一致，未合并或外推</span>}
              </span>
            </li>
          )
        })}
      </ul>
      <div className="mt-1 flex flex-wrap gap-3 text-[10px] text-muted">
        <span className="inline-flex items-center gap-1"><span className="size-2 rounded-full" style={{ backgroundColor: MARKET_COLORS.CN }} />A股宽基</span>
        <span className="inline-flex items-center gap-1"><span className="size-2 rounded-full" style={{ backgroundColor: MARKET_COLORS.US }} />美股宽基</span>
        <span>联合位置仅使用双方已发布数据，缺失组合不补值。</span>
      </div>
    </section>
  )
}
