import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import type { IndexCrossSection as CrossSectionData } from '@/lib/pbcioTypes'
import { Notice, Tabs } from '../ui'

const MARKET_LABELS = { CN: 'A股', HK: '港股', US: '美股' } as const
const CATEGORIES = [['宽基', '宽基'], ['行业', '行业'], ['主题', '主题']] as const
type Market = keyof typeof MARKET_LABELS

function signed(value: number | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
}

function ReturnChart({ data }: { data: CrossSectionData }) {
  const items = data.items.filter(item => Number.isFinite(item.period_return_pct))
  if (!items.length) return <Notice empty="当前类别没有足够日线计算横截面排名。" />
  const duplicateNames = new Set(items.map(item => item.name).filter((name, index, names) => names.indexOf(name) !== index))
  const width = 640
  const left = 130
  const right = 62
  const top = 18
  const rowHeight = 29
  const height = top + items.length * rowHeight + 26
  const values = items.map(item => item.period_return_pct)
  const magnitude = Math.max(1, ...values.map(value => Math.abs(value)))
  const x = (value: number) => left + (value + magnitude) / (magnitude * 2) * (width - left - right)
  const zero = x(0)
  return (
    <div className="rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-foreground">区间收益横截面</h4>
        <span className="text-[10px] text-muted">按收益排序 · {data.range?.start || '—'} 至 {data.range?.end || '—'}</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 w-full" role="img"
        aria-label={`${MARKET_LABELS[data.market]}${data.category}指数区间收益横截面`}>
        <line x1={zero} x2={zero} y1={top - 4} y2={height - 20} className="stroke-muted/60" />
        {items.map((item, index) => {
          const y = top + index * rowHeight
          const valueX = x(item.period_return_pct)
          const barX = Math.min(zero, valueX)
          const barWidth = Math.max(2, Math.abs(valueX - zero))
          return <g key={item.symbol}>
            <text x={left - 10} y={y + 13} textAnchor="end" className="fill-current text-[10px] text-secondary">
              {duplicateNames.has(item.name) ? item.name + ' · ' + item.symbol : item.name}
            </text>
            <rect x={barX} y={y + 3} width={barWidth} height={14} rx={3}
              fill={item.period_return_pct >= 0 ? '#16a34a' : '#dc2626'} opacity={0.8} />
            <text x={width - right + 5} y={y + 14} className="fill-current text-[9px] text-foreground">{signed(item.period_return_pct)}</text>
          </g>
        })}
        {[-magnitude, 0, magnitude].map(value => (
          <text key={value} x={x(value)} y={height - 5} textAnchor={value === 0 ? 'middle' : value < 0 ? 'start' : 'end'}
            className="fill-current text-[9px] text-muted">{value.toFixed(1)}%</text>
        ))}
      </svg>
    </div>
  )
}

function ItemLinks({ data }: { data: CrossSectionData }) {
  return (
    <div className="grid gap-1.5 sm:grid-cols-2 xl:grid-cols-3">
      {data.items.map(item => (
        <Link key={item.symbol} to={`/research/indices?market=${item.market}&symbol=${encodeURIComponent(item.symbol)}`}
          className="flex items-center justify-between gap-2 rounded-md border border-border bg-base/30 px-2.5 py-2 text-xs hover:border-accent/40">
          <span className="min-w-0"><span className="block truncate text-secondary">{item.name}</span><span className="block font-mono text-[9px] text-muted">{item.symbol}</span></span>
          <span className={`shrink-0 font-mono ${item.period_return_pct >= 0 ? 'text-bull' : 'text-bear'}`}>{signed(item.period_return_pct)}</span>
        </Link>
      ))}
    </div>
  )
}

export function IndexCrossSection() {
  const [market, setMarket] = useState<Market>('CN')
  const [category, setCategory] = useState('宽基')
  const query = useQuery({
    queryKey: ['pbcio', 'index-cross-section', market, category],
    queryFn: () => api.pbcioIndexCrossSection(market, category),
    staleTime: 60_000,
  })
  const data = query.data
  return (
    <section className="rounded-card border border-border bg-surface p-4" aria-label="指数横截面">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-foreground">指数横截面</h2>
          <p className="mt-1 text-xs leading-5 text-secondary">按市场与类别扫描目录中的指数，先看区间收益排序，再进入单指数拆解。</p>
        </div>
        {data?.as_of && <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">截至 {data.as_of}</span>}
      </div>
      <div className="mt-3 flex flex-wrap gap-3">
        <Tabs value={market} choices={[['CN', 'A股'], ['HK', '港股'], ['US', '美股']]}
          onChange={value => setMarket(value as Market)} />
        <Tabs value={category} choices={CATEGORIES} onChange={setCategory} />
      </div>
      <Notice error={query.error} loading={query.isLoading} />
      {data && !data.available && <Notice empty={`${MARKET_LABELS[market]}暂无${category}指数的已发布日期线，可在数据源同步目录后再试。`} />}
      {data?.available && (
        <div className="mt-3 space-y-2">
          <div className="flex flex-wrap gap-3 text-[10px] text-secondary">
            <span>已扫描 <b className="font-mono text-foreground">{data.available_count}</b> / 目录 <b className="font-mono text-foreground">{data.universe_total ?? data.requested_count}</b></span>
            <span>类别 {data.category}</span>
            {data.missing.length > 0 && <span className="text-warning">缺口 {data.missing.length} 项</span>}
          </div>
          <ReturnChart data={data} />
          <ItemLinks data={data} />
          {data.missing.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-[10px] text-secondary">
              <span>缺日线：</span>
              {data.missing.map(item => (
                <Link key={item.symbol} className="text-warning underline"
                  to={`/settings?tab=data-sources&source_view=routing&dataset=daily&symbol=${encodeURIComponent(item.symbol)}`}>
                  {item.name} · 去同步 ↗
                </Link>
              ))}
            </div>
          )}
          <p className="text-[10px] leading-4 text-muted">{data.note}</p>
        </div>
      )}
    </section>
  )
}
