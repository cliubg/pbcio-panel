import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Link, useLocation } from 'react-router-dom'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { useResearchContext } from '@/lib/researchContext'
import type { ResearchRow, ResearchSource } from '@/lib/pbcioTypes'
import { canonicalCurve, curveCompiler, curveFamily, formatCurveTerm, isCurve } from './curveChoices'
import {
  ActionableError, Button, ComparisonChart, DateRange, Metrics, buttonClass, inputClass, initialDates, LineChart,
  Notice, Records, ResearchHeader, Tabs, WindowSummary, YieldCurveChart, actionError, displayValue,
  openPageAssistant, useAssistantAvailability, usePageContext, useSelection,
} from './ui'

const CURVES = [
  ['CFETS_CGB.CN', '中国国债（CFETS，含历史）'], ['CFETS_CDB.CN', '国开债（CFETS，含历史）'], ['CFETS_MTN_AAA.CN', 'AAA 中短期票据（CFETS，含历史）'],
  ['CGB.CN', '中国国债（中债）'], ['CHINABOND_CDB.CN', '国开债（中债）'], ['MTN_AAA.CN', 'AAA 中短期票据（中债）'],
  ['BANK_AAA.CN', 'AAA 商业银行普通债（中债）'], ['UST.US', '美国国债（平价曲线）'],
] as const
const BOND_BENCHMARKS = CURVES.filter(([symbol]) => ['CGB.CN', 'CFETS_CGB.CN', 'CFETS_CDB.CN', 'CHINABOND_CDB.CN'].includes(symbol))
const COMMODITIES = [['DCOILWTICO', 'WTI 库欣现货'], ['DCOILBRENTEU', 'Brent 现货'], ['XAUUSD.FXCM', '黄金现货买入报价'], ['XAGUSD.FXCM', '白银现货买入报价']] as const
const FX = [['DEXCHUS', '美元兑人民币（纽约时点）'], ['CFETS_USDCNY.CN', '美元兑人民币中间价'], ['CFETS_RMB.CN', 'CFETS 人民币汇率指数'], ['DXY', 'ICE 美元指数']] as const

type BondQuestion = { id: string; title: string; prompt: string; disabledReason?: string }
type ComparisonSnapshot = { symbols: string[]; start: string; end: string; generation?: number }
type BondQueryError = { title: string; error: unknown; retry: () => void }

function formatFrequency(value: unknown): string {
  if (value === undefined || value === null || value === '') return '未返回'
  return (({ daily: '日频', weekly: '周频', monthly: '月频' } as Record<string, string>)[String(value)] || String(value))
}

function sourceLinkFor(dataset: string, source: string, symbol: string, start: string, end: string) {
  return '/research/sources?' + new URLSearchParams({
    dataset, ...(source ? { source } : {}), ...(symbol ? { symbol } : {}), start_date: start, end_date: end,
  })
}

function sourceQuestion(dataset: string, objectLabel: string, sourceLabel: string, generation: unknown, start: string, end: string): BondQuestion {
  return {
    id: 'source',
    title: '当前来源与缺口',
    prompt: `检查当前数据集 ${dataset}（对象 ${objectLabel}，区间 ${start} 至 ${end}，来源 ${sourceLabel || '未返回'}，数据版本 ${generation ?? '未返回'}）的来源、最新发布日期、覆盖与已登记问题，说明缺口和补数入口；只用当前页面同源数据，不调用其他资产页面或旧报告路径。`,
  }
}

function BondQueryErrors({ errors }: { errors: BondQueryError[] }) {
  return <>{errors.filter(item => item.error).map(item => (
    <div key={item.title} className="space-y-2">
      <ActionableError title={item.title} action="可单独重试当前查询，已成功的模块不会被清空。" error={item.error} />
      <Button onClick={item.retry}>重试{item.title}</Button>
    </div>
  ))}</>
}

function BondSourceCoverage({ dataset, datasetLabel, sourceLabel, latestDate, frequency, definition, generation, issues = [], gaps = [], errors = [], loading = false, empty, source, symbol, start, end }: {
  dataset: string
  datasetLabel?: string
  sourceLabel: string
  latestDate?: string
  frequency?: string
  definition?: string
  generation?: unknown
  issues?: ResearchRow[]
  gaps?: ResearchRow[]
  errors?: BondQueryError[]
  loading?: boolean
  empty?: string
  source?: string
  symbol?: string
  start: string
  end: string
}) {
  const hasError = errors.some(item => item.error)
  return (
    <section aria-label="来源与覆盖" className="space-y-3 rounded-lg border border-border p-3">
      <h2 className="font-medium">来源与覆盖</h2>
      <Metrics items={[
        { label: '数据集', value: datasetLabel || dataset },
        { label: '来源', value: sourceLabel || '未返回' },
        { label: '最新实际观察日', value: latestDate || '—' },
        { label: '频率', value: frequency || '—' },
        { label: '数据版本', value: generation === undefined || generation === null ? '—' : String(generation) },
      ]} />
      {definition && <p className="text-xs text-secondary">口径 {definition}</p>}
      {issues.map(issue => <Notice key={String(issue.id || issue.symbol)} error={String(issue.message || '该来源存在已登记数据问题，请查看数据源管理。')} />)}
      {!!gaps.length && (
        <details className="rounded-md border border-border p-3" open={!latestDate}>
          <summary className="cursor-pointer text-sm font-medium">{gaps.length} 日无法计算</summary>
          <div className="mt-3"><Records rows={gaps.slice(-30).reverse()} columns={[['date', '观测日'], ['reason', '缺失原因']]} /></div>
        </details>
      )}
      <BondQueryErrors errors={errors} />
      {!hasError && <Notice loading={loading} empty={empty} />}
      <div className="flex flex-wrap gap-3 text-sm">
        <Link className="text-accent underline" to={sourceLinkFor(dataset, source || '', symbol || '', start, end)}>来源与更新</Link>
        <Link className="text-accent underline" to={'/research/sources?dataset=' + encodeURIComponent(dataset)}>补数入口</Link>
      </div>
    </section>
  )
}

function BondPageAi({ questions, contextReady, loading = false, error, blockedReason }: {
  questions: BondQuestion[]
  contextReady: boolean
  loading?: boolean
  error?: unknown
  blockedReason?: string
}) {
  const assistant = useAssistantAvailability()
  const assistantReady = assistant.data?.configured === true
  const blocked = blockedReason || (!assistantReady
    ? '配置模型后可运行下方问题；问题预览仍可查看。'
    : !contextReady
      ? '正在同步当前页面的 AI 上下文…'
      : loading
        ? '当前数据仍在读取，问题暂不可发送。'
        : error
          ? '当前查询失败，修复或重试后再发送问题。'
          : '基于当前对象、日期和已发布数据提问')
  return (
    <section aria-label="页面 AI" className="space-y-3 rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-medium">页面 AI</h2>
        <span className="text-xs text-secondary">{blocked}</span>
      </div>
      <div aria-label="页面 AI 问题" className="grid gap-2">
        {questions.map(question => {
          const commonBlocked = blockedReason
            || (!assistantReady ? '配置模型后方可发送' : !contextReady ? '正在同步当前页面 AI 上下文' : loading ? '当前数据仍在读取' : error ? '当前查询失败' : undefined)
          const disabledReason = question.disabledReason || commonBlocked
          return (
            <button
              key={question.id}
              type="button"
              data-prompt={question.prompt}
              className={`${buttonClass} min-h-11 w-full justify-start whitespace-normal text-left`}
              disabled={!!disabledReason}
              title={disabledReason}
              onClick={() => !disabledReason && openPageAssistant(question.prompt)}
            >
              {question.title}
            </button>
          )
        })}
      </div>
      {!assistantReady && (
        <Link className="text-sm text-accent underline" to="/settings?tab=ai">去配置模型</Link>
      )}
    </section>
  )
}

function BondActions({ source, dataset, symbol, start, end }: { source?: string; dataset: string; symbol?: string; start: string; end: string }) {
  return (
    <section aria-label="页面动作" className="space-y-2 rounded-lg border border-border p-3 text-sm">
      <h2 className="font-medium">可以继续</h2>
      <p className="text-secondary">本页无写入动作。可查看来源与更新，或前往数据管理处理缺口。</p>
      <div className="flex flex-wrap gap-3">
        <Link className="text-accent underline" to={sourceLinkFor(dataset, source || '', symbol || '', start, end)}>来源与更新</Link>
        <Link className="text-accent underline" to={'/research/sources?dataset=' + encodeURIComponent(dataset)}>补数入口</Link>
      </div>
    </section>
  )
}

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
  const [comparedRange, setComparedRange] = useState<ComparisonSnapshot | null>(null)
  const comparison = useMutation({
    mutationFn: (request: ComparisonSnapshot) => api.pbcioCompare(request.symbols, request.start, request.end, 'series'),
    onMutate: () => setComparedRange(null),
    onSuccess: (_data, request) => setComparedRange(request),
    onError: actionError,
  })
  const directoryQuery = { asset_type: 'series', limit: 1000 }
  const directory = useQuery({ queryKey: QK.pbcioCatalog(directoryQuery), queryFn: () => api.pbcioCatalog(directoryQuery), enabled: kind === 'bonds' && tab !== 'bond' })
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
    enabled: kind !== 'bonds' || tab !== 'bond',
    refetchInterval: 60000,
  })
  const sourceStatus = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources, staleTime: 30000 })
  const tenorQuery = { ...lookup, term_years: term }
  const tenorHistory = useQuery({ queryKey: QK.pbcioObservations('yield_curve', tenorQuery), queryFn: () => api.pbcioObservations('yield_curve', tenorQuery), enabled: kind === 'bonds' && tab === 'curve', refetchInterval: 60000 })
  const spreadParams = { credit_symbol: credit, benchmark_symbol: spreadKind === 'term' ? credit : benchmark, term_years: term, benchmark_term_years: baseTerm, start_date: start, end_date: end }
  const spread = useQuery({
    queryKey: QK.pbcioSpread(spreadParams),
    queryFn: () => api.pbcioSpread(spreadParams),
    enabled: kind === 'bonds' && tab === 'spread' && (spreadKind === 'term' || benchmarkCompatible),
    refetchInterval: 60000,
  })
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
  const displaySourceLabel = observationSource
    ? currentSource?.display_name || String(observationSource)
    : kind !== 'bonds'
      ? sourceStatus.isLoading
        ? '来源读取中'
        : '来源未返回'
      : displayValue(observationSource)
  const provenance = <div className="space-y-2 text-xs leading-6 text-secondary"><p>来源 {displaySourceLabel} · 实际观察日 {displayValue(latestObservation?.date)}{latestObservation?.frequency ? ' · ' + (({ daily: '日频', weekly: '周频', monthly: '月频' } as Record<string, string>)[String(latestObservation.frequency)] || String(latestObservation.frequency)) : ''}</p>{Boolean(latestObservation?.definition ?? latestObservation?.name) && <p>口径 {displayValue(latestObservation?.definition ?? latestObservation?.name)}</p>}{kind === 'bonds' && !tenor.length && <p>所选期限尚无已发布历史</p>}{issues.map(issue => <Notice key={String(issue.id || issue.symbol)} error={String(issue.message || '该来源存在已登记数据问题，请查看数据源管理。')} />)}</div>
  const liveResearchContext = useResearchContext()
  const expectedContextSymbol = tab === 'spread' ? credit : tab === 'bond' ? params.get('bond') || '' : symbol
  const contextReady = liveResearchContext?.route === location.pathname
    && liveResearchContext?.filters?.tab === tab
    && (!expectedContextSymbol || liveResearchContext?.symbol === expectedContextSymbol)
  const contextSource = kind !== 'bonds'
    ? String(observationSource || '')
    : String((tab === 'spread' ? spread.data?.rows.at(-1)?.source : latestObservation?.source) || '')
  const fxContextReady = contextReady
    && liveResearchContext?.page_id === (kind === 'fx' ? 'asset.fx.research' : 'asset.commodity.research')
    && liveResearchContext?.dataset === 'series'
    && liveResearchContext?.generation === observations.data?.generation
    && liveResearchContext?.start_date === start
    && liveResearchContext?.end_date === end
    && liveResearchContext?.filters?.source === contextSource
    && JSON.stringify(liveResearchContext?.symbols ?? []) === JSON.stringify(compareSymbols)
  const aiContextReady = kind !== 'bonds' ? fxContextReady : contextReady
  const curveLabel = curves.find(([id]) => id === symbol)?.[1] || symbol
  const creditLabel = curves.find(([id]) => id === credit)?.[1] || credit
  const benchmarkLabel = curves.find(([id]) => id === benchmark)?.[1] || benchmark
  const sourceLabel = currentSource?.display_name || displayValue(observationSource)
  const fxSourceLabel = displaySourceLabel
  const fxFrequency = formatFrequency(latestObservation?.frequency || (symbol === 'CFETS_RMB.CN' ? 'weekly' : 'daily'))
  const fxRawUnit = unit || String(latestObservation?.unit ?? '')
  const fxUnit = symbol === 'DEXCHUS' && fxRawUnit ? `每美元兑人民币（${fxRawUnit}）` : fxRawUnit
  const fxLatestDate = String(latestObservation?.date || '')
  const fxDirection = symbol === 'DEXCHUS'
    ? '纽约时点报价：上升表示一美元兑换更多人民币，不等同于境内收盘报价。'
    : symbol === 'CFETS_USDCNY.CN'
      ? '中间价：上升表示一美元兑换更多人民币，与人民币升值方向相反。'
      : symbol === 'CFETS_RMB.CN'
        ? '指数上升表示人民币相对一篮子货币走强。'
        : 'DXY 上升表示美元相对主要货币走强。'
  const firstFx = all[0]
  const lastFx = all.at(-1)
  const fxChangeRatio = typeof firstFx?.value === 'number' && typeof lastFx?.value === 'number' && firstFx.value !== 0
    ? (Number(lastFx.value) - Number(firstFx.value)) / Number(firstFx.value)
    : undefined
  const fxSummary = observations.data?.summary?.count
    ? observations.data.summary
    : all.length
      ? {
        count: all.length,
        start_date: String(firstFx?.date || ''),
        end_date: String(lastFx?.date || ''),
        last: lastFx?.value,
        ...(fxChangeRatio === undefined ? {} : { change_ratio: fxChangeRatio }),
      }
      : undefined
  const fxFrequencyLabel = fxFrequency
  const fxComparisonSymbols = compareSymbols.length ? compareSymbols.join('、') : symbol
  const comparisonSnapshotCurrent = Boolean(comparedRange
    && JSON.stringify(comparedRange.symbols) === JSON.stringify(compareSymbols)
    && comparedRange.start === start
    && comparedRange.end === end
    && comparedRange.generation === observations.data?.generation)
  const comparisonUsable = comparisonSnapshotCurrent
    && !comparison.isPending
    && !comparison.error
    && !!comparison.data
    && !comparison.data.reason
    && comparison.data.series.length > 0
  const comparisonStale = Boolean(comparedRange && !comparisonSnapshotCurrent)
  const fq1: BondQuestion = {
    id: 'fx-range',
    title: '当前序列如何变化',
    prompt: `仅使用当前页面所选序列 ${symbol}、区间 ${start} 至 ${end} 的已发布数据，说明区间变化、报价方向与含义、单位、频率、最新观察日和来源；周频数据不按日解释，缺口单独列出。`,
  }
  const fq2Compared = compareSymbols.length >= 2 && comparisonUsable
  const compareDisabledReason = compareSymbols.length < 2
    ? '请先选择至少两个序列。'
    : comparison.isPending
      ? '共同日期比较正在进行，完成后再发送。'
      : comparison.error
        ? '共同日期比较查询失败，重试后再发送。'
        : !comparedRange
          ? '请先执行共同观察区间比较。'
          : !comparisonSnapshotCurrent
            ? '区间或数据版本已变化，请重新执行共同观察区间比较。'
            : comparison.data?.reason || !comparison.data?.series.length
              ? '当前没有可比较的共同观察日。'
              : undefined
  const fq2: BondQuestion = {
    id: 'fx-compare',
    title: '共同日期比较',
    prompt: fq2Compared
      ? `仅使用已加入比较的序列 ${fxComparisonSymbols} 的共同有效观察日，说明各序列区间变化与频率差异；不同频率不做日频对齐、不填补空档，列明各自最新观察日与来源。`
      : `请先选择至少两个序列并执行共同观察区间比较；比较完成后，仅使用本次比较中的序列 ${fxComparisonSymbols} 的共同有效观察日，说明各序列区间变化与频率差异；不同频率不做日频对齐、不填补空档，列明各自最新观察日与来源。`,
    disabledReason: compareDisabledReason,
  }
  const fq3: BondQuestion = {
    id: 'fx-source',
    title: '当前来源与缺口',
    prompt: '检查当前数据集 series 的来源、最新发布日期、覆盖、generation 与已登记问题，说明缺口和补数入口；只用当前页面同源数据，不调用其他资产页面。',
  }
  const cmdQuoteIdentity = symbol === 'DCOILWTICO'
    ? 'WTI 库欣现货价格：EIA 已发布现货价，非期货结算价。'
    : symbol === 'DCOILBRENTEU'
      ? 'Brent 现货价格：EIA 已发布现货价，非期货结算价。'
      : symbol === 'XAUUSD.FXCM'
        ? '黄金现货买入报价：FXCM 现货报价，非 LBMA 定盘价、非期货结算价。'
        : symbol === 'XAGUSD.FXCM'
          ? '白银现货买入报价：FXCM 现货报价，非 LBMA 定盘价、非期货结算价。'
          : '现货报价：非 LBMA 定盘价、非期货结算价。'
  const pageDirectionLabel = kind === 'fx' ? '报价方向' : '报价身份'
  const pageDirection = kind === 'fx' ? fxDirection : cmdQuoteIdentity
  const cmdComparisonSymbols = compareSymbols.length ? compareSymbols.join('、') : symbol
  const cq1: BondQuestion = {
    id: 'cmd-range',
    title: '当前商品如何变化',
    prompt: `仅使用当前页面所选序列 ${symbol}、区间 ${start} 至 ${end} 的已发布数据，说明区间变化、计量单位、现货或报价身份、最新观察日和来源；现货报价不得当作定盘价或期货结算价，缺口单独列出。`,
  }
  const cq2: BondQuestion = {
    id: 'cmd-compare',
    title: '共同日期比较',
    prompt: fq2Compared
      ? `仅使用已加入比较的序列 ${cmdComparisonSymbols} 的共同有效观察日，说明各序列区间变化、单位与频率差异；不做单位换算后的高低比较，不填补空档，列明各自最新观察日与来源。`
      : `请先选择至少两个序列并执行共同观察区间比较；比较完成后，仅使用本次比较中的序列 ${cmdComparisonSymbols} 的共同有效观察日，说明各序列区间变化、单位与频率差异；不做单位换算后的高低比较，不填补空档，列明各自最新观察日与来源。`,
    disabledReason: compareDisabledReason,
  }
  const cq3: BondQuestion = {
    id: 'cmd-source',
    title: '当前来源与缺口',
    prompt: '检查当前数据集 series 的来源、最新发布日期、覆盖、generation 与已登记问题，说明缺口和补数入口；只用当前页面同源数据，不调用其他资产页面。',
  }
  const pageQuestions: BondQuestion[] = kind === 'fx' ? [fq1, fq2, fq3] : [cq1, cq2, cq3]
  const spreadLatest = spread.data?.rows.at(-1)
  const activeDataset = kind === 'bonds'
    ? tab === 'spread'
      ? 'credit_spread'
      : tab === 'bond'
        ? params.get('bond') ? 'bond_valuation' : 'bond_catalog'
        : 'yield_curve'
    : 'series'
  const curveProvider = String(latestObservation?.curve_provider || '编制方未返回')
  const sourceStatusError: BondQueryError = {
    title: '来源状态', error: sourceStatus.error, retry: () => { void sourceStatus.refetch() },
  }
  const fxErrors: BondQueryError[] = [
    { title: '序列查询', error: observations.error, retry: () => { void observations.refetch() } },
    sourceStatusError,
  ]
  const curveErrors: BondQueryError[] = [
    { title: '收益率曲线', error: observations.error, retry: () => { void observations.refetch() } },
    { title: '所选期限历史', error: tenorHistory.error, retry: () => { void tenorHistory.refetch() } },
    sourceStatusError,
  ]
  const spreadErrors: BondQueryError[] = [
    { title: '信用利差', error: spread.error, retry: () => { void spread.refetch() } },
    sourceStatusError,
  ]
  const curveQuestion: BondQuestion = {
    id: 'curve',
    title: '当前期限收益率如何变化',
    prompt: `仅使用当前页面所选曲线 ${curveLabel}（${symbol}，编制方 ${curveProvider}）与期限 ${term} 年、区间 ${start} 至 ${end} 的已发布数据，说明该期限收益率的区间变化、最新观察日 ${latestObservation?.date || '未返回'} 与数据版本 ${tenorHistory.data?.generation ?? observations.data?.generation ?? '未返回'}；不得跨曲线、跨期限补数，缺口单独列出。`,
  }
  const spreadQuestion: BondQuestion = {
    id: 'spread',
    title: '同口径利差如何变化',
    prompt: `仅比较当前 ${creditLabel}（${credit}）与 ${benchmarkLabel}（${benchmark}）在同日期、同编制方、同期限 ${term} 年（基准期限 ${baseTerm} 年）的已发布收益率，区间 ${start} 至 ${end}，说明利差区间变化与最新共同观察日 ${spreadLatest?.date || '未返回'}；两端任一缺失的日期列为不可计算并给原因，不做跨编制方或跨日期对齐。`,
  }
  const sourceBondQuestion = sourceQuestion(
    activeDataset,
    tab === 'spread' ? `${creditLabel} 对 ${benchmarkLabel}` : curveLabel,
    sourceLabel,
    tab === 'spread' ? spread.data?.generation : tenorHistory.data?.generation ?? observations.data?.generation,
    start,
    end,
  )
  const spreadCompatible = spreadKind === 'term' || benchmarkCompatible

  return <>
    <ResearchHeader title={title} path={'资产研究 / ' + title} context={{
      page_id: kind === 'bonds' ? 'asset.bond.research' : kind === 'fx' ? 'asset.fx.research' : 'asset.commodity.research',
      action_ids: [],
      domain: '资产研究', asset_type: kind, symbol: tab === 'spread' ? credit : symbol, start_date: start, end_date: end,
      symbols: compareSymbols, dataset: activeDataset, filters: { tab, term_years: term, curve_date: curveDate, benchmark_symbol: spreadParams.benchmark_symbol, benchmark_term_years: baseTerm, spread_kind: spreadKind, source: contextSource },
      generation: tab === 'spread' ? spread.data?.generation : observations.data?.generation,
    }} />
    <div className="pbcio-body space-y-5">
      {kind === 'bonds' && <Tabs value={tab} choices={[['curve', '利率曲线'], ['spread', '信用利差'], ['bond', '个券查询']]} onChange={value => update({ tab: value })} />}
      {kind === 'bonds' ? (
        tab === 'bond' ? <>
          <BondSearch start={start} end={end} term={term} sources={sourceStatus.data?.sources ?? []} sourceStatusLoading={sourceStatus.isLoading} sourceStatusError={sourceStatus.error} retrySourceStatus={() => { void sourceStatus.refetch() }} />
          <BondActions source="" dataset={activeDataset} symbol={params.get('bond') || ''} start={start} end={end} />
        </> : <>
          <section aria-label="研究对象与条件" className="space-y-3 rounded-lg border border-border p-3">
            <h2 className="font-medium">研究对象与条件</h2>
            <DateRange start={start} end={end} onChange={update} />
            {tab === 'spread' ? <>
              <Tabs value={spreadKind} choices={[['credit', '信用与政策债利差'], ['rating', '等级差'], ['term', '期限差']]} onChange={value => update({ spread_kind: value, ...(value === 'rating' ? { credit: 'CFETS_MTN_AA.CN', benchmark: 'CFETS_MTN_AAA.CN' } : value === 'term' ? { credit: 'CFETS_MTN_AAA.CN' } : { credit: 'CFETS_MTN_AAA.CN', benchmark: 'CFETS_CGB.CN' }) })} />
              <div className="pbcio-controls pbcio-spread-controls">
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
            </> : <>
              <div className="pbcio-controls"><label>研究序列 <select className={inputClass} value={symbol} onChange={event => update({ symbol: event.target.value, date: '' })}>
                {curves.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </select></label></div>
              <div className="pbcio-controls">
                <TermSelect term={term} terms={availableTerms} onChange={value => update({ term: value })} />
                <label className="text-sm">曲线日期 <select className={inputClass} value={curveDate} onChange={event => update({ date: event.target.value })}>
                  {dates.map(day => <option key={day}>{day}</option>)}
                </select></label>
              </div>
            </>}
          </section>

          {tab === 'spread' ? <>
            <section aria-label="当前结论" className="space-y-3 rounded-lg border border-border p-3">
              <h2 className="font-medium">当前结论</h2>
              {!spreadCompatible ? (
                <p className="text-sm text-secondary">当前两端口径不兼容，未计算或展示跨编制方利差。请选择同编制方、同币种的基准。</p>
              ) : <>
                <Notice error={spread.error} loading={spread.isLoading} empty={!spread.isLoading && !(spread.data?.rows.length) ? spread.data?.reason || '当前曲线、基准和期限尚无共同的已发布数据。' : undefined} />
                <WindowSummary summary={spread.data?.summary} unit="bp" />
                {spreadLatest && <p className="text-xs text-secondary">最新共同观察日 {displayValue(spreadLatest.date)} · 来源 {displayValue(spreadLatest.source)} · 编制方 {displayValue(spreadLatest.curve_provider)} · 数据版本 {spread.data?.generation ?? '—'}</p>}
              </>}
            </section>
            <section aria-label="主图与证据" className="space-y-3 rounded-lg border border-border p-3">
              <h2 className="font-medium">主图与证据</h2>
              {spreadCompatible && <>
                <LineChart rows={spread.data?.rows ?? []} scope={credit + benchmark + term} unit="利差（bp）" />
                {!!(spread.data?.rows.length) && <Records rows={spread.data.rows.slice(-30).reverse().map(row => ({ ...row, credit_pct: typeof row.credit_yield === 'number' ? (row.credit_yield * 100).toFixed(4) + '%' : '—', benchmark_pct: typeof row.benchmark_yield === 'number' ? (row.benchmark_yield * 100).toFixed(4) + '%' : '—' }))} columns={[['date', '日期'], ['value', '利差（bp）'], ['credit_pct', '研究收益率'], ['benchmark_pct', '基准收益率'], ['curve_provider', '编制方']]} />}
              </>}
            </section>
            <BondSourceCoverage
              dataset="credit_spread"
              datasetLabel="信用利差"
              sourceLabel={currentSource?.display_name || displayValue(spreadLatest?.source)}
              latestDate={String(spreadLatest?.date || '')}
              frequency={formatFrequency(spreadLatest?.frequency)}
              definition={`${creditLabel} 对 ${benchmarkLabel}，${term} 年 · 共同观察日`}
              generation={spread.data?.generation}
              issues={currentSource?.issues?.filter(issue => issue.status === 'open' && (!issue.symbol || issue.symbol === credit)) || []}
              errors={spreadErrors}
              loading={spread.isLoading}
              empty={!spread.isLoading && !spreadCompatible ? '当前基准口径不兼容，未产生利差结果。' : !spread.isLoading && !(spread.data?.rows.length) ? spread.data?.reason || '当前曲线、基准和期限尚无共同的已发布数据。' : undefined}
              source={String(spreadLatest?.source || '')}
              symbol={credit}
              start={start}
              end={end}
            />
            <BondPageAi questions={[spreadQuestion, sourceBondQuestion]} contextReady={contextReady} loading={spread.isLoading || sourceStatus.isLoading} error={spread.error ?? sourceStatus.error} blockedReason={spreadCompatible ? undefined : '当前基准口径不兼容，问题暂不可发送。'} />
          </> : <>
            <section aria-label="当前结论" className="space-y-3 rounded-lg border border-border p-3">
              <h2 className="font-medium">当前结论</h2>
              <Notice error={observations.error ?? tenorHistory.error} loading={observations.isLoading || tenorHistory.isLoading} empty={!observations.isLoading && !tenor.length ? tenorHistory.data?.reason || observations.data?.reason || '所选期限尚无已发布历史。' : undefined} />
              <WindowSummary summary={tenorHistory.data?.summary} rate unit="%" />
              {latestObservation && <p className="text-xs text-secondary">最新有效观察日 {displayValue(latestObservation.date)} · 来源 {sourceLabel} · 数据版本 {tenorHistory.data?.generation ?? observations.data?.generation ?? '—'}</p>}
            </section>
            <section aria-label="主图与证据" className="space-y-3 rounded-lg border border-border p-3">
              <h2 className="font-medium">主图与证据</h2>
              {curveDate && <section className="rounded-lg border border-border p-3"><h2 className="text-sm font-medium">{curveDate} · 期限曲线</h2><YieldCurveChart rows={chosen.filter(row => row.term_years !== 0)} onSelect={value => update({ term: String(value) })} /></section>}
              <LineChart rows={seriesRows} scope={symbol + term} unit={unit} />
              {!!chosen.length && <Records rows={chosen.map(row => ({
                ...row, term_label: row.term_years === 0 && row.tenor === '0d' ? '0 日（曲线起点）' : formatCurveTerm(Number(row.term_years)),
                yield_pct: typeof row.value === 'number' ? (row.value * 100).toFixed(4) + '%' : '—',
              }))} columns={[['term_label', '期限'], ['yield_pct', '收益率'], ['source', '来源']]} />}
            </section>
            <BondSourceCoverage
              dataset="yield_curve"
              datasetLabel="收益率曲线"
              sourceLabel={sourceLabel}
              latestDate={String(latestObservation?.date || '')}
              frequency={formatFrequency(latestObservation?.frequency)}
              definition={String(latestObservation?.definition ?? latestObservation?.name ?? '')}
              generation={tenorHistory.data?.generation ?? observations.data?.generation}
              issues={issues}
              errors={curveErrors}
              loading={observations.isLoading || tenorHistory.isLoading}
              empty={!observations.isLoading && !tenor.length ? tenorHistory.data?.reason || observations.data?.reason || '所选期限尚无已发布历史。' : undefined}
              source={String(observationSource || '')}
              symbol={symbol}
              start={start}
              end={end}
            />
            <BondPageAi questions={[curveQuestion, sourceBondQuestion]} contextReady={contextReady} loading={observations.isLoading || tenorHistory.isLoading || sourceStatus.isLoading} error={observations.error ?? tenorHistory.error ?? sourceStatus.error} />
          </>}
          <BondActions source={String(observationSource || '')} dataset={activeDataset} symbol={tab === 'spread' ? credit : symbol} start={start} end={end} />
        </>
      ) : <>
        <DateRange start={start} end={end} onChange={update} />
        <div className="pbcio-controls"><label>研究序列 <select className={inputClass} value={symbol} onChange={event => update({ symbol: event.target.value, date: '' })}>
          {(kind === 'fx' ? FX : COMMODITIES).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label></div>
        <p className="text-xs text-secondary">当前可研究序列 4 条，仅覆盖内置参考序列，不代表{kind === 'fx' ? '完整外汇市场' : '完整商品市场'}。</p>
        {provenance}
        <section aria-label="当前结论" className="space-y-3 rounded-lg border border-border p-3">
          <h2 className="font-medium">当前结论</h2>
          {observations.isLoading && <Notice loading />}
          {!observations.isLoading && observations.error && (
            <div className="space-y-2">
              <ActionableError title="序列查询" action="可单独重试当前查询，已成功的来源模块不会被清空。" error={observations.error} />
              <Button onClick={() => { void observations.refetch() }}>重试序列查询</Button>
            </div>
          )}
          {!observations.isLoading && !observations.error && all.length > 0 && (
            <>
              <WindowSummary summary={fxSummary} unit={fxUnit} />
              <Metrics items={[
                { label: pageDirectionLabel, value: pageDirection },
                { label: '单位', value: fxUnit || '未返回' },
                { label: '频率', value: fxFrequencyLabel },
                { label: '最新观察日', value: fxLatestDate || '—' },
                { label: '来源', value: fxSourceLabel },
              ]} />
            </>
          )}
          {!observations.isLoading && !observations.error && !all.length && (
            <div className="space-y-2">
              <p className="text-sm text-secondary">{observations.data?.reason || '该序列尚无已发布数据，可在数据管理查看来源或补数。'}</p>
              <Link className="text-sm text-accent underline" to={'/research/sources?dataset=series'}>补数入口</Link>
            </div>
          )}
        </section>
        <section aria-label="共同日期比较" className="space-y-3"><Button onClick={() => setCompareSymbols(previous => previous.includes(symbol) ? previous.filter(value => value !== symbol) : [...previous.slice(-6), symbol])}>{compareSymbols.includes(symbol) ? '移出比较' : '加入比较'}</Button><span className="ml-3 text-xs text-secondary">{compareSymbols.join(' · ')}</span><Button disabled={compareSymbols.length < 2 || comparison.isPending} onClick={() => comparison.mutate({ symbols: [...compareSymbols], start, end, generation: observations.data?.generation })}>比较共同观察区间</Button><Notice loading={comparison.isPending} error={comparison.error} empty={comparisonStale ? '比较结果已过期，区间或数据版本已变化，请重新比较。' : comparison.data?.reason} />{comparisonUsable && <ComparisonChart series={comparison.data?.series ?? []} scope={kind + '-comparison'} />}<p className="text-xs text-secondary">{kind === 'fx' ? '比较保留各指标原始方向和原币，仅使用共同有效观测日，不填补周频、月频空档。' : '比较保留各指标原始单位和报价身份，仅使用共同有效观察日，不填补空档，不做单位换算后的高低比较。'}</p></section>
        <WindowSummary summary={observations.data?.summary} />
        <LineChart rows={all} scope={symbol} unit={String(all.at(-1)?.unit ?? '')} />
        <Records rows={all.slice(-30).reverse().map(row => ({ ...row, publisher: row.publication_source === 'Federal Reserve Board H.10' ? '美联储 H.10' : row.source === 'eia' ? '美国能源信息署' : row.source === 'fred' ? 'FRED' : row.source }))}
          columns={symbol === 'DEXCHUS' ? [['date', '观察日'], ['value', '每美元兑人民币'], ['publisher', '发布渠道'], ['source_url', '原始记录']]
            : symbol === 'DCOILWTICO' || symbol === 'DCOILBRENTEU' ? [['date', '观察日'], ['value', '每桶美元'], ['publisher', '发布渠道'], ['source_url', '原始记录']]
              : [['date', '日期'], ['value', '原始数值'], ['unit', '单位'], ['frequency', '频率']]} />
        <BondSourceCoverage
          dataset="series"
          datasetLabel={kind === 'fx' ? '外汇序列' : '商品序列'}
          sourceLabel={fxSourceLabel}
          latestDate={fxLatestDate}
          frequency={fxFrequencyLabel}
          definition={pageDirection}
          generation={observations.data?.generation}
          issues={issues}
          errors={fxErrors}
          loading={observations.isLoading || sourceStatus.isLoading}
          empty={
            !observations.isLoading && !observations.error && !observationSource
              ? '当前序列来源未返回，可在数据管理检查来源后补数。'
              : !observations.isLoading && !observations.error && observationSource && !currentSource
                ? sourceStatus.data?.sources.length
                  ? `当前序列来源 ${observationSource} 未在已配置来源中匹配，不能归属到其它来源。`
                  : '当前序列来源尚未配置，可在数据管理启用来源后补数。'
                : !observations.isLoading && !observations.error && !all.length
                  ? observations.data?.reason || '该序列尚无已发布数据，可在数据管理查看来源或补数。'
                  : undefined
          }
          source={String(observationSource || '')}
          symbol={symbol}
          start={start}
          end={end}
        />
        <BondPageAi
          questions={pageQuestions}
          contextReady={aiContextReady}
          loading={observations.isLoading || sourceStatus.isLoading}
          error={observations.error ?? sourceStatus.error}
        />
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

function ratePercent(value: unknown) {
  return typeof value === 'number' ? (value * 100).toFixed(4) + '%' : '—'
}

function BondSearch({ start, end, term, sources, sourceStatusLoading = false, sourceStatusError, retrySourceStatus }: { start: string; end: string; term: number; sources: ResearchSource[]; sourceStatusLoading?: boolean; sourceStatusError?: unknown; retrySourceStatus: () => void }) {
  const location = useLocation()
  const { params, update } = useSelection()
  const liveResearchContext = useResearchContext()
  const q = params.get('q') || ''
  const selected = params.get('bond') || ''
  const search = { q, asset_type: 'bond', limit: 40 }
  const bonds = useQuery({ queryKey: QK.pbcioCatalog(search), queryFn: () => api.pbcioCatalog(search), enabled: !selected })
  const valuationWindow = { symbol: selected, start_date: start, end_date: end }
  const details = useQuery({
    queryKey: QK.pbcioObservations('bond_valuation', valuationWindow), queryFn: () => api.pbcioObservations('bond_valuation', valuationWindow),
    enabled: !!selected, refetchInterval: 60000,
  })
  const profileQuery = useQuery({
    queryKey: QK.pbcioObservations('bond_profiles', { symbol: selected, limit: 1 }),
    queryFn: () => api.pbcioObservations('bond_profiles', { symbol: selected, limit: 1 }), enabled: !!selected,
  })

  const valuations = details.data?.rows ?? []
  const profile = profileQuery.data?.rows[0]
  const newestValuation = valuations.at(-1)
  const defaultBenchmark = newestValuation?.valuation_provider === 'CFETS' ? 'CFETS_CGB.CN' : 'CGB.CN'
  const requestedBenchmark = params.get('bond_benchmark')
  const benchmark = BOND_BENCHMARKS.find(([symbol]) => symbol === requestedBenchmark)?.[0] ?? defaultBenchmark
  const spreadParams = { ...valuationWindow, benchmark_symbol: benchmark }
  const spread = useQuery({
    queryKey: QK.pbcioBondSpread(spreadParams), queryFn: () => api.pbcioBondSpread(spreadParams),
    enabled: !!selected && !!valuations.length, refetchInterval: 60000,
  })
  const result = spread.data
  const latest = result?.rows.at(-1)
  const sourceName = (value: unknown) => sources.find(source => source.name === value)?.display_name ?? displayValue(value)
  const bondSource = String(details.data?.source || newestValuation?.source || '')
  const bondSourceLabel = sourceName(bondSource)
  const bondLabel = String(profile?.name ?? newestValuation?.name ?? selected)
  const benchmarkLabel = BOND_BENCHMARKS.find(([id]) => id === benchmark)?.[1] || benchmark
  const termLabel = latest && typeof latest.remaining_years === 'number'
    ? formatCurveTerm(latest.remaining_years)
    : formatCurveTerm(term)
  const bondIssues = sources.find(source => source.name === bondSource)?.issues?.filter(issue =>
    issue.status === 'open' && (!issue.symbol || issue.symbol === selected)) || []
  const contextReady = liveResearchContext?.route === location.pathname
    && liveResearchContext?.filters?.tab === 'bond'
    && (!selected || liveResearchContext?.symbol === selected)
  const loading = selected
    ? details.isLoading || profileQuery.isLoading || spread.isLoading
    : bonds.isLoading
  const error = selected
    ? profileQuery.error ?? details.error ?? spread.error
    : bonds.error
  const bondQuestion: BondQuestion = {
    id: 'bond',
    title: '个券参考利差依据',
    prompt: `基于当前个券 ${bondLabel}（${selected}）在 ${start} 至 ${end} 的估值或成交口径与所选基准 ${benchmarkLabel}（${benchmark}）的同日期、同编制方、同期限 ${termLabel} 收益率，说明参考利差的期限依据（相邻已发布期限之间线性插值的两端）与不可计算日期原因；不给出买卖判断。`,
  }
  const catalogQuestion: BondQuestion = {
    id: 'catalog',
    title: '当前债券目录查询',
    prompt: `检查当前债券目录查询“${q || '全部债券'}”在 ${start} 至 ${end} 的档案、估值来源与可用字段，说明当前结果边界和补数入口；只使用当前页面已发布的个券目录与估值数据，不输出买卖判断。`,
  }
  const valuationSourceQuestion = sourceQuestion(
    selected ? 'bond_valuation' : 'bond_catalog',
    selected ? bondLabel : (q || '债券目录'),
    selected ? bondSourceLabel : '债券目录',
    selected ? details.data?.generation ?? result?.generation : undefined,
    start,
    end,
  )
  usePageContext({
    page: '资产研究 / 债券 / 个券查询', page_id: 'asset.bond.research', action_ids: [],
    domain: '资产研究', asset_type: 'bond', market: 'CN',
    symbol: selected, dataset: selected ? 'bond_valuation' : 'bond_catalog', start_date: start, end_date: end,
    generation: result?.generation ?? details.data?.generation,
    filters: {
      tab: 'bond', query: q, source: bondSource, benchmark_symbol: benchmark,
      analysis_kind: 'bond_spread', valuation_kind: String(newestValuation?.valuation_kind || ''),
      ...(typeof latest?.remaining_years === 'number' ? { remaining_years: latest.remaining_years } : {}),
    },
  })

  if (!selected) {
    const items = bonds.data?.items ?? []
    return <div className="min-w-0 space-y-5">
      <section aria-label="研究对象与条件" className="space-y-3 rounded-lg border border-border p-3">
        <h2 className="font-medium">研究对象与条件</h2>
        <DateRange start={start} end={end} onChange={update} />
        <input aria-label="搜索债券" className={inputClass} placeholder="债券代码、名称或发行人" value={q} onChange={event => update({ q: event.target.value })} />
      </section>
      <section aria-label="当前结论" className="space-y-3 rounded-lg border border-border p-3">
        <h2 className="font-medium">当前结论</h2>
        <Notice error={bonds.error} loading={bonds.isLoading}
          empty={!bonds.isLoading && !items.length ? '未找到已发布的债券档案。可到数据源同步已有权益的个券资料。' : undefined} />
        {!bonds.isLoading && !bonds.error && items.length > 0 && <p className="text-sm text-secondary">当前目录返回 {items.length} 个可查看的债券档案。</p>}
      </section>
      <section aria-label="主图与证据" className="space-y-3 rounded-lg border border-border p-3">
        <h2 className="font-medium">主图与证据</h2>
        {!!items.length && <Records rows={items} columns={[['name', '债券'], ['symbol', '代码'], ['issuer', '发行人'], ['rating', '评级']]}
          onSelect={row => update({ bond: String(row.symbol), bond_benchmark: '' })} />}
      </section>
      <BondSourceCoverage
        dataset="bond_catalog"
        datasetLabel="债券目录"
        sourceLabel="债券目录"
        frequency="未返回"
        definition={`目录查询 · ${q ? `检索词 ${q}` : '全部已发布债券档案'}`}
        errors={[
          { title: '债券目录', error: bonds.error, retry: () => { void bonds.refetch() } },
          { title: '来源状态', error: sourceStatusError, retry: retrySourceStatus },
        ]}
        loading={bonds.isLoading}
        empty={!bonds.isLoading && !bonds.error && !items.length ? '未找到已发布的债券档案。' : undefined}
        start={start}
        end={end}
      />
      <BondPageAi questions={[catalogQuestion, valuationSourceQuestion]} contextReady={contextReady} loading={loading || sourceStatusLoading} error={error ?? sourceStatusError} />
    </div>
  }

  const bondErrors: BondQueryError[] = [
    { title: '个券档案', error: profileQuery.error, retry: () => { void profileQuery.refetch() } },
    { title: '个券估值', error: details.error, retry: () => { void details.refetch() } },
    { title: '个券参考利差', error: spread.error, retry: () => { void spread.refetch() } },
    { title: '来源状态', error: sourceStatusError, retry: retrySourceStatus },
  ]

  return <div className="min-w-0 space-y-5">
    <section aria-label="研究对象与条件" className="space-y-3 rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-medium">{bondLabel}</h2>
        <Button onClick={() => update({ bond: '', bond_benchmark: '' })}>返回债券目录</Button>
      </div>
      <DateRange start={start} end={end} onChange={update} />
      <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        {[['发行人', profile?.issuer ?? newestValuation?.issuer], ['券种', profile?.type],
          ['票面利率', ratePercent(profile?.coupon_rate_ratio ?? newestValuation?.coupon_rate_ratio)],
          ['债项评级', newestValuation?.rating ?? profile?.rating]].map(([label, value]) =>
          <div key={String(label)} className="min-w-0"><dt className="text-xs text-secondary">{String(label)}</dt><dd className="break-words">{displayValue(value)}</dd></div>)}
      </dl>
    </section>

    <section aria-label="当前结论" className="space-y-3 rounded-lg border border-border p-3">
      <h2 className="font-medium">当前结论</h2>
      <Notice error={profileQuery.error ?? details.error} loading={details.isLoading}
        empty={!details.isLoading && !valuations.length ? details.data?.reason || '所选区间没有已发布的个券收益率。' : undefined} />
      <WindowSummary summary={result?.summary} unit="bp" />
      {latest ? (
        <p className="text-xs text-secondary">最新共同观察日 {displayValue(latest.date)} · 估值/成交来源 {sourceName(latest.source)} · 基准来源 {sourceName(latest.benchmark_source)} · 数据版本 {result?.generation ?? '—'}</p>
      ) : !loading && !error && (
        <p className="text-sm text-secondary">{result?.gaps[0]?.reason || '当前区间尚无可计算的个券参考利差。'}</p>
      )}
    </section>

    <section aria-label="主图与证据" className="space-y-3 rounded-lg border border-border p-3">
      <h2 className="font-medium">主图与证据</h2>
      <Link className="text-sm text-accent underline" to={sourceLinkFor('bond_valuation', bondSource, selected, start, end)}>查看估值来源与更新</Link>
      {valuations.length > 0 && <details className="rounded-lg border border-border p-3">
        <summary className="cursor-pointer text-sm font-medium">原始收益率观测</summary>
        <div className="mt-3"><Records rows={valuations.slice(-30).reverse().map(row => ({
          ...row, measure: row.valuation_kind === 'valuation' ? '估值' : row.valuation_kind === 'transaction' ? '成交' : '来源未注明',
          yield_display: row.unit === 'ratio' ? ratePercent(row.value) : displayValue(row.value),
          display_unit: row.unit === 'ratio' ? '%' : row.unit, source_label: sourceName(row.source),
        }))} columns={[['date', '观测日'], ['measure', '口径'], ['yield_display', '收益率'], ['display_unit', '单位'], ['remaining_years', '剩余年限'], ['source_label', '来源']]} /></div>
      </details>}
      <section className="min-w-0 space-y-3" aria-label="个券参考利差">
        <div className="pbcio-controls">
          <h3 className="font-medium">个券参考利差</h3>
          <label className="text-sm">基准曲线 <select className={inputClass} value={benchmark} onChange={event => update({ bond_benchmark: event.target.value })}>
            {BOND_BENCHMARKS.map(([symbol, label]) => <option key={symbol} value={symbol}>{label}</option>)}
          </select></label>
        </div>
        <Notice error={spread.error} loading={spread.isFetching && !result} empty={result?.reason} />
        {result && latest && <>
          <WindowSummary summary={result.summary} unit="bp" />
          <p className="text-xs text-secondary">编制方 {displayValue(latest.curve_provider)} · 估值来源 {sourceName(latest.source)} · 基准来源 {sourceName(latest.benchmark_source)}</p>
          <LineChart rows={result?.rows ?? []} scope={selected + benchmark} unit="利差（bp）" />
          <details className="rounded-lg border border-border p-3">
            <summary className="cursor-pointer text-sm font-medium">逐日利差与期限依据</summary>
            <div className="mt-3"><Records rows={result.rows.slice(-30).reverse().map(row => ({
              ...row, bond_rate: ratePercent(row.bond_yield), benchmark_rate: ratePercent(row.benchmark_yield),
              bracketing: row.lower_term === row.upper_term ? formatCurveTerm(Number(row.lower_term)) + ' 原发布值' :
                formatCurveTerm(Number(row.lower_term)) + ' ' + ratePercent(row.lower_yield) + ' 至 ' + formatCurveTerm(Number(row.upper_term)) + ' ' + ratePercent(row.upper_yield),
            }))} columns={[['date', '估值日'], ['value', '利差（bp）'], ['bond_rate', '估值到期收益率'],
              ['benchmark_rate', '基准收益率'], ['remaining_years', '剩余年限'], ['bracketing', '期限依据'], ['terms_profile_date', '档案条款生效日']]} /></div>
          </details>
        </>}
        {!!result?.gaps.length && <details className="rounded-lg border border-border p-3" open={!latest}>
          <summary className="cursor-pointer text-sm font-medium">{result.gaps.length} 日无法计算</summary>
          <div className="mt-3"><Records rows={result.gaps.slice(-30).reverse()} columns={[['date', '观测日'], ['reason', '缺失原因']]} /></div>
        </details>}
      </section>
    </section>

    <BondSourceCoverage
      dataset="bond_valuation"
      datasetLabel="个券估值"
      sourceLabel={bondSourceLabel}
      latestDate={String(newestValuation?.date || '')}
      frequency={formatFrequency(newestValuation?.frequency)}
      definition={`${profile?.type ?? newestValuation?.valuation_kind ?? '个券观测'}${newestValuation?.valuation_kind ? ` · ${newestValuation.valuation_kind === 'transaction' ? '成交观测' : '估值观测'}` : ''}`}
      generation={details.data?.generation ?? result?.generation}
      issues={bondIssues}
      gaps={result?.gaps ?? []}
      errors={bondErrors}
      loading={loading}
      empty={!loading && !valuations.length ? details.data?.reason || '所选区间没有已发布的个券收益率。' : undefined}
      source={bondSource}
      symbol={selected}
      start={start}
      end={end}
    />
    <BondPageAi questions={[bondQuestion, valuationSourceQuestion]} contextReady={contextReady} loading={loading || sourceStatusLoading} error={error ?? sourceStatusError} />
  </div>
}
