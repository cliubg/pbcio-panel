import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useLocation } from 'react-router-dom'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { ResearchRow } from '@/lib/pbcioTypes'
import { canonicalCurve, curveCompiler, curveFamily, formatCurveTerm, isCurve } from './curveChoices'
import {
  Button, ComparisonChart, DateRange, inputClass, initialDates, LineChart, Notice, Records, ResearchHeader,
  Tabs, WindowSummary, YieldCurveChart, actionError, displayValue, usePageContext, useSelection,
} from './ui'

const CURVES = [
  ['CFETS_CGB.CN', '中国国债（CFETS，含历史）'], ['CFETS_CDB.CN', '国开债（CFETS，含历史）'], ['CFETS_MTN_AAA.CN', 'AAA 中短期票据（CFETS，含历史）'],
  ['CGB.CN', '中国国债（中债）'], ['MTN_AAA.CN', 'AAA 中短期票据（中债）'],
  ['BANK_AAA.CN', 'AAA 商业银行普通债（中债）'], ['UST.US', '美国国债（平价曲线）'],
] as const
const COMMODITIES = [['DCOILWTICO', 'WTI 库欣现货'], ['DCOILBRENTEU', 'Brent 现货'], ['XAUUSD.FXCM', '黄金现货买入报价'], ['XAGUSD.FXCM', '白银现货买入报价']] as const
const FX = [['DEXCHUS', '美元兑人民币（纽约时点）'], ['CFETS_USDCNY.CN', '美元兑人民币中间价'], ['CFETS_RMB.CN', 'CFETS 人民币汇率指数'], ['DXY', 'ICE 美元指数']] as const

export function Assets() {
  const location = useLocation()
  const kind = location.pathname.endsWith('/bonds') ? 'bonds' : location.pathname.endsWith('/fx') ? 'fx' : 'commodities'
  const title = kind === 'bonds' ? '债券' : kind === 'fx' ? '外汇' : '商品'
  const { params, update } = useSelection()
  const defaults = initialDates()
  const start = params.get('start') || defaults.start
  const end = params.get('end') || defaults.end
  const symbol = canonicalCurve(params.get('symbol') || (kind === 'bonds' ? 'CFETS_CGB.CN' : kind === 'fx' ? 'DEXCHUS' : 'DCOILWTICO'))
  const tab = params.get('tab') || 'curve'
  const requestedTerm = Number(params.get('term') || 3)
  const term = Number.isFinite(requestedTerm) && requestedTerm > 0 && requestedTerm <= 100 ? requestedTerm : 3
  const benchmark = params.get('benchmark') || 'CFETS_CGB.CN'
  const credit = params.get('credit') || 'CFETS_MTN_AAA.CN'
  const spreadKind = params.get('spread_kind') || 'credit'
  const baseTerm = spreadKind === 'term' ? Number(params.get('base_term') || 1) : term
  const [compareSymbols, setCompareSymbols] = useState<string[]>([])
  const comparison = useMutation({ mutationFn: () => api.pbcioCompare(compareSymbols, start, end, 'series'), onError: actionError })
  const directoryQuery = { asset_type: 'series', limit: 1000 }
  const directory = useQuery({ queryKey: QK.pbcioCatalog(directoryQuery), queryFn: () => api.pbcioCatalog(directoryQuery), enabled: kind === 'bonds' })
  const curves: (readonly [string, string])[] = [
    ...CURVES,
    ...(directory.data?.items ?? []).filter(row => isCurve(row) && !CURVES.some(([id]) => id === row.symbol))
      .map(row => [row.symbol, row.name] as const),
  ]
  const compiler = curveCompiler(credit, directory.data?.items ?? [])
  const benchmarks = curves.filter(([id]) => curveCompiler(id, directory.data?.items ?? []) === compiler && id !== 'UST.US'
    && (spreadKind !== 'rating' || curveFamily(id, directory.data?.items ?? []) === curveFamily(credit, directory.data?.items ?? [])))
  const benchmarkCompatible = benchmarks.some(([id]) => id === benchmark)
  const defaultBenchmark = compiler === 'chinamoney' ? 'CFETS_CGB.CN' : 'CGB.CN'
  const lookup = { symbol, start_date: start, end_date: end }
  const observations = useQuery({
    queryKey: QK.pbcioObservations(kind === 'bonds' ? 'yield_curve' : 'series', lookup),
    queryFn: () => api.pbcioObservations(kind === 'bonds' ? 'yield_curve' : 'series', lookup),
    refetchInterval: 60000,
  })
  const sourceStatus = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources, staleTime: 30000 })
  const tenorQuery = { ...lookup, term_years: term }
  const tenorHistory = useQuery({ queryKey: QK.pbcioObservations('yield_curve', tenorQuery), queryFn: () => api.pbcioObservations('yield_curve', tenorQuery), enabled: kind === 'bonds' && tab === 'curve', refetchInterval: 60000 })
  const spreadParams = { credit_symbol: credit, benchmark_symbol: spreadKind === 'term' ? credit : benchmark, term_years: term, benchmark_term_years: baseTerm, start_date: start, end_date: end }
  const spread = useQuery({ queryKey: QK.pbcioSpread(spreadParams), queryFn: () => api.pbcioSpread(spreadParams), enabled: kind === 'bonds' && tab === 'spread', refetchInterval: 60000 })
  const all = observations.data?.rows ?? []
  const dates = [...new Set(all.map(row => String(row.date)))].sort().reverse()
  const curveDate = params.get('date') || dates[0] || ''
  const chosen = all.filter(row => String(row.date) === curveDate)
    .sort((a, b) => Number(a.term_years) - Number(b.term_years))
  const availableTerms = kind === 'bonds'
    ? all.map(row => Number(row.term_years)).filter(value => Number.isFinite(value) && value > 0)
    : []
  const tenor = (tenorHistory.data?.rows ?? all).filter(row => Number(row.term_years) === term)
  const latestObservation = (kind === 'bonds' ? tenor : all).at(-1)
  const seriesRows = kind === 'bonds' ? tenor.map(row => ({ ...row, value: Number(row.value) * 100 })) : all
  const unit = kind === 'bonds' ? '收益率（%）' : String(all.at(-1)?.unit ?? '')
  const observationSource = tab === 'spread' ? spread.data?.rows.at(-1)?.source : observations.data?.source || latestObservation?.source
  const currentSource = sourceStatus.data?.sources.find(source => source.name === observationSource)
  const issues = currentSource?.issues?.filter(issue => issue.status === 'open' && (!issue.symbol || issue.symbol === symbol)) || []
  const provenance = <div className="space-y-2 text-xs leading-6 text-secondary"><p>来源 {currentSource?.display_name || displayValue(observationSource)} · 实际观察日 {displayValue(latestObservation?.date)}{latestObservation?.frequency ? ' · ' + (({ daily: '日频', weekly: '周频', monthly: '月频' } as Record<string, string>)[String(latestObservation.frequency)] || String(latestObservation.frequency)) : ''}</p>{Boolean(latestObservation?.definition ?? latestObservation?.name) && <p>口径 {displayValue(latestObservation?.definition ?? latestObservation?.name)}</p>}{kind === 'bonds' && !tenor.length && <p>所选期限尚无已发布历史</p>}{issues.map(issue => <Notice key={String(issue.id || issue.symbol)} error={String(issue.message || '该来源存在已登记数据问题，请查看数据源管理。')} />)}</div>
  return <>
    <ResearchHeader title={title} path={'资产研究 / ' + title} context={{
      domain: '资产研究', asset_type: kind, symbol: tab === 'spread' ? credit : symbol, start_date: start, end_date: end,
      symbols: compareSymbols, dataset: kind === 'bonds' ? 'yield_curve' : 'series', filters: { tab, term_years: term, curve_date: curveDate, benchmark_symbol: spreadParams.benchmark_symbol, benchmark_term_years: baseTerm, spread_kind: spreadKind, source: String((tab === 'spread' ? spread.data?.rows.at(-1)?.source : latestObservation?.source) || '') },
      generation: tab === 'spread' ? spread.data?.generation : observations.data?.generation,
    }} />
    <div className="pbcio-body space-y-5">
      {kind === 'bonds' && <Tabs value={tab} choices={[['curve', '利率曲线'], ['spread', '信用利差'], ['bond', '个券查询']]} onChange={value => update({ tab: value })} />}
      <DateRange start={start} end={end} onChange={update} />
      {kind === 'bonds' && tab === 'spread' ? <>
        <Tabs value={spreadKind} choices={[['credit', '信用与政策债利差'], ['rating', '等级差'], ['term', '期限差']]} onChange={value => update({ spread_kind: value, ...(value === 'rating' ? { credit: 'CFETS_MTN_AA.CN', benchmark: 'CFETS_MTN_AAA.CN' } : value === 'term' ? { credit: 'CFETS_MTN_AAA.CN' } : { credit: 'CFETS_MTN_AAA.CN', benchmark: 'CFETS_CGB.CN' }) })} />
        <div className="pbcio-controls">
          <label>研究曲线 <select aria-label="研究曲线" className={inputClass} value={credit} onChange={event => {
            const next = event.target.value
            const source = curveCompiler(next, directory.data?.items ?? [])
            const candidates = curves.filter(([id]) => curveCompiler(id, directory.data?.items ?? []) === source && id !== 'UST.US' && (spreadKind !== 'rating' || curveFamily(id, directory.data?.items ?? []) === curveFamily(next, directory.data?.items ?? [])))
            update({ credit: next, benchmark: spreadKind === 'rating' ? candidates.find(([id]) => id !== next)?.[0] || next : source === 'chinamoney' ? 'CFETS_CGB.CN' : 'CGB.CN' })
          }}>
            {curves.filter(([id]) => id !== 'UST.US' && !/CGB/.test(id) && (spreadKind !== 'rating' || /AAA|AA/.test(id))).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select></label>
          {spreadKind !== 'term' && <label className="text-sm">基准 <select className={inputClass} value={benchmark} onChange={event => update({ benchmark: event.target.value })}>
            {!benchmarkCompatible && <option value={benchmark}>当前基准（编制方或曲线族不兼容）</option>}{benchmarks.map(([id, label]) => <option value={id} key={id}>{label}</option>)}
          </select></label>}
          <TermSelect term={term} onChange={value => update({ term: value })} />
          {spreadKind === 'term' && <label className="text-sm">基准期限 <select className={inputClass} value={baseTerm} onChange={event => update({ base_term: event.target.value })}>{[1, 2, 3, 5, 7, 10].map(value => <option key={value} value={value}>{value}年</option>)}</select></label>}
        </div>
        {spreadKind !== 'term' && !benchmarkCompatible && <div className="flex flex-wrap items-center gap-3 text-sm text-secondary"><span>当前两端口径不兼容，请选择同编制方、同币种的基准。</span><Button onClick={() => update({ benchmark: spreadKind === 'rating' ? benchmarks.find(([id]) => id !== credit)?.[0] || credit : defaultBenchmark })}>使用同源基准</Button></div>}
        <WindowSummary summary={spread.data?.summary} unit="bp" />
        <Notice error={spread.error} loading={spread.isLoading} empty={!spread.isLoading && !spread.data?.rows.length ? spread.data?.reason || '当前曲线、基准和期限尚无共同的已发布数据。' : undefined} />
        <LineChart rows={spread.data?.rows ?? []} scope={credit + benchmark + term} unit="利差（bp）" />
        <Records rows={(spread.data?.rows ?? []).slice(-30).reverse().map(row => ({ ...row, credit_pct: typeof row.credit_yield === 'number' ? (row.credit_yield * 100).toFixed(4) + '%' : '—', benchmark_pct: typeof row.benchmark_yield === 'number' ? (row.benchmark_yield * 100).toFixed(4) + '%' : '—' }))} columns={[['date', '日期'], ['value', '利差（bp）'], ['credit_pct', '研究收益率'], ['benchmark_pct', '基准收益率'], ['curve_provider', '编制方']]} />
      </> : kind === 'bonds' && tab === 'bond' ? <BondSearch /> : <>
        <div className="pbcio-controls"><label>研究序列 <select className={inputClass} value={symbol} onChange={event => update({ symbol: event.target.value, date: '' })}>
          {(kind === 'bonds' ? curves : kind === 'fx' ? FX : COMMODITIES).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label></div>
        {provenance}
        <Notice error={observations.error} loading={observations.isLoading} empty={!observations.isLoading && !all.length ? '该序列尚无已发布数据，可在数据管理查看来源或补数。' : undefined} />
        {kind === 'bonds' && <div className="pbcio-controls">
          <TermSelect term={term} terms={availableTerms} onChange={value => update({ term: value })} />
          <label className="text-sm">曲线日期 <select className={inputClass} value={curveDate} onChange={event => update({ date: event.target.value })}>
            {dates.map(day => <option key={day}>{day}</option>)}
          </select></label>
        </div>}
        <WindowSummary summary={kind === 'bonds' ? tenorHistory.data?.summary : observations.data?.summary} rate={kind === 'bonds'} unit={unit} />
        {kind === 'bonds' && <section className="rounded-lg border border-border p-3"><h2 className="text-sm font-medium">{curveDate} · 期限曲线</h2><YieldCurveChart rows={chosen} onSelect={value => update({ term: String(value) })} /></section>}
        <LineChart rows={seriesRows} scope={symbol + term} unit={unit} />
        {kind !== 'bonds' && <section className="space-y-3"><Button onClick={() => setCompareSymbols(previous => previous.includes(symbol) ? previous.filter(value => value !== symbol) : [...previous.slice(-6), symbol])}>{compareSymbols.includes(symbol) ? '移出比较' : '加入比较'}</Button><span className="ml-3 text-xs text-secondary">{compareSymbols.join(' · ')}</span><Button disabled={compareSymbols.length < 2 || comparison.isPending} onClick={() => comparison.mutate()}>比较共同观察区间</Button><Notice empty={comparison.data?.reason} /><ComparisonChart series={comparison.data?.series ?? []} scope={kind + '-comparison'} /><p className="text-xs text-secondary">比较保留各指标原始方向和原币，仅使用共同有效观测日，不填补周频、月频空档。</p></section>}
        <Records rows={kind === 'bonds'
          ? chosen.map(row => ({
            ...row, term_label: formatCurveTerm(Number(row.term_years)),
            yield_pct: typeof row.value === 'number' ? (row.value * 100).toFixed(4) + '%' : '—',
          }))
          : all.slice(-30).reverse().map(row => ({ ...row, publisher: row.publication_source === 'Federal Reserve Board H.10' ? '美联储 H.10' : row.source === 'eia' ? '美国能源信息署' : row.source === 'fred' ? 'FRED' : row.source }))}
          columns={kind === 'bonds' ? [['term_label', '期限'], ['yield_pct', '收益率'], ['source', '来源']]
            : symbol === 'DEXCHUS' ? [['date', '观察日'], ['value', '每美元兑人民币'], ['publisher', '发布渠道'], ['source_url', '原始记录']]
              : symbol === 'DCOILWTICO' || symbol === 'DCOILBRENTEU' ? [['date', '观察日'], ['value', '每桶美元'], ['publisher', '发布渠道'], ['source_url', '原始记录']]
              : [['date', '日期'], ['value', '原始数值'], ['unit', '单位'], ['frequency', '频率']]} />
      </>}
    </div>
  </>
}

function TermSelect({ term, terms = [], onChange }: { term: number; terms?: number[]; onChange: (value: string) => void }) {
  const options = terms.length ? terms : [0.25, 0.5, 1, 2, 3, 5, 7, 10, 30]
  const ordered = [...new Set([...options, term])].sort((a, b) => a - b)
  return <label className="text-sm">期限 <select className={inputClass} value={term} onChange={event => onChange(event.target.value)}>
    {ordered.map(value => <option value={value} key={value}>{formatCurveTerm(value)}</option>)}
  </select></label>
}

function BondSearch() {
  const { params, update } = useSelection()
  const q = params.get('q') || ''
  const query = { q, asset_type: 'bond', limit: 40 }
  const bonds = useQuery({ queryKey: QK.pbcioCatalog(query), queryFn: () => api.pbcioCatalog(query) })
  const selected = params.get('bond') || ''
  const details = useQuery({ queryKey: QK.pbcioObservations('bond_valuation', { symbol: selected }), queryFn: () => api.pbcioObservations('bond_valuation', { symbol: selected }), enabled: !!selected })
  usePageContext({ page: '资产研究 / 债券 / 个券查询', domain: '资产研究', asset_type: 'bond', market: 'CN', symbol: selected, dataset: selected ? 'bond_valuation' : 'catalog', filters: { query: q, source: String(details.data?.source || '') } })
  const rows: ResearchRow[] = selected ? details.data?.rows ?? [] : bonds.data?.items ?? []
  return <section className="space-y-4">
    <input aria-label="搜索债券" className={inputClass} placeholder="债券代码、名称或发行人" value={q} onChange={event => update({ q: event.target.value, bond: '' })} />
    <Notice error={bonds.error ?? details.error} loading={bonds.isLoading || details.isLoading}
      empty={!rows.length ? '尚无已发布个券档案或估值。数据管理可接入已有授权的个券数据。' : undefined} />
    <Records rows={rows} columns={selected ? [['date', '估值日'], ['value', '源到期收益率'], ['unit', '源单位'], ['rating', '债项评级'], ['remaining_years', '剩余期限'], ['source', '来源']] : [['name', '债券'], ['symbol', '代码'], ['issuer', '发行人'], ['rating', '评级']]} onSelect={selected ? undefined : row => update({ bond: String(row.symbol) })} />
  </section>
}
