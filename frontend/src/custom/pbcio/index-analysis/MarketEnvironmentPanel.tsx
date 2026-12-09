import { useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import type { BroadBenchmarkEnvironment, MarketEnvironmentResponse } from '@/lib/pbcioTypes'
import {
  ActionableError, Button, Notice, openPageAssistant, useAssistantAvailability, usePageContext,
} from '../ui'

const DEFAULT_BENCHMARKS = [
  '000300.SH',
  '000016.SH',
  '000510.SH',
  '000905.SH',
  '000852.SH',
  '000688.SH',
  'SPX.US',
] as const

const SOURCE_LABELS: Record<string, string> = {
  tsp: 'Tushare',
  tushare: 'Tushare',
  chinabond: '中债',
  cgb: '中债',
  ust: '美国财政部',
  us_treasury: '美国财政部',
  treasury: '美国财政部',
  sp500: '标普 500',
  shiller: 'Shiller',
  fixture: '示例数据',
}

const OMITTED_LABELS: Record<string, string> = {
  momentum: '价格动量',
  volatility: '波动率',
  strength: '价格强度',
  rsi: 'RSI(14)',
  safe_haven: '避险需求',
}

const STATUS_LABELS: Record<string, string> = {
  ready: '完整',
  partial: '部分可用',
  missing: '缺失',
  stale: '待更新',
  failed: '读取失败',
}

const MODEL_QUESTIONS = [
  '当前宽基的股债收益差怎么算？',
  '比较这些宽基在同一债券腿下的股债收益差。',
  '这个宽基的简化恐贪由哪些部分构成？',
  '比较这些宽基的简化恐贪。',
  '这个行业指数为什么不直接计算？',
] as const

function sourceLabel(value: unknown): string {
  const sourceId = String(value || '').trim().toLowerCase()
  if (!sourceId) return '来源未说明'
  return SOURCE_LABELS[sourceId] || '来源未说明'
}

function sourceNames(values: string[]): string {
  const names = [...new Set(values.map(sourceLabel).filter(value => value !== '来源未说明'))]
  return names.length ? names.join('、') : '来源未说明'
}

function statusLabel(status: string): string {
  return STATUS_LABELS[status] || '状态待核'
}

function numeric(value: number | null | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}

function signed(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}%`
}

function focusAndScroll(element: HTMLElement | null | undefined) {
  if (!element) return
  element.focus()
  element.scrollIntoView?.({ block: 'start' })
}

function openAndFocus(details: HTMLDetailsElement | null | undefined) {
  if (!details) return
  details.open = true
  const summary = details.querySelector('summary')
  if (summary instanceof HTMLElement) summary.focus()
}

function statusBadge(status: string, missingText?: string): string {
  return missingText && status === 'missing' ? missingText : statusLabel(status)
}

function ErpHistoryChart({ item }: { item: BroadBenchmarkEnvironment }) {
  const points = item.erp.history
    .map((point, index) => ({
      index,
      value: point.spread_pct,
      date: point.valuation_date,
      bondDate: point.bond_observation_date,
    }))
    .filter(point => typeof point.value === 'number' && Number.isFinite(point.value))
  if (!points.length) return <p className="text-xs text-muted">暂无可展示的股债收益差历史。</p>
  const width = 520
  const height = 150
  const left = 42
  const right = 14
  const top = 14
  const bottom = 30
  const values = points.map(point => Number(point.value))
  const low = Math.min(...values) - 0.2
  const high = Math.max(...values) + 0.2
  const x = (index: number) => left + (points.length === 1 ? 0 : index / (points.length - 1)) * (width - left - right)
  const y = (value: number) => top + (high - value) / Math.max(0.01, high - low) * (height - top - bottom)
  const path = points.map((point, index) => `${index ? 'L' : 'M'} ${x(index)} ${y(Number(point.value))}`).join(' ')
  return <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 h-36 w-full" role="img"
    aria-label={`${item.benchmark_name}股债收益差历史`}>
    {[low, (low + high) / 2, high].map(value => <g key={value}>
      <line x1={left} x2={width - right} y1={y(value)} y2={y(value)} className="stroke-border" strokeDasharray="3 5" />
      <text x={left - 6} y={y(value) + 3} textAnchor="end" className="fill-current text-[9px] text-muted">{value.toFixed(1)}%</text>
    </g>)}
    <path d={path} fill="none" stroke="currentColor" strokeWidth="2" className="text-accent" />
    {points.map((point, index) => <circle key={`${point.date}-${index}`} cx={x(index)} cy={y(Number(point.value))} r="3" className="fill-accent" />)}
    <text x={left} y={height - 8} className="fill-current text-[9px] text-muted">{points[0].date}</text>
    <text x={width - right} y={height - 8} textAnchor="end" className="fill-current text-[9px] text-muted">{points.at(-1)?.date}</text>
    <text x={left} y={height - 20} className="fill-current text-[9px] text-muted">实际估值日：{points.at(-1)?.date || '—'} · 债券观察日：{points.at(-1)?.bondDate || '—'}</text>
  </svg>
}

function FearHistoryChart({ item }: { item: BroadBenchmarkEnvironment }) {
  const points = item.fear_greed.history.filter(point => typeof point.score === 'number' && Number.isFinite(point.score))
  if (!points.length) return <p className="text-xs text-muted">暂无可展示的简化恐贪历史。</p>
  const width = 520
  const height = 150
  const left = 34
  const right = 14
  const top = 14
  const bottom = 30
  const x = (index: number) => left + (points.length === 1 ? 0 : index / (points.length - 1)) * (width - left - right)
  const y = (score: number) => top + (100 - score) / 100 * (height - top - bottom)
  const path = points.map((point, index) => `${index ? 'L' : 'M'} ${x(index)} ${y(point.score)}`).join(' ')
  return <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 h-36 w-full" role="img"
    aria-label={`${item.benchmark_name}简化恐贪历史`}>
    {[0, 20, 40, 60, 80, 100].map(score => <g key={score}>
      <line x1={left} x2={width - right} y1={y(score)} y2={y(score)} className="stroke-border" strokeDasharray="3 5" />
      <text x={left - 6} y={y(score) + 3} textAnchor="end" className="fill-current text-[9px] text-muted">{score}</text>
    </g>)}
    <path d={path} fill="none" stroke="currentColor" strokeWidth="2" className="text-accent" />
    {points.map((point, index) => <circle key={`${point.date}-${index}`} cx={x(index)} cy={y(point.score)} r="3" className="fill-accent" />)}
    <text x={left} y={height - 8} className="fill-current text-[9px] text-muted">{points[0].date}</text>
    <text x={width - right} y={height - 8} textAnchor="end" className="fill-current text-[9px] text-muted">{points.at(-1)?.date}</text>
    <text x={left} y={height - 20} className="fill-current text-[9px] text-muted">实际行情日：{points.at(-1)?.date || '—'} · 债券观察日：{item.fear_greed.bond_observation_date || '—'}</text>
  </svg>
}

function ErpSummary({ items }: { items: BroadBenchmarkEnvironment[] }) {
  return <div className="mt-3 grid gap-3 sm:grid-cols-2">
    {items.map(item => <div key={`${item.benchmark_symbol}-erp`} className="rounded-lg border border-border bg-base/30 p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="text-sm font-medium text-foreground">{item.benchmark_name}</div>
          <div className="font-mono text-[10px] text-muted">{item.benchmark_symbol}</div>
        </div>
        <span className={`rounded px-2 py-0.5 text-[10px] ${item.erp.status === 'ready' ? 'bg-success/10 text-success' : item.erp.status === 'missing' ? 'bg-danger/10 text-danger' : 'bg-warning/10 text-warning'}`}>
          {statusBadge(item.erp.status, '股债收益差缺失')}
        </span>
      </div>
      <div className="mt-2 grid grid-cols-2 gap-2 text-xs">
        <div><span className="text-muted">当前差额</span><b className="ml-1 font-mono text-foreground">{signed(item.erp.current_spread_pct)}</b></div>
        <div><span className="text-muted">历史分位</span><b className="ml-1 font-mono text-foreground">{numeric(item.erp.historical_percentile, 1)}</b></div>
        <div><span className="text-muted">Z 值</span><b className="ml-1 font-mono text-foreground">{numeric(item.erp.zscore)}</b></div>
        <div><span className="text-muted">PE</span><b className="ml-1 font-mono text-foreground">{numeric(item.erp.pe_input)}</b></div>
        <div><span className="text-muted">盈利收益率</span><b className="ml-1 font-mono text-foreground">{numeric(item.erp.earnings_yield_pct)}%</b></div>
        <div><span className="text-muted">债券收益率</span><b className="ml-1 font-mono text-foreground">{numeric(item.erp.bond_yield_input)}%</b></div>
        <div><span className="text-muted">估值观察日</span><b className="ml-1 font-mono text-foreground">{item.erp.valuation_date || '—'}</b></div>
        <div><span className="text-muted">债券观察日</span> <b className="font-mono text-foreground">{item.erp.bond_observation_date || '—'}</b></div>
        <div><span className="text-muted">样本</span><b className="ml-1 font-mono text-foreground">{item.erp.sample_count}</b></div>
        <div><span className="text-muted">来源</span><b className="ml-1 text-foreground">{sourceNames(item.erp.sources)}</b></div>
      </div>
      {item.erp.reason && <p className="mt-2 text-[10px] leading-4 text-warning">{item.erp.reason}</p>}
    </div>)}
  </div>
}

function FearSummary({ items }: { items: BroadBenchmarkEnvironment[] }) {
  return <div className="mt-3 grid gap-3 sm:grid-cols-2">
    {items.map(item => <div key={`${item.benchmark_symbol}-fear`} className="rounded-lg border border-border bg-base/30 p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="text-sm font-medium text-foreground">{item.benchmark_name}</div>
          <div className="font-mono text-[10px] text-muted">{item.benchmark_symbol}</div>
        </div>
        <span className={`rounded px-2 py-0.5 text-[10px] ${item.fear_greed.status === 'ready' ? 'bg-success/10 text-success' : item.fear_greed.status === 'missing' ? 'bg-danger/10 text-danger' : 'bg-warning/10 text-warning'}`}>
          {statusBadge(item.fear_greed.status, '简化恐贪缺失')}
        </span>
      </div>
      <div className="mt-2 grid grid-cols-2 gap-2 text-xs">
        <div><span className="text-muted">分数</span><b className="ml-1 font-mono text-foreground">{numeric(item.fear_greed.score, 1)}</b></div>
        <div><span className="text-muted">区间</span><b className="ml-1 text-foreground">{item.fear_greed.label || '—'}</b></div>
        <div><span className="text-muted">行情观察日</span><b className="ml-1 font-mono text-foreground">{item.fear_greed.market_observation_date || '—'}</b></div>
        <div><span className="text-muted">债券观察日</span> <b className="font-mono text-foreground">{item.fear_greed.bond_observation_date || '—'}</b></div>
        <div><span className="text-muted">样本</span><b className="ml-1 font-mono text-foreground">{item.fear_greed.observations}</b></div>
        <div><span className="text-muted">来源</span><b className="ml-1 text-foreground">{sourceNames(item.fear_greed.sources)}</b></div>
      </div>
      {item.fear_greed.reason && <p className="mt-2 text-[10px] leading-4 text-warning">{item.fear_greed.reason}</p>}
      {!!item.fear_greed.components.filter(component => !component.available).length && <p className="mt-2 text-[10px] leading-4 text-warning">
        {item.fear_greed.components.filter(component => !component.available)
          .map(component => `${component.label}：${component.note || '当前不可用'}`)
          .join('；')}
      </p>}
    </div>)}
  </div>
}

function buildSummary(data: MarketEnvironmentResponse): string {
  const items = data.items.slice(0, 7).map(item => ({
    benchmark: item.benchmark_name,
    symbol: item.benchmark_symbol,
    bond_market: item.bond_leg.market,
    erp_status: item.erp.status,
    erp_spread_pct: item.erp.current_spread_pct,
    erp_valuation_date: item.erp.valuation_date,
    erp_bond_date: item.erp.bond_observation_date,
    fear_status: item.fear_greed.status,
    fear_score: item.fear_greed.score,
    fear_label: item.fear_greed.label,
    market_date: item.fear_greed.market_observation_date,
    fear_bond_date: item.fear_greed.bond_observation_date,
    sources: [...new Set([...item.erp.sources, ...item.fear_greed.sources])],
    gap_count: item.gaps.length,
  }))
  return JSON.stringify(items)
}

export function MarketEnvironmentPanel({ asOf }: { asOf?: string }) {
  const [bondMarket, setBondMarket] = useState<'CN' | 'US'>('CN')
  const [selectedSymbol, setSelectedSymbol] = useState('')
  const erpRef = useRef<HTMLElement>(null)
  const fearRef = useRef<HTMLElement>(null)
  const evidenceRef = useRef<HTMLDetailsElement>(null)
  const gapsRef = useRef<HTMLDetailsElement>(null)
  const aiRef = useRef<HTMLElement>(null)
  const assistant = useAssistantAvailability()
  const assistantReady = assistant.data?.configured === true

  const query = useQuery({
    queryKey: ['pbcio', 'index-market-environment', bondMarket, asOf ?? '', DEFAULT_BENCHMARKS],
    queryFn: () => api.pbcioIndexMarketEnvironment([...DEFAULT_BENCHMARKS], [bondMarket], asOf),
    staleTime: 300_000,
  })
  const data = query.data
  const items = data?.items ?? []
  const selected = items.find(item => item.benchmark_symbol === selectedSymbol) || items[0]
  const bondLabel = bondMarket === 'CN' ? '中债 10Y' : '美债 10Y'

  const contextSummary = data ? buildSummary(data) : ''
  usePageContext({
    page: '资产研究 / 指数研究 / 宽基市场环境',
    domain: '资产研究',
    asset_type: 'index',
    dataset: 'market_environment',
    generation: data?.generation,
    action_ids: [],
    filters: {
      market_environment_id: data?.environment_id || '',
      market_environment_bond_market: bondMarket,
      market_environment_benchmarks: items.map(item => item.benchmark_symbol).join(','),
      market_environment_summary: contextSummary,
      ui_state: data?.status || (query.isLoading ? 'loading' : query.error ? 'error' : 'empty'),
    },
  }, !!data, 2)

  const deterministicSummary = useMemo(() => {
    if (!data) return []
    const lines = [`当前使用${bondLabel}，数据截止日为 ${data.requested_as_of || '最新可用日期'}。`]
    for (const item of items) {
      const erp = item.erp.status === 'missing'
        ? '股债收益差缺失'
        : `股债收益差 ${signed(item.erp.current_spread_pct)}`
      const fear = item.fear_greed.status === 'missing'
        ? '简化恐贪缺失'
        : `简化恐贪 ${numeric(item.fear_greed.score, 1)}（${item.fear_greed.label || '区间待核'}）`
      lines.push(`${item.benchmark_name}：${erp}；${fear}。估值观察日 ${item.erp.valuation_date || '—'}，债券观察日 ${item.erp.bond_observation_date || item.fear_greed.bond_observation_date || '—'}，行情观察日 ${item.fear_greed.market_observation_date || '—'}。`)
      if (item.gaps.length) lines.push(`${item.benchmark_name}存在 ${item.gaps.length} 项缺口：${item.gaps.map(gap => gap.reason).join('；')}。`)
    }
    lines.push('这些读数用于理解当前市场环境，不输出买入、卖出、仓位或择时建议。')
    return lines
  }, [data, items, bondLabel])

  const openEvidence = () => openAndFocus(evidenceRef.current)
  const openGaps = () => openAndFocus(gapsRef.current)
  const scrollToCatalog = () => {
    const catalog = document.querySelector<HTMLElement>('[aria-label="标的目录"]')
    catalog?.scrollIntoView?.({ block: 'start' })
    if (catalog) {
      catalog.setAttribute('tabindex', '-1')
      catalog.focus()
    }
  }

  return <section aria-label="宽基市场环境" className="space-y-4 rounded-card border border-border bg-surface p-4">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h2 className="text-sm font-semibold text-foreground">宽基市场环境</h2>
        <p className="mt-1 max-w-3xl text-xs leading-5 text-secondary">先看估值与情绪背景，再比较对象。每只宽基分别使用自身日线、PE 和同一个 10 年期债券腿，形成各自的股债收益差与 PBCIO 简化恐贪指数。</p>
      </div>
      <span className="rounded-full bg-elevated px-2.5 py-1 text-[10px] text-secondary">{data?.requested_as_of ? `数据截止 ${data.requested_as_of}` : '读取最新可用日期'}</span>
    </div>

    <div className="flex flex-wrap items-center gap-3 border-b border-border pb-3">
      <span className="text-xs font-medium text-secondary">10 年期债券腿</span>
      <div className="flex flex-wrap gap-2" role="group" aria-label="切换债券腿">
        <Button active={bondMarket === 'CN'} onClick={() => setBondMarket('CN')}>中债 10Y</Button>
        <Button active={bondMarket === 'US'} onClick={() => setBondMarket('US')}>美债 10Y</Button>
      </div>
      {data && <span className={`rounded px-2 py-0.5 text-[10px] ${data.status === 'ready' ? 'bg-success/10 text-success' : data.status === 'missing' ? 'bg-danger/10 text-danger' : 'bg-warning/10 text-warning'}`}>{statusLabel(data.status)}</span>}
      <Button onClick={() => focusAndScroll(aiRef.current)}>让页面 AI 解释</Button>
    </div>

    {query.isLoading ? <Notice loading /> : query.error ? <div className="space-y-2">
      <ActionableError
        title="宽基市场环境暂时无法读取"
        action="请重试，或检查当前数据源配置。"
        error={query.error}
        technicalLabel="市场环境错误技术详情"
      />
      <Button onClick={() => { void query.refetch() }}>重试宽基环境</Button>
    </div> : !items.length ? <Notice empty="当前没有可展示的宽基环境结果。可检查数据源覆盖后重试。" /> : <>
      {data?.warnings?.map(warning => <p key={warning} className="text-xs text-warning">{warning}</p>)}
      <label className="flex flex-wrap items-center gap-2 text-xs text-secondary">查看宽基
        <select aria-label="选择查看的宽基" className="min-h-9 rounded-md border border-border bg-surface px-3 py-1.5 text-sm text-foreground"
          value={selected?.benchmark_symbol || ''} onChange={event => setSelectedSymbol(event.target.value)}>
          {items.map(item => <option key={item.benchmark_symbol} value={item.benchmark_symbol}>{item.benchmark_name}</option>)}
        </select>
      </label>

      <div className="grid min-w-0 gap-4 xl:grid-cols-[1.12fr_.88fr]">
        <article ref={erpRef} tabIndex={-1} aria-label="股债收益差" className="min-w-0 rounded-card border border-border bg-base/30 p-4 outline-none">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-foreground">股债收益差</h3>
              <p className="mt-1 text-xs text-secondary">盈利收益率减去所选 10 年期国债收益率，按每只宽基分别保留实际日期。</p>
            </div>
            <span className="rounded bg-elevated px-2 py-0.5 text-[10px] text-secondary">{bondLabel}</span>
          </div>
          <ErpSummary items={items} />
          {selected && <div className="mt-3 border-t border-border pt-3">
            <div className="text-xs font-medium text-secondary">{selected.benchmark_name}历史位置</div>
            <ErpHistoryChart item={selected} />
          </div>}
        </article>

        <article ref={fearRef} tabIndex={-1} aria-label="PBCIO 简化恐贪指数" className="min-w-0 rounded-card border border-border bg-base/30 p-4 outline-none">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-foreground">PBCIO 简化恐贪指数</h3>
              <p className="mt-1 text-xs text-secondary">按每只宽基自身日线和所选债券腿计算；不同宽基分别展示，不合成全市场统一情绪分。</p>
            </div>
            <span className="rounded bg-elevated px-2 py-0.5 text-[10px] text-secondary">{bondLabel}</span>
          </div>
          <FearSummary items={items} />
          {selected && <div className="mt-3 border-t border-border pt-3">
            <div className="text-xs font-medium text-secondary">{selected.benchmark_name}历史与构成</div>
            <FearHistoryChart item={selected} />
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {selected.fear_greed.components.map(component => <div key={component.key} className={`rounded border px-2 py-1.5 text-[10px] ${component.available ? 'border-border bg-surface' : 'border-warning/40 bg-warning/5 text-warning'}`}>
                <div className="flex items-center justify-between gap-2"><span>{component.label}</span><b className="font-mono">{component.available ? numeric(component.score, 1) : '—'}</b></div>
                <div className="mt-0.5 text-muted">{component.available ? `${numeric(component.value, 1)}${component.unit || ''} · ${component.note || ''}` : component.note || '当前不可用'}</div>
              </div>)}
            </div>
            {!!selected.fear_greed.omitted_inputs.length && <p className="mt-2 text-[10px] text-warning">未纳入：{selected.fear_greed.omitted_inputs.map(key => OMITTED_LABELS[key] || key).join('、')}</p>}
          </div>}
        </article>
      </div>

      <details ref={evidenceRef} aria-label="来源、输入状态与证据" className="rounded-card border border-border bg-base/30 p-3">
        <summary className="cursor-pointer text-xs font-medium text-accent">查看来源、输入状态与证据</summary>
        <div className="mt-3 space-y-3">
          {items.map(item => <div key={`${item.benchmark_symbol}-evidence`} className="space-y-2">
            <div className="text-xs font-medium text-foreground">{item.benchmark_name} · {item.benchmark_symbol}</div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] text-left text-[10px]">
                <thead><tr className="text-muted"><th className="py-1 pr-3">输入</th><th className="py-1 pr-3">状态</th><th className="py-1 pr-3">来源</th><th className="py-1 pr-3">观察日</th><th className="py-1">记录</th></tr></thead>
                <tbody>
                  <tr className="border-t border-border"><td className="py-1.5 pr-3">日线</td><td className="py-1.5 pr-3">{item.inputs.daily.available ? '可用' : '缺失'}</td><td className="py-1.5 pr-3">{sourceNames(item.inputs.daily.sources || (item.inputs.daily.source ? [item.inputs.daily.source] : []))}</td><td className="py-1.5 pr-3 font-mono">{item.inputs.daily.latest_date || '—'}</td><td className="py-1.5">{item.inputs.daily.row_count ?? '—'} 行</td></tr>
                  <tr className="border-t border-border"><td className="py-1.5 pr-3">估值</td><td className="py-1.5 pr-3">{item.inputs.valuation.available ? '可用' : '缺失'}</td><td className="py-1.5 pr-3">{sourceNames(item.inputs.valuation.sources || (item.inputs.valuation.source ? [item.inputs.valuation.source] : []))}</td><td className="py-1.5 pr-3 font-mono">{item.inputs.valuation.latest_date || '—'}</td><td className="py-1.5">{item.inputs.valuation.row_count ?? '—'} 行</td></tr>
                  <tr className="border-t border-border"><td className="py-1.5 pr-3">债券曲线</td><td className="py-1.5 pr-3">{item.inputs.bond.available ? '可用' : '缺失'}</td><td className="py-1.5 pr-3">{sourceNames(item.inputs.bond.sources || (item.inputs.bond.source ? [item.inputs.bond.source] : []))}</td><td className="py-1.5 pr-3 font-mono">{item.inputs.bond.latest_date || '—'}</td><td className="py-1.5">{item.inputs.bond.row_count ?? '—'} 行</td></tr>
                </tbody>
              </table>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] text-left text-[10px]">
                <thead><tr className="text-muted"><th className="py-1 pr-3">证据</th><th className="py-1 pr-3">对象</th><th className="py-1 pr-3">来源</th><th className="py-1">日期</th></tr></thead>
                <tbody>{item.evidence.map(evidence => <tr key={evidence.evidence_id} className="border-t border-border">
                  <td className="py-1.5 pr-3 font-mono">{evidence.evidence_id}</td>
                  <td className="py-1.5 pr-3 font-mono">{evidence.symbol}</td>
                  <td className="py-1.5 pr-3">{sourceLabel(evidence.source)}</td>
                  <td className="py-1.5 font-mono">{evidence.as_of || '—'}</td>
                </tr>)}</tbody>
              </table>
            </div>
          </div>)}
          {data && <details className="technical-details">
            <summary className="cursor-pointer text-[10px] text-accent">查看数据版本详情</summary>
            <dl className="mt-2 grid gap-1 text-[10px] text-muted sm:grid-cols-2">
              <div>环境编号：{data.environment_id}</div>
              <div>数据生成版本：generation {data.generation}</div>
              <div>请求截止日：{data.requested_as_of || '最新可用日期'}</div>
              <div>范围模式：{data.scope_mode}</div>
            </dl>
          </details>}
        </div>
      </details>

      <details ref={gapsRef} aria-label="当前缺口" className="rounded-card border border-border bg-base/30 p-3">
        <summary className="cursor-pointer text-xs font-medium text-accent">查看当前缺口</summary>
        <div className="mt-3 space-y-2">
          {items.flatMap(item => item.gaps.map((gap, index) => <div key={`${item.benchmark_symbol}-${gap.panel}-${index}`} className="rounded border border-warning/40 bg-warning/5 p-2 text-xs">
            <div className="font-medium text-foreground">{item.benchmark_name} · {gap.panel === 'erp' ? '股债收益差' : '简化恐贪'}</div>
            <div className="mt-1 text-secondary">{gap.reason}</div>
            <div className="mt-1 text-[10px] text-muted">最后可用日期：{gap.last_available_date || '—'}</div>
          </div>))}
          {!items.some(item => item.gaps.length) && <p className="text-xs text-secondary">当前请求范围内没有缺口。</p>}
        </div>
      </details>

      <article ref={aiRef} tabIndex={-1} aria-label="页面 AI" className="rounded-card border border-border bg-accent/5 p-4 outline-none">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-foreground">页面 AI · 当前环境解释</h3>
          <span className="text-[10px] text-secondary">同一份环境读取 · {bondLabel}</span>
        </div>
        <div className="mt-2 space-y-2 text-xs leading-5 text-secondary">
          {deterministicSummary.map(line => <p key={line}>{line}</p>)}
        </div>
        <div className="mt-3 flex flex-wrap gap-2" aria-label="环境动作">
          <Button onClick={() => focusAndScroll(erpRef.current)}>查看股债收益差明细</Button>
          <Button onClick={() => focusAndScroll(fearRef.current)}>查看恐贪历史</Button>
          <Button onClick={openEvidence}>查看来源与证据</Button>
          <Button onClick={openGaps}>查看当前缺口</Button>
          <Button onClick={scrollToCatalog}>继续比较对象卡</Button>
        </div>
        <div className="mt-4 border-t border-border pt-3">
          <div className="text-xs font-medium text-foreground">模型问题</div>
          <div className="mt-2 flex flex-wrap gap-2" aria-label="模型问题">
            {MODEL_QUESTIONS.map(question => <Button key={question} wrap disabled={!assistantReady}
              title={assistantReady ? undefined : '配置模型后方可发送'}
              onClick={() => {
                if (!assistantReady) return
                openPageAssistantForEnvironment(question, bondLabel, items)
              }}>{question}</Button>)}
          </div>
          {!assistantReady && <p className="mt-2 text-[10px] text-muted">{assistant.isLoading ? '正在读取模型状态…' : '配置模型后可运行模型问题；当前环境解释仍可直接查看。'}</p>}
        </div>
      </article>
    </>}
  </section>
}

function openPageAssistantForEnvironment(question: string, bondLabel: string, items: BroadBenchmarkEnvironment[]) {
  const facts = items.slice(0, 7).map(item => `${item.benchmark_name}（${item.benchmark_symbol}）：股债收益差 ${signed(item.erp.current_spread_pct)}，简化恐贪 ${numeric(item.fear_greed.score, 1)}，估值日 ${item.erp.valuation_date || '—'}，债券日 ${item.erp.bond_observation_date || item.fear_greed.bond_observation_date || '—'}，行情日 ${item.fear_greed.market_observation_date || '—'}，缺口 ${item.gaps.length} 项`).join('；')
  openPageAssistant(`${question} 当前债券腿为${bondLabel}。${facts}。仅解释当前页面已有读数，不重算、不补日期，不输出买卖、仓位或择时建议。`)
}
