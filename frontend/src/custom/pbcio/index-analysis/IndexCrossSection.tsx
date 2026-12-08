import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { IndexCrossSection as CrossSectionData } from '@/lib/pbcioTypes'
import { Button, Metrics, Notice, Tabs, useSelection } from '../ui'
import { IndexCoverageMatrix } from './IndexCoverageMatrix'
import { IndexCorrelationMatrix } from './IndexCorrelationMatrix'

const MARKET_LABELS = { CN: 'A股', HK: '港股', US: '美股' } as const
const CATEGORIES = [['宽基', '宽基'], ['行业', '行业'], ['主题', '主题']] as const
const RANGES = [[30, '近1月'], [90, '近3月'], [183, '近6月'], [366, '近1年'], [1096, '近3年']] as const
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

function ReturnDistribution({ data }: { data: CrossSectionData }) {
  const distribution = data.distribution ?? []
  const total = distribution.reduce((sum, item) => sum + item.count, 0)
  if (!total) return null
  const width = 640
  const height = 170
  const left = 38
  const right = 12
  const top = 22
  const bottom = 42
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const maxCount = Math.max(1, ...distribution.map(item => item.count))
  const barWidth = plotWidth / distribution.length * 0.64
  return (
    <div className="rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-foreground">区间收益分布</h4>
        <span className="text-[10px] text-muted">当前批次 {total} 个可用指数 · 大于 0 为上涨区间</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 w-full" role="img"
        aria-label="指数区间收益分布">
        {[0, 0.5, 1].map(ratio => {
          const value = Math.round(maxCount * ratio)
          const y = top + plotHeight - ratio * plotHeight
          return <g key={ratio}>
            <line x1={left} x2={width - right} y1={y} y2={y} className="stroke-border" strokeDasharray="3 5" />
            <text x={left - 7} y={y + 3} textAnchor="end" className="fill-current text-[9px] text-muted">{value}</text>
          </g>
        })}
        {distribution.map((item, index) => {
          const x = left + index * plotWidth / distribution.length + (plotWidth / distribution.length - barWidth) / 2
          const barHeight = item.count / maxCount * plotHeight
          const y = top + plotHeight - barHeight
          const positive = index >= 4
          return <g key={item.label}>
            <rect x={x} y={y} width={barWidth} height={Math.max(1, barHeight)} rx={3}
              fill={positive ? '#16a34a' : '#dc2626'} opacity={0.78} />
            {item.count > 0 && <text x={x + barWidth / 2} y={y - 4} textAnchor="middle" className="fill-current text-[9px] text-secondary">{item.count}</text>}
            <text x={x + barWidth / 2} y={height - 20} textAnchor="middle" className="fill-current text-[8px] text-muted"
              transform={`rotate(-24 ${x + barWidth / 2} ${height - 20})`}>{item.label}</text>
            <title>{item.label} · {item.count} 个 · {item.pct.toFixed(1)}%</title>
          </g>
        })}
        <text x={left} y={height - 5} className="fill-current text-[9px] text-muted">区间价格变化</text>
      </svg>
    </div>
  )
}

function RiskReturnScatter({ data }: { data: CrossSectionData }) {
  const items = data.items.filter(item =>
    Number.isFinite(item.period_return_pct) && typeof item.volatility_20d === 'number' && Number.isFinite(item.volatility_20d))
  if (items.length < 2) return <Notice empty="当前类别可用波动数据不足，暂不能绘制收益—风险散点。" />
  const duplicateNames = new Set(items.map(item => item.name).filter((name, index, names) => names.indexOf(name) !== index))
  const width = 640
  const height = 260
  const left = 48
  const right = 18
  const top = 18
  const bottom = 34
  const plotWidth = width - left - right
  const plotHeight = height - top - bottom
  const xValues = items.map(item => Number(item.volatility_20d))
  const yValues = [...items.map(item => item.period_return_pct), 0]
  const xLow = Math.min(...xValues) - 1.5
  const xHigh = Math.max(...xValues) + 1.5
  const yLow = Math.min(...yValues) - 1.5
  const yHigh = Math.max(...yValues) + 1.5
  const x = (value: number) => left + (value - xLow) / Math.max(0.1, xHigh - xLow) * plotWidth
  const y = (value: number) => top + (yHigh - value) / Math.max(0.1, yHigh - yLow) * plotHeight
  const maxDrawdown = Math.max(1, ...items.map(item => Math.abs(item.drawdown_52w ?? 0)))
  return (
    <div className="rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-foreground">收益—风险散点</h4>
        <span className="text-[10px] text-muted">横轴：20日波动 · 纵轴：区间收益 · 气泡：回撤</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 w-full" role="img"
        aria-label={`${MARKET_LABELS[data.market]}${data.category}指数收益风险散点`}>
        {[yLow, (yLow + yHigh) / 2, yHigh].map(value => (
          <g key={value}>
            <line x1={left} x2={width - right} y1={y(value)} y2={y(value)} className="stroke-border" strokeDasharray="3 5" />
            <text x={left - 6} y={y(value) + 3} textAnchor="end" className="fill-current text-[9px] text-muted">{value.toFixed(1)}%</text>
          </g>
        ))}
        <line x1={left} x2={width - right} y1={y(0)} y2={y(0)} className="stroke-muted/60" />
        {items.map(item => {
          const radius = 5 + Math.abs(item.drawdown_52w ?? 0) / maxDrawdown * 7
          const label = duplicateNames.has(item.name) ? item.name + ' · ' + item.symbol : item.name
          return <g key={item.symbol}>
            <circle cx={x(Number(item.volatility_20d))} cy={y(item.period_return_pct)} r={radius}
              fill={item.period_return_pct >= 0 ? '#16a34a' : '#dc2626'} opacity={0.78}>
              <title>{label} · {signed(item.period_return_pct)} · 波动 {item.volatility_20d?.toFixed(2)}% · 回撤 {signed(item.drawdown_52w)}</title>
            </circle>
            <text x={x(Number(item.volatility_20d))} y={y(item.period_return_pct) - radius - 4}
              textAnchor="middle" className="fill-current text-[8px] text-secondary">{label}</text>
          </g>
        })}
        {[xLow, (xLow + xHigh) / 2, xHigh].map(value => (
          <text key={value} x={x(value)} y={height - 8} textAnchor={value === xLow ? 'start' : value === xHigh ? 'end' : 'middle'}
            className="fill-current text-[9px] text-muted">{value.toFixed(1)}%</text>
        ))}
        <text x={left} y={height - 21} className="fill-current text-[9px] text-muted">20日年化波动</text>
      </svg>
      <p className="text-[10px] leading-4 text-muted">散点位置描述所选区间的收益与风险，不构成买卖建议；不同币种收益未做汇率换算。</p>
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
  const { params, update } = useSelection()
  const market = (params.get('market') || 'CN') as Market
  const category = params.get('category') || '宽基'
  const [days, setDays] = useState(366)
  const [offset, setOffset] = useState(0)
  useEffect(() => { setOffset(0) }, [market, category])
  const coverage = useQuery({
    queryKey: ['pbcio', 'index-coverage'],
    queryFn: api.pbcioIndexCoverage,
    staleTime: 300_000,
    refetchOnMount: 'always',
    refetchOnWindowFocus: true,
  })
  const sources = useQuery({
    queryKey: QK.pbcioSources,
    queryFn: api.pbcioSources,
    staleTime: 30_000,
    refetchOnWindowFocus: true,
  })
  const query = useQuery({
    queryKey: ['pbcio', 'index-cross-section', market, category, days, offset],
    queryFn: () => api.pbcioIndexCrossSection(market, category, days, 20, offset),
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
      <div className="mt-3">
        <IndexCoverageMatrix coverage={coverage.data} loading={coverage.isLoading} error={coverage.error}
          sources={sources.data?.sources} sourcesLoading={sources.isLoading} sourcesError={sources.error}
          market={market} category={category}
          onSelect={(nextMarket, nextCategory) => {
            update({ market: nextMarket, category: nextCategory, symbol: '' })
            setOffset(0)
          }} />
      </div>
      <div className="mt-3 flex flex-wrap gap-3">
        <Tabs value={market} choices={[['CN', 'A股'], ['HK', '港股'], ['US', '美股']]}
          onChange={value => { update({ market: value, symbol: '' }); setOffset(0) }} />
        <Tabs value={category} choices={CATEGORIES} onChange={value => { update({ category: value, symbol: '' }); setOffset(0) }} />
        <Tabs value={String(days)} choices={RANGES.map(([value, label]) => [String(value), label])}
          onChange={value => { setDays(Number(value)); setOffset(0) }} />
      </div>
      <Notice error={query.error} loading={query.isLoading} />
      {data && !data.available && <Notice empty={`${MARKET_LABELS[market]}暂无${category}指数的已发布日期线，可在数据源同步目录后再试。`} />}
      {data?.available && (
        <div className="mt-3 space-y-2">
          {data.summary && <Metrics items={[
            {
              label: '区间收益中位数',
              value: signed(data.summary.median_return_pct),
              note: `${data.summary.positive_count} 涨 / ${data.summary.negative_count} 跌`,
            },
            {
              label: '上涨占比',
              value: data.summary.up_share_pct === undefined ? '—' : `${data.summary.up_share_pct.toFixed(1)}%`,
              note: '当前批次可用指数',
            },
            {
              label: '平均20日波动',
              value: data.summary.average_volatility_20d === undefined ? '—' : `${data.summary.average_volatility_20d.toFixed(2)}%`,
              note: '按有完整波动数据的指数',
            },
            {
              label: '平均52周回撤',
              value: signed(data.summary.average_drawdown_52w),
              note: '越负表示历史回撤越深',
            },
          ]} />}
          <div className="flex flex-wrap gap-3 text-[10px] text-secondary">
            <span>已扫描 <b className="font-mono text-foreground">{data.available_count}</b> / 目录 <b className="font-mono text-foreground">{data.universe_total ?? data.requested_count}</b></span>
            <span>类别 {data.category}</span>
            {data.missing.length > 0 && <span className="text-warning">缺口 {data.missing.length} 项</span>}
          </div>
          <ReturnChart data={data} />
          <ReturnDistribution data={data} />
          <RiskReturnScatter data={data} />
          <IndexCorrelationMatrix data={data.correlation} />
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
          <div className="flex flex-wrap items-center gap-2 text-[10px] text-secondary">
            <span>本批 {Math.min((data.offset ?? offset) + 1, data.universe_total ?? 0)}–{Math.min((data.offset ?? offset) + data.requested_count, data.universe_total ?? 0)} / {data.universe_total ?? data.requested_count}</span>
            <Button disabled={offset <= 0} onClick={() => setOffset(Math.max(0, offset - 20))}>上一批</Button>
            <Button disabled={!data.has_more && (data.next_offset ?? offset + data.requested_count) >= (data.universe_total ?? 0)}
              onClick={() => setOffset(data.next_offset ?? offset + data.requested_count)}>下一批</Button>
          </div>
          <p className="text-[10px] leading-4 text-muted">{data.note}</p>
        </div>
      )}
    </section>
  )
}
