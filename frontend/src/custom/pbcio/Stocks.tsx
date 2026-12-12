import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { AnalysisKChart } from '@/components/stock-analysis/AnalysisKChart'
import { StockFinancialDetail } from '@/components/financials/StockFinancialDetail'
import { FinancialSyncPanel } from '@/components/data/FinancialSyncPanel'
import { StockPanel } from '@/components/StockPanel'
import { Dashboard } from '@/pages/Dashboard'
import { api, type KlineRow } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { useResearchContext } from '@/lib/researchContext'
import type { ResearchRow } from '@/lib/pbcioTypes'
import type { AssistantContext } from '@/custom/assistant/client'
import { financialMetricsQueryOptions, useFinancialStatus } from '@/lib/useFinancials'
import { PriceReminderForm } from './Reminders'
import { IndexAnalysisPanel } from './IndexAnalysisPanel'
import { IndexConstituentOverview } from './index-analysis/IndexConstituentOverview'
import { InstrumentCoverageTimeline } from './index-analysis/InstrumentCoverageTimeline'
import { IndexMarketOverview } from './index-analysis/MarketOverview'
import { MarketEnvironmentPanel } from './index-analysis/MarketEnvironmentPanel'
import {
  ActionableError, AskAI, Button, CatalogEntries, CatalogLayout, ComparisonChart, DateRange, inputClass, initialDates, LineChart, Notice, Records, ResearchHeader, securityTypeLabel,
  Tabs, Metrics, actionError, basisLabel, displayValue, formatNumber, openPageAssistant, signedNumber, useAssistantAvailability, usePageContext, useSelection,
} from './ui'
import { IndexDiscovery } from './index-research/IndexDiscovery'

const VIEWS = [['overview', '市场概览（A股）'], ['stock', '个股研究'], ['index', '指数'], ['sector', '行业与主题']] as const
const FINANCIAL_VIEWS = [['metrics', '核心指标'], ['income', '利润表'], ['balance_sheet', '资产负债表'], ['cash_flow', '现金流量表'], ['shares', '股本'], ['filings', '披露原文']] as const
const LABELS: Record<string, string> = {
  revenue: '营业收入', operating_cost: '营业成本', gross_profit: '毛利润', operating_profit: '经营利润',
  net_profit: '净利润', net_profit_parent: '归母净利润', eps: '基本每股收益', diluted_eps: '稀释每股收益',
  selling_expense: '销售管理费用', research_expense: '研发费用', income_tax: '所得税',
  net_interest_income: '净利息收入', total_assets: '资产合计', total_liabilities: '负债合计',
  total_equity: '股东权益', current_assets: '流动资产', current_liabilities: '流动负债', cash: '现金',
  inventories: '存货', long_term_debt: '长期借款', short_term_debt: '短期借款',
  net_operating_cash_flow: '经营活动现金流', net_investing_cash_flow: '投资活动现金流',
  net_financing_cash_flow: '融资活动现金流', capital_expenditure: '资本支出',
  shares_outstanding: '期末股数', total_shares: '期末股数', shares_basic: '加权基本股数', shares_diluted: '加权稀释股数',
  gross_interest_income: '利息收入（总额）', interest_expense: '利息费用',
  eps_ads: '基本每 ADS 收益', diluted_eps_ads: '稀释每 ADS 收益',
}

const SOURCE_LABELS: Record<string, string> = {
  tsp: '本机原生历史',
  tushare: 'Tushare',
  tickflow: 'TickFlow',
  'pbcio.demo.bundle': '内置演示数据',
  yahoo: 'Yahoo Finance',
  sec: 'SEC',
  csi: '中证指数',
  fred: 'FRED',
  ifind: '同花顺 iFinD',
  csrc_eid: '中国证监会',
  eastmoney: '东方财富',
  sina: '新浪财经',
  shiller: 'Robert Shiller',
}

function sourceLabel(value: unknown): string {
  const sourceId = String(value || '').trim()
  if (!sourceId) return '来源未说明'
  return SOURCE_LABELS[sourceId.toLowerCase()] || sourceId
}

function isCapabilityError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error || '')
  return /403|forbidden|permission|capabilit|权限|能力/i.test(message)
}

function FinancialStatements({ symbol, name, market }: { symbol: string; name: string; market: string }) {
  const { params, update } = useSelection()
  const qc = useQueryClient()
  const [jobId, setJobId] = useState('')
  const view = params.get('statement') || 'metrics'
  const form = params.get('form') || 'annual'
  const query = { symbol }
  const financials = useQuery({ queryKey: QK.pbcioObservations('financials', query), queryFn: () => api.pbcioObservations('financials', query), enabled: market === 'US' })
  const filings = useQuery({ queryKey: QK.pbcioObservations('filings', query), queryFn: () => api.pbcioObservations('filings', query), enabled: market === 'US' })
  const sync = useMutation({
    mutationFn: async () => {
      const statements = await api.pbcioSync('sec', 'financials', { symbol })
      await api.pbcioSync('sec', 'filings', { symbol })
      return statements
    },
    onSuccess: result => setJobId(result.job?.id || ''), onError: actionError,
  })
  const running = useQuery({ queryKey: QK.pbcioJob(jobId), queryFn: () => api.pbcioJob(jobId), enabled: !!jobId, refetchInterval: queryState => ['queued', 'running'].includes(queryState.state.data?.job.status || 'queued') ? 3000 : false })
  useEffect(() => {
    if (running.data?.job.status === 'succeeded' || running.data?.job.status === 'partial') {
      qc.invalidateQueries({ queryKey: QK.pbcioObservations('financials', { symbol }) })
      qc.invalidateQueries({ queryKey: QK.pbcioObservations('filings', { symbol }) })
    }
  }, [running.data?.job.status, qc, symbol])
  const rows = financials.data?.rows ?? []
  const financialMetadata = financials.data?.metadata ?? {}
  const financialGap = financialMetadata.financial_gap as ResearchRow | undefined
  const annualForm = (row: ResearchRow) => /10-K|20-F|40-F/.test(String(row.form))
  const annualPeriods = new Set((filings.data?.rows ?? []).filter(annualForm).map(row => String(row.period_end)))
  for (const row of rows.filter(annualForm)) {
    if (row.period_start && row.period_end) {
      const days = (Date.parse(String(row.period_end)) - Date.parse(String(row.period_start))) / 86400000
      if (days >= 300 && days <= 400) annualPeriods.add(String(row.period_end))
    }
  }
  const filtered = rows.filter(row => form === 'annual' ? annualForm(row) && (view === 'shares' || !annualPeriods.size || annualPeriods.has(String(row.period_end))) : /10-Q|6-K/.test(String(row.form)))
  const latestFiling = [...(filings.data?.rows ?? [])].filter(row => form === 'annual' ? /10-K|20-F|40-F/.test(String(row.form)) : /10-Q|6-K/.test(String(row.form))).sort((a, b) => String(b.filing_date).localeCompare(String(a.filing_date)))[0]
  const periodRows = filtered.filter(row => view === 'shares' ? row.table === 'shares' : row.table !== 'shares')
  const periods = [...new Set(periodRows.map(row => String(row.period_end ?? row.date)))].sort().reverse()
  const period = params.get('period') || periods[0] || ''
  const selected = filtered.filter(row => String(row.period_end ?? row.date) === period)
    .sort((a, b) => String(b.filing_date).localeCompare(String(a.filing_date)))
  const currencies = [...new Set(selected.map(row => row.currency).filter((value): value is string => typeof value === 'string' && /^[A-Z]{3}$/.test(value)))]
  const currency = params.get('currency') || currencies.find(value => value !== 'USD') || currencies[0] || ''
  const sameCurrency = selected.filter(row => row.currency === currency)
  const starts = [...new Set(sameCurrency.filter(row => row.table === (view === 'cash_flow' ? 'cash_flow' : 'income')).map(row => row.period_start).filter((value): value is string => typeof value === 'string' && !!value))].sort()
  const periodStart = params.get('period_start') || (form === 'annual' ? starts[0] : starts.at(-1)) || ''
  const periodRowsSelected = sameCurrency.filter(row => !row.period_start || row.period_start === periodStart)
  const versions = [...new Map(periodRowsSelected.map(row => [String(row.accession || ''), row])).values()].filter(row => !!row.accession).sort((a, b) => String(b.filing_date).localeCompare(String(a.filing_date)))
  const selectedVersion = params.get('accession') || ''
  const versionRows = selectedVersion ? periodRowsSelected.filter(row => row.accession === selectedVersion) : periodRowsSelected
  const target = view === 'shares' ? selected.find(row => row.table === 'shares') :
    view === 'metrics' ? versionRows.find(row => row.table === 'income') || versionRows[0] : versionRows.find(row => row.table === view)
  const accession = selectedVersion || String(target?.accession || sameCurrency[0]?.accession || '')
  const targetDocument = target?.document_source_url || (filings.data?.rows ?? []).find(row => row.accession === accession)?.source_url || target?.source_url
  const keyFigures = useQuery({
    queryKey: QK.pbcioFinancialMetrics(symbol, period, currency, accession, periodStart),
    queryFn: () => api.pbcioFinancialMetrics(symbol, period, currency, accession, periodStart),
    enabled: market === 'US' && !!period && !!currency && !['shares', 'filings'].includes(view),
  })
  const prior = keyFigures.data?.comparison_rows?.find(row => row.table === view)
  const facts = Object.entries(target ?? {}).filter(([key, value]) => key in LABELS && value !== null)
    .map(([key, value]) => ({ field: LABELS[key], value, previous: prior?.[key] }))
  usePageContext({
    page: '资产研究 / 股票 / 个股研究 / 财务报表', page_id: 'asset.stock.general', action_ids: [],
    domain: '资产研究', asset_type: 'stock', market, symbol,
    report_period: period, currency, dataset: view === 'filings' ? 'filings' : 'financials',
    filters: { statement: view, table: view === 'metrics' ? 'income' : view, form: String(target?.form || ''), report_group: form, accession, period_start: periodStart, source: financials.data?.source || 'sec' }, generation: financials.data?.generation,
  }, market === 'US')
  if (market === 'CN') return <div className="space-y-4"><StockFinancialDetail symbol={symbol} name={name} /><details><summary className="cursor-pointer text-sm text-accent">财务数据覆盖与同步</summary><FinancialSyncPanel /></details></div>
  return <section className="space-y-4">
    <AskAI label="AI 财务分析" prompt="请分析当前公司的所选报告期财务状况，调用research_data及financial_metrics，核收入利润、现金流、偿债和适用的行业科目，保留实际起止期间、原币、提交日期与披露版本。" />
    <Tabs value={view} choices={FINANCIAL_VIEWS} onChange={statement => update({ statement, period_start: '', accession: '', ...(statement === 'shares' || view === 'shares' ? { period: '' } : {}) })} />
    <div className="flex flex-wrap items-center gap-3">
      <Button disabled={sync.isPending || ['queued', 'running'].includes(running.data?.job.status || '')} onClick={() => sync.mutate()}>同步当前公司财报与原件目录</Button>
      {jobId && <span className="text-sm text-secondary">取数任务 {running.data?.job.status || '已提交'} {running.data?.job.error || ''}</span>}
    </div>
    <div className="flex flex-wrap gap-3">
      <label className="text-sm">报告类型 <select value={form} className={inputClass} onChange={event => update({ form: event.target.value, period: '', period_start: '', accession: '' })}>
        <option value="annual">年度报告</option><option value="quarter">季度及其他期间</option>
      </select></label>
      <label className="text-sm">报告截止 <select value={period} className={inputClass} onChange={event => update({ period: event.target.value, period_start: '', accession: '' })}>
        {periods.map(value => <option key={value}>{value}</option>)}
      </select></label>
      {!['balance_sheet', 'shares', 'filings'].includes(view) && !!starts.length && <label className="text-sm">期间起始 <select className={inputClass} value={periodStart} onChange={event => update({ period_start: event.target.value })}>{starts.map(value => <option key={value}>{value}</option>)}</select></label>}
      {view !== 'shares' && <label className="text-sm">原币 <select value={currency} className={inputClass} onChange={event => update({ currency: event.target.value, accession: '' })}>
        {currencies.map(value => <option key={value}>{value}</option>)}
      </select></label>}
      {!['shares', 'filings'].includes(view) && versions.length > 1 && <label className="text-sm">披露版本 <select className={inputClass} value={accession} onChange={event => update({ accession: event.target.value })}>{versions.map(row => <option key={String(row.accession)} value={String(row.accession)}>{String(row.filing_date)} · {String(row.form)} · {String(row.accession)}</option>)}</select></label>}
    </div>
    <Notice loading={financials.isLoading} />
    {(financials.error || filings.error) && (isCapabilityError(financials.error || filings.error)
      ? <ActionableError
          title="当前数据源无此能力或权限"
          action="查看配置或更换来源。"
          error={financials.error || filings.error}
          technicalLabel="财务错误技术详情"
        />
      : <ActionableError
          title="财务数据暂时无法读取"
          action="请稍后重试，或前往数据管理检查数据源配置。"
          error={financials.error || filings.error}
          technicalLabel="财务错误技术详情"
        />)}
    <p className="text-xs text-secondary">{financialMetadata.companyfacts_structured_through ? 'API 标准三表截止' : financialMetadata.structured_through ? '来源三表共同截止' : '同类结构化最近截止'} {String(financialMetadata.companyfacts_structured_through || financialMetadata.structured_through || periods[0] || '尚无')} · 最近同类原件提交 {String(latestFiling?.filing_date || '尚无')} {latestFiling?.source_url ? <a href={String(latestFiling.source_url)} target="_blank" rel="noreferrer" className="text-accent underline">查看原件 ↗</a> : ''}。当前已存原件提取数据的口径另列。</p>
    {financialMetadata.source_transport === 'sec_local_bulk' && <p className="text-xs text-secondary">
      SEC 本地归档 · 归档内最新申报 {String(financialMetadata.archive_latest_filing_date || '尚无')}
      {typeof financialMetadata.archive_latest_filing_form === 'string' && '（' + financialMetadata.archive_latest_filing_form + '）'}
      {typeof financialMetadata.archive_unmatched_financial_rows === 'number' && financialMetadata.archive_unmatched_financial_rows > 0
        && ' · 待核财务记录 ' + financialMetadata.archive_unmatched_financial_rows + ' 条'}
    </p>}
    {financialGap && <Notice empty={'API 覆盖说明：' + String(financialGap.message) + ' 报告期 ' + String(financialGap.period_end)} />}
    {view === 'filings' ? <Records rows={[...(filings.data?.rows ?? [])].sort((a, b) => String(b.filing_date).localeCompare(String(a.filing_date)))} columns={[['filing_date', '提交日期'], ['form', '文书'], ['period_end', '报告截止'], ['source_url', '原件']]} /> : <>
      {target && <div className="text-sm text-secondary">
        {displayValue(target.accounting_standard)} · {displayValue(target.currency)} · 提交 {displayValue(target.filing_date)}
        {Boolean(targetDocument) && <a href={String(targetDocument)} target="_blank" rel="noreferrer" className="ml-3 text-accent underline">原始财报 ↗</a>}
      </div>}
      {target?.data_origin === 'document_derived' && <p className="text-xs text-secondary">数据按发行人同份 20-F 原件提取，金额已换算为原币单位。原披露单位 {String(target.reported_unit)}，金额精度 {String(target.source_precision)}，见 {String(target.source_page)}。普通股与 ADS 每股收益分开保留，每股精度依原披露。</p>}
      {target?.is_derived === true && <p className="text-xs text-secondary">单季推导：{String(target.derivation)}。起止日期按两期累计值的实际期间确定。</p>}
      {view === 'metrics' ? <Records rows={keyFigures.data?.rows ?? []} columns={[['label', '财务指标'], ['value', '数值'], ['unit', '单位'], ['period_start', '期间起始'], ['period_end', '期间截止'], ['definition', '计算及披露口径']]} /> :
        <Records rows={facts} columns={[['field', '科目'], ['value', '原币金额／每股或 ADS 值'], ['previous', prior ? '可比期 ' + String(prior.period_end) : '同口径可比期尚缺']]} />}
      {!facts.length && !financials.isLoading && <Notice empty="该报告类型或期间尚无已发布结构化字段，可查看披露原文或在数据管理中补数。" />}
    </>}
  </section>
}

function periodStart(day: string, frequency: string) {
  const date = new Date(day + 'T00:00:00Z')
  if (frequency === 'week') date.setUTCDate(date.getUTCDate() - (date.getUTCDay() + 6) % 7)
  else date.setUTCDate(1)
  return date.toISOString().slice(0, 10)
}

function InstrumentChart({ symbol, start, end, isIndex = false, latestAvailableDate, latestAvailableLoading = false, latestAvailableError, showSummary = true }: {
  symbol: string
  start: string
  end: string
  isIndex?: boolean
  latestAvailableDate?: string
  latestAvailableLoading?: boolean
  latestAvailableError?: unknown
  showSummary?: boolean
}) {
  const { update } = useSelection()
  const [frequency, setFrequency] = useState('daily')
  const params = { symbol, start_date: start, end_date: end }
  const history = useQuery({ queryKey: QK.pbcioObservations('daily', params), queryFn: () => api.pbcioObservations('daily', params), enabled: !!symbol })
  const technical = useQuery({ queryKey: QK.pbcioTechnical(symbol, start, end), queryFn: () => api.pbcioTechnical(symbol, start, end), enabled: !!symbol && frequency !== 'native' })
  const levelGroups = technical.data?.levels
  const levels = levelGroups && Object.values(levelGroups).some(group => group.length > 0) ? levelGroups : undefined
  const rows = useMemo<KlineRow[]>(() => {
    const daily = (history.data?.rows ?? []).filter(row => ['open', 'high', 'low', 'close'].every(key => typeof row[key] === 'number' && Number.isFinite(row[key]) && Number(row[key]) > 0))
      .map<KlineRow>(row => ({ ...row, date: String(row.date), open: Number(row.open), high: Number(row.high), low: Number(row.low), close: Number(row.close), volume: typeof row.volume === 'number' ? row.volume : undefined }))
    if (frequency === 'daily' || frequency === 'native') return daily
    const groups = new Map<string, KlineRow>()
    for (const row of daily) {
      const key = periodStart(row.date, frequency)
      const old = groups.get(key)
      groups.set(key, old ? { ...old, high: Math.max(old.high, row.high), low: Math.min(old.low, row.low), close: row.close, volume: old.volume != null && row.volume != null ? old.volume + row.volume : undefined } : { ...row, date: key })
    }
    return [...groups.values()]
  }, [history.data, frequency])
  const closeOnlyRows = useMemo(() => {
    if (rows.length || frequency === 'native') return []
    const daily = (history.data?.rows ?? []).flatMap(row =>
      typeof row.date === 'string' && typeof row.close === 'number' && Number.isFinite(row.close) && row.close > 0
        ? [{ ...row, date: row.date }]
        : [])
    if (frequency === 'daily') return daily
    const closes = new Map<string, ResearchRow>()
    for (const row of daily) closes.set(periodStart(row.date, frequency), row)
    return [...closes.values()]
  }, [history.data, rows.length, frequency])
  const lastObservation = history.data?.rows.at(-1)
  const historySettled = history.isSuccess && !history.isFetching
  const gapSettled = historySettled && !latestAvailableLoading
  const hasPublishedHistory = Boolean(latestAvailableDate)
  const chartError = history.error || (!latestAvailableDate ? latestAvailableError : undefined)
  const hasChartError = Boolean(history.error) || (!latestAvailableDate && Boolean(latestAvailableError))
  // A latest published date is stronger evidence than an empty-window
  // response. Do not let a stale generic observation reason send the user
  // back to data management when the only issue is the selected date range.
  const emptyReason = hasPublishedHistory
    ? `${start} 至 ${end} 与已发布日期没有交集。该标的最近已有收盘数据，最新日期为 ${latestAvailableDate}；可直接查看最近一年，不需要重复同步。`
    : history.data?.reason || (latestAvailableError
      ? '已发布历史为空，且最新覆盖日期读取失败；请展开“来源与更新”查看来源卡片和同步任务状态。'
      : isIndex
        ? `${start} 至 ${end} 未取到 ${symbol} 的日线；覆盖查询已经完成，但目录和最新行情都没有返回可用发布日期。请在“来源与更新”核对来源卡片和同步日志。`
        : `${start} 至 ${end} 未取到 ${symbol} 的已发布日线。请先在数据管理核对标的、来源和同步区间。`)
  const useRecentYear = () => {
    if (!latestAvailableDate) return
    const latest = new Date(latestAvailableDate + 'T00:00:00Z')
    if (!Number.isFinite(latest.getTime())) return
    const first = new Date(latest)
    first.setUTCFullYear(first.getUTCFullYear() - 1)
    update({ start: first.toISOString().slice(0, 10), end: latestAvailableDate })
  }
  return <section className="space-y-4">
    {isIndex && <InstrumentCoverageTimeline start={start} end={end} rows={history.data?.rows ?? []}
      summary={history.data?.summary} latestDate={latestAvailableDate} source={history.data?.source} />}
    {showSummary && !!history.data?.rows.length && <Metrics items={[
      { label: '区间价格变化', value: signedNumber(typeof history.data.summary.change_ratio === 'number' ? history.data.summary.change_ratio * 100 : null) + '%', note: '所选来源的价格变化' },
      { label: '价格最大回撤', value: formatNumber(typeof history.data.summary.max_drawdown_ratio === 'number' ? history.data.summary.max_drawdown_ratio * 100 : null) + '%', note: '按有效价格观测计算' },
      { label: '实际观察区间', value: displayValue(history.data.summary.count) + ' 日', note: String(history.data.summary.start_date || '') + ' 至 ' + String(history.data.summary.end_date || '') },
    ]} />}
    <Tabs value={frequency} choices={[
      ['daily', '日线技术'], ['week', '周线'], ['month', '月线'],
      ...(/\.(SH|SZ|BJ)$/.test(symbol) ? [['native', '日线与分时'] as const] : []),
    ]} onChange={setFrequency} />
    <Notice loading={history.isLoading || history.isFetching && !history.data?.rows.length}
      empty={!hasChartError && gapSettled && !history.data?.rows.length ? emptyReason : undefined} />
    {hasChartError && <ActionableError
      title="行情数据暂时无法读取"
      action="请重试，或前往“来源与更新”检查数据源配置。"
      error={chartError}
      technicalLabel="行情错误技术详情"
    />}
    {historySettled && !history.data?.rows.length && latestAvailableLoading && <Notice loading />}
    {gapSettled && !history.data?.rows.length && hasPublishedHistory && (
      <div className="-mt-3">
        <Button onClick={useRecentYear}>查看最近一年指数行情</Button>
      </div>
    )}
    {!!history.data?.rows.length && history.data.rows.length < 30 && <p className="text-xs text-secondary">所选区间实际发布 {history.data.rows.length} 个观察日，未以零变动代替未取得的历史；上市、停牌及来源覆盖需分别核对。</p>}
    {!!closeOnlyRows.length && <>
      <LineChart rows={closeOnlyRows} field="close" scope={symbol + '-close-' + frequency}
        unit={isIndex ? '原指数收盘点位' : '收盘价' + (lastObservation?.currency ? `（${lastObservation.currency}）` : '')} />
      <p className="text-xs text-secondary">当前来源提供收盘序列，四价和成交量以实际提供字段为准。</p>
    </>}
    {frequency === 'native' ? <StockPanel symbol={symbol} showIntraday dateRange={{ start, end }} height={620} /> : !!rows.length && <>
      <AnalysisKChart rows={rows} scopeKey={symbol + frequency} height={440}
        levels={levels} dailyLevelReference={frequency !== 'daily'}
        series={frequency === 'daily' ? technical.data?.series : undefined} seriesDates={frequency === 'daily' ? technical.data?.dates : undefined} />
      <Notice loading={technical.isLoading}
        empty={!technical.error && technical.isSuccess && !levels ? '当前区间暂无日线关键价位。' : undefined} />
      {technical.error && <ActionableError
        title="技术指标暂时无法读取"
        action="请重试，或前往“来源与更新”检查技术数据服务。"
        error={technical.error}
        technicalLabel="技术指标错误技术详情"
      />}
    </>}
    {frequency !== 'native' && !!(rows.length || closeOnlyRows.length) && <div className="text-sm text-secondary">
      {rows.length || closeOnlyRows.length} 个有效周期 · 实际观察 {String(history.data?.summary.start_date || history.data?.rows[0]?.date || '—')} 至 {String(history.data?.summary.end_date || lastObservation?.date || '—')} · 来源 {sourceLabel(lastObservation?.source)}
      {' · 价格口径 ' + (isIndex && lastObservation?.price_basis === 'raw' ? '原指数点位（收益版本按源披露）' : basisLabel(lastObservation?.price_basis))}
      {history.data?.rows.every(row => row.volume == null) && ' · 来源未提供标准化成交量'}
    </div>}
  </section>
}

function numeric(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function percent(value: unknown, digits = 2): string {
  const number = numeric(value)
  return number === null ? '—' : `${number > 0 ? '+' : ''}${number.toFixed(digits)}%`
}

function annualizedVolatility(rows: ResearchRow[]): number | null {
  const closes = rows.map(row => numeric(row.close)).filter((value): value is number => value !== null && value > 0)
  if (closes.length < 3) return null
  const returns = closes.slice(1).map((close, index) => Math.log(close / closes[index]))
  const mean = returns.reduce((sum, value) => sum + value, 0) / returns.length
  const variance = returns.reduce((sum, value) => sum + (value - mean) ** 2, 0) / Math.max(returns.length - 1, 1)
  return Math.sqrt(variance) * Math.sqrt(252) * 100
}

function drawdownFromValues(values: number[]): number | null {
  if (!values.length) return null
  let peak = values[0]
  let drawdown = 0
  for (const value of values) {
    peak = Math.max(peak, value)
    if (peak > 0) drawdown = Math.min(drawdown, value / peak - 1)
  }
  return drawdown * 100
}

function comparePointStats(points: { date: string; value: number }[]) {
  const values = points
    .filter(point => Number.isFinite(point.value))
    .slice()
    .sort((left, right) => left.date.localeCompare(right.date))
  if (values.length < 2) return { start: '', end: '', returnPct: null, drawdownPct: null }
  return {
    start: values[0].date,
    end: values.at(-1)!.date,
    returnPct: (values.at(-1)!.value / values[0].value - 1) * 100,
    drawdownPct: drawdownFromValues(values.map(point => point.value)),
  }
}

function SampleStockResearch({ symbol, start, end, bundleId }: { symbol: string; start: string; end: string; bundleId: string }) {
  const params = { asset_type: 'stock', symbol, start_date: start, end_date: end, bundle_id: bundleId }
  const history = useQuery({
    queryKey: QK.pbcioSampleObservations('daily', params),
    queryFn: () => api.pbcioSampleObservations('daily', params),
    enabled: true,
  })
  const rows = history.data?.rows ?? []
  const closes = rows.map(row => numeric(row.close)).filter((value): value is number => value !== null && value > 0)
  const periodReturn = closes.length > 1 ? (closes.at(-1)! / closes[0]! - 1) * 100 : null
  const volatility = annualizedVolatility(rows)
  const drawdown = drawdownFromValues(closes)
  const latest = rows.at(-1)
  const assistant = useAssistantAvailability()
  const assistantReady = assistant.data?.configured === true
  const questions = [
    '这段内置演示日线的区间收益和波动是多少？',
    '请解释样本数据的来源、截止日和价格口径。',
    '样本数据能否用于真实投资判断？',
  ]

  return (
    <section className="space-y-4" aria-label="离线样本研究">
      <div className="flex flex-wrap items-start justify-between gap-3 rounded-card border border-accent/30 bg-accent/[0.06] p-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-semibold text-foreground">{symbol}</h2>
            <span className="rounded-full bg-accent/15 px-2 py-0.5 text-[10px] font-medium text-accent">sample · synthetic</span>
          </div>
          <p className="mt-1 text-xs text-secondary">离线样本研究 · 内置演示数据，不是真实行情；用于无密钥首次研究。</p>
        </div>
        <span className="rounded-full bg-elevated px-2.5 py-1 text-xs text-secondary">{history.isLoading ? '读取样本…' : `${rows.length} 行 · 截止 ${history.data?.coverage.last_date || '—'}`}</span>
      </div>

      <Notice error={history.error} loading={history.isLoading} />
      {history.error && <Button onClick={() => void history.refetch()}>重试样本</Button>}

      {!!rows.length && <>
        <div className="grid gap-2 sm:grid-cols-3">
          <div className="rounded-lg border border-border p-3"><div className="text-[11px] text-secondary">区间收益</div><div className="mt-1 text-[16px] leading-6 font-semibold">{percent(periodReturn)}</div></div>
          <div className="rounded-lg border border-border p-3"><div className="text-[11px] text-secondary">年化波动</div><div className="mt-1 text-[16px] leading-6 font-semibold">{volatility === null ? '—' : `${volatility.toFixed(2)}%`}</div></div>
          <div className="rounded-lg border border-border p-3"><div className="text-[11px] text-secondary">最大回撤</div><div className="mt-1 text-[16px] leading-6 font-semibold">{percent(drawdown)}</div></div>
        </div>
        <LineChart rows={rows} field="close" scope={`pbcio-sample-${symbol}`} unit="内置演示收盘" />
        <details className="rounded-card border border-border p-3">
          <summary className="cursor-pointer text-sm font-medium text-accent">样本日线与来源</summary>
          <div className="mt-3"><Records rows={rows.slice().reverse()} columns={[['date', '交易日'], ['close', '收盘价'], ['volume', '成交量'], ['source', '来源'], ['price_basis', '价格口径']]} /></div>
          <dl className="mt-3 grid gap-1 text-xs text-secondary sm:grid-cols-2">
            <div>数据模式：sample</div>
            <div>数据原点：synthetic</div>
            <div>来源：{sourceLabel(history.data?.source)}</div>
            <div>截止日：{String(history.data?.coverage.last_date || latest?.date || '—')}</div>
            <div>Bundle：{history.data?.snapshot_id || 'pbcio-demo-2026-12-01-v1'}</div>
            <div>只读：是 · 无网络 · 无凭据</div>
            <div>校验：{history.data?.health.checksum_matched ? '通过' : '待核'}</div>
            <div>价格口径：{basisLabel(latest?.price_basis)}</div>
          </dl>
        </details>
      </>}

      <section aria-label="页面 AI" className="space-y-3 rounded-card border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="font-medium text-foreground">页面 AI</h2><span className="text-xs text-secondary">{assistantReady ? '可基于当前样本提问' : '配置模型后可直接运行下方快捷问题'}</span></div>
        <div className="grid gap-2">
          {questions.map(question => <Button key={question} disabled={!assistantReady} title={assistantReady ? undefined : '配置模型后方可发送'} onClick={() => assistantReady && openPageAssistant(question)}>{question}</Button>)}
        </div>
        {!assistantReady && <Link to="/settings?tab=ai" className="text-sm text-accent underline">去设置页配置</Link>}
      </section>
    </section>
  )
}

function SampleIndexDiagnostic({ symbol, start, end, bundleId }: { symbol: string; start: string; end: string; bundleId: string }) {
  const params = { asset_type: 'index', symbol, start_date: start, end_date: end, bundle_id: bundleId }
  const history = useQuery({
    queryKey: QK.pbcioSampleObservations('daily', params),
    queryFn: () => api.pbcioSampleObservations('daily', params),
    enabled: true,
  })
  const rows = history.data?.rows ?? []
  const closes = rows.map(row => numeric(row.close)).filter((value): value is number => value !== null && value > 0)
  const periodReturn = closes.length > 1 ? (closes.at(-1)! / closes[0]! - 1) * 100 : null

  return (
    <section className="space-y-4" aria-label="指数样本诊断">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-accent/30 bg-accent/[0.06] p-4">
        <div>
          <div className="flex flex-wrap items-center gap-2"><h2 className="text-lg font-semibold text-foreground">{symbol}</h2><span className="rounded-full bg-accent/15 px-2 py-0.5 text-[10px] font-medium text-accent">sample · synthetic</span></div>
          <p className="mt-1 text-xs text-secondary">指数样本诊断 · 只读取内置样本日线；不调用恐贪、估值分位、相对强弱或真实来源健康接口。</p>
        </div>
        <span className="rounded-full bg-elevated px-2.5 py-1 text-xs text-secondary">{rows.length} 行 · 截止 {history.data?.coverage.last_date || '—'}</span>
      </div>
      <Notice error={history.error} loading={history.isLoading} />
      {history.error && <Button onClick={() => void history.refetch()}>重试样本</Button>}
      {!!rows.length && <>
        <div className="rounded-lg border border-border p-3 text-sm text-secondary">
          样本窗口 {String(history.data?.coverage.first_date || rows[0]?.date || '—')} → {String(history.data?.coverage.last_date || rows.at(-1)?.date || '—')}
          {periodReturn !== null && <> · 区间收益 {percent(periodReturn)}</>}
        </div>
        <LineChart rows={rows} field="close" scope={`pbcio-sample-${symbol}`} unit="内置演示指数点位" />
        <Records rows={rows.slice().reverse()} columns={[['date', '交易日'], ['close', '收盘点位'], ['source', '来源'], ['price_basis', '价格口径']]} />
      </>}
      <div className="rounded-md border border-warning/30 bg-warning/5 p-3 text-xs text-warning">
        样本不足：22 个交易日不满足恐贪、估值分位和相对强弱的完整历史要求。本页只展示实际样本观察，不显示零值、中性分或伪造结论。
      </div>
    </section>
  )
}

function useOnlineStatus() {
  const [online, setOnline] = useState(() => typeof navigator === 'undefined' ? true : navigator.onLine)
  useEffect(() => {
    const update = () => setOnline(navigator.onLine)
    window.addEventListener('online', update)
    window.addEventListener('offline', update)
    return () => {
      window.removeEventListener('online', update)
      window.removeEventListener('offline', update)
    }
  }, [])
  return online
}

function CnStockResearch({
  symbol,
  name,
  entity,
  quote,
  start,
  end,
  benchmarkSymbol,
  onBenchmarkChange,
  latestPublishedDate,
  latestPublishedLoading,
  latestPublishedError,
}: {
  symbol: string
  name: string
  entity?: ResearchRow
  quote?: ResearchRow
  start: string
  end: string
  benchmarkSymbol: string
  onBenchmarkChange: (value: string) => void
  latestPublishedDate?: string
  latestPublishedLoading: boolean
  latestPublishedError?: unknown
}) {
  const { params, update } = useSelection()
  const qc = useQueryClient()
  const online = useOnlineStatus()
  const liveContext = useResearchContext()
  const view = params.get('view') || 'price'
  const historyParams = { symbol, start_date: start, end_date: end }
  const history = useQuery({ queryKey: QK.pbcioObservations('daily', historyParams), queryFn: () => api.pbcioObservations('daily', historyParams), enabled: !!symbol })
  const technical = useQuery({ queryKey: QK.pbcioTechnical(symbol, start, end), queryFn: () => api.pbcioTechnical(symbol, start, end), enabled: !!symbol })
  const compare = useQuery({
    queryKey: ['pbcio', 'stock-reference-compare', symbol, benchmarkSymbol, start, end],
    queryFn: () => api.pbcioCompare([symbol, benchmarkSymbol], start, end, 'daily'),
    enabled: !!symbol && !!benchmarkSymbol,
  })
  const sources = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources })
  const coverage = useQuery({ queryKey: QK.pbcioCoverage, queryFn: api.pbcioCoverage })
  const favorites = useQuery({ queryKey: QK.pbcioFavorites, queryFn: api.pbcioFavorites })
  const financialStatus = useFinancialStatus()
  const financials = useQuery({
    ...financialMetricsQueryOptions(symbol),
    enabled: !!symbol && financialStatus.data?.available === true,
  })
  const assistant = useAssistantAvailability()
  const assistantReady = assistant.data?.configured === true
  const [favoritePreview, setFavoritePreview] = useState(false)
  const previousState = useRef('loading')
  const [recovered, setRecovered] = useState(false)

  const rows = history.data?.rows ?? []
  const latest = rows.at(-1)
  const priceBasis = String(quote?.price_basis || latest?.price_basis || '')
  const sourceName = String(quote?.source || history.data?.source || latest?.source || entity?.source || '')
  const source = sources.data?.sources.find(item => item.name === sourceName)
  // tsp 是本机原生仓库身份；注册来源里的旧 display_name 不得把它重新显示为 Tushare。
  const sourceDisplayName = sourceName.toLowerCase() === 'tsp'
    ? '本机原生历史'
    : source?.display_name || sourceLabel(sourceName)
  const currency = String(quote?.currency || latest?.currency || entity?.currency || 'CNY')
  const generation = history.data?.generation
  const favorited = favorites.isSuccess ? favorites.data.symbols.includes(symbol) : undefined
  const actionIds = favorites.isSuccess && favorited === false ? ['research_favorite'] : []
  const latestDate = latestPublishedDate || (typeof latest?.date === 'string' ? latest.date : undefined)
  const stale = !!latestDate && !!end && Date.parse(end) - Date.parse(latestDate) > 10 * 86400000
  const partial = rows.length > 0 && [history.error, compare.error, sources.error, coverage.error, technical.error].some(Boolean)
  const uiState = history.isLoading
    ? 'loading'
    : online === false && rows.length
      ? 'offline'
      : history.error
        ? 'error'
        : rows.length === 0
          ? sourceName ? 'empty' : 'missing_source'
          : stale
            ? 'stale'
            : partial ? 'partial' : 'ready'

  useEffect(() => {
    if ((uiState === 'ready' || uiState === 'partial') && ['error', 'missing_source', 'empty'].includes(previousState.current)) setRecovered(true)
    previousState.current = uiState
  }, [uiState])

  const favoriteMutation = useMutation({
    mutationFn: async () => {
      await api.pbcioFavorite(symbol, true)
      const readback = await api.pbcioFavorites()
      if (!readback.symbols.includes(symbol)) throw new Error('关注写入后 GET 回读未包含当前股票')
      return readback
    },
    onSuccess: result => {
      qc.setQueryData(QK.pbcioFavorites, result)
      setFavoritePreview(false)
    },
  })

  useEffect(() => {
    setFavoritePreview(false)
    favoriteMutation.reset()
  }, [symbol, start, end, benchmarkSymbol])

  const closeValues = rows.map(row => numeric(row.close)).filter((value): value is number => value !== null && value > 0)
  const periodReturn = numeric(history.data?.summary.change_ratio)
    ?? (closeValues.length > 1 ? closeValues.at(-1)! / closeValues[0] - 1 : null)
  const closeDrawdown = drawdownFromValues(closeValues)
  const maxDrawdown = numeric(history.data?.summary.max_drawdown_ratio)
    ?? (closeDrawdown === null ? null : closeDrawdown / 100)
  const volatility = annualizedVolatility(rows)
  const latestClose = numeric(latest?.close)
  const commonSeries = compare.data?.series ?? []
  const commonDates = commonSeries
    .map(series => new Set(series.points.map(point => point.date)))
    .reduce<Set<string> | null>((common, dates) => common
      ? new Set([...common].filter(date => dates.has(date)))
      : dates, null) ?? new Set<string>()
  const benchmarkStats = commonSeries.map(series => ({
    symbol: series.symbol,
    priceBasis: series.price_basis,
    currency: series.currency,
    ...comparePointStats(series.points.filter(point => commonDates.has(point.date))),
  }))
  const commonStart = benchmarkStats.map(item => item.start).filter(Boolean).sort()[0] || ''
  const commonEnd = benchmarkStats.map(item => item.end).filter(Boolean).sort().at(-1) || ''
  const keyLevels = Object.values(technical.data?.levels ?? {}).flat()
    .filter(level => numeric(level.value) !== null)
    .slice(0, 6)
  const latestFinancial = financials.data?.data?.slice().sort((left, right) =>
    String(right.period_end || '').localeCompare(String(left.period_end || '')))[0]
  const context: AssistantContext = {
    page_id: 'asset.stock.detail',
    page: `资产研究 / 股票 / ${name}`,
    domain: '资产研究',
    asset_type: 'stock',
    market: 'CN',
    symbol,
    symbols: [benchmarkSymbol],
    start_date: start,
    end_date: end,
    currency,
    dataset: 'daily',
    generation,
    filters: {
      tab: 'stock',
      view,
      price_basis: priceBasis,
      source: sourceName,
      benchmark_symbol: benchmarkSymbol,
      data_mode: 'published',
      statement: '',
      ui_state: uiState,
    },
    action_ids: actionIds,
  }
  usePageContext(context, true, 1)

  const sourceLink = '/settings?' + new URLSearchParams({
    tab: 'data-sources', source_view: 'routing', dataset: 'daily', symbol, market: 'CN', source: sourceName,
  })
  const financialSourceLink = '/settings?tab=data-sources'
  const coverageRow = coverage.data?.datasets.find(item => item.dataset === 'daily' && (!sourceName || item.source === sourceName))
  const recentYear = () => {
    const anchor = latestDate || end
    if (!anchor || !Number.isFinite(Date.parse(anchor))) return
    const first = new Date(anchor + 'T00:00:00Z')
    first.setUTCFullYear(first.getUTCFullYear() - 1)
    update({ start: first.toISOString().slice(0, 10), end: anchor })
  }
  const stateText: Record<string, string> = {
    loading: '正在读取', ready: '已就绪', empty: '区间无观察', missing_source: '缺来源',
    partial: '部分完成', error: '读取失败', offline: '离线', stale: '待更新',
  }
  const priceQuestions = [
    {
      id: 'stock-risk',
      label: '当前股票最近走势、波动和主要风险是什么？',
      prompt: `请仅使用与当前页面同源的已发布日线和技术分析，说明 ${symbol} 在 ${start} 至 ${end} 的走势、波动和主要风险，列明价格口径、来源和最新数据日期。`,
      action: false,
    },
    {
      id: 'stock-compare',
      label: `比较 ${symbol} 与 ${benchmarkSymbol} 在当前共同有效区间的走势、回撤和关键价位风险`,
      prompt: `比较 ${symbol} 与 ${benchmarkSymbol} 在当前共同有效区间的走势、回撤和关键价位风险。逐项列出实际共同区间、区间收益、最大回撤、技术价位、价格口径、来源和最新数据日期，说明数据缺口。`,
      action: false,
    },
    {
      id: 'stock-source',
      label: '当前来源和截止日是否新鲜，存在哪些缺口？',
      prompt: `检查 ${symbol} 的当前来源、最新数据日期、价格口径、覆盖和历史数据更新时间，说明是否存在陈旧、缺授权或部分失败。`,
      action: false,
    },
  ]
  const financialQuestions = [
    {
      id: 'financial-period',
      label: '解释当前报告期的财务摘要、同比和风险',
      prompt: `请仅根据当前财务报表子视图的 ${String(latestFinancial?.period_end || '当前报告期')}、原财务服务口径和当前页签，解释收入、利润、ROE、毛利率与同比，列明报告期、披露日和缺口。`,
      action: false,
    },
    {
      id: 'financial-source',
      label: '当前财务来源、报告期和缺口是否可核对？',
      prompt: `检查 ${symbol} 当前财务报告期、原财务服务来源、披露日和页签，说明可核对项与缺失项，不调用价格比较或其他财务数据路径。`,
      action: false,
    },
  ]
  const pageQuestions = [
    ...(view === 'financial' ? financialQuestions : priceQuestions),
    ...(actionIds.includes('research_favorite') ? [{
      id: 'stock-favorite',
      label: '把当前股票加入关注',
      prompt: `请把 ${symbol} 加入关注。先展示当前状态、目标状态、操作对象和完成后的确认方式，等待确认后再执行。`,
      action: true,
    }] : []),
  ]
  const pageContextMatchesView = view === 'financial'
    ? liveContext?.dataset === 'financials' && liveContext?.symbol === symbol
    : liveContext?.dataset === 'daily' && liveContext?.symbol === symbol

  return <>
    <section aria-label="研究对象与条件" className="space-y-3 rounded-card border border-border bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-xl font-semibold text-foreground">{name}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-secondary">
            <span className="rounded-full bg-elevated px-2 py-0.5">A 股</span>
            <span className="rounded-full bg-accent/10 px-2 py-0.5 text-accent">我的已发布数据</span>
            <span className="font-mono">{symbol}</span>
            <span>原币 {currency || '—'}</span>
            {view === 'financial'
              ? <><span>报告期 {String(latestFinancial?.period_end || '待核')}</span><span>来源 原财务服务</span></>
              : <span>价格口径 {basisLabel(priceBasis)}</span>}
          </div>
        </div>
        <span className="rounded-full border border-border bg-elevated px-2.5 py-1 text-xs font-medium text-secondary" aria-label="页面状态">
          {stateText[uiState] || uiState}
        </span>
      </div>
      <DateRange start={start} end={end} onChange={update} />
      <Tabs value={view} choices={[['price', '行情与技术'], ['financial', '财务报表']]} onChange={nextView => update({
        view: nextView,
        statement: nextView === 'financial' ? params.get('statement') || 'metrics' : '',
      })} />
      <div className="grid gap-3 text-xs text-secondary sm:grid-cols-2">
        <label className="space-y-1">比较基准
          <input aria-label="个股比较基准" className={inputClass + ' block w-full'} value={benchmarkSymbol} onChange={event => onBenchmarkChange(event.target.value)} />
        </label>
        <div className="space-y-1">{view === 'financial' ? '报告期与披露' : '实际发布日期'}
          <div className="min-h-9 rounded-md border border-border/60 bg-base/40 px-3 py-2 text-foreground">
            {view === 'financial'
              ? `${String(latestFinancial?.period_end || '报告期待核')} · 披露 ${String(latestFinancial?.announce_date || '待核')}`
              : `${latestDate || '读取中或尚无已发布数据'} · 来源 ${sourceDisplayName} · 覆盖 ${rows.length || coverageRow?.rows || 0} 个观察日`}
          </div>
        </div>
      </div>
      {recovered && <p className="text-xs text-emerald-600 dark:text-emerald-400">数据读取已恢复，当前使用新的发布日期和数据版本，无需重启。</p>}
    </section>

    <section aria-label="当前结论" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-medium text-foreground">当前结论</h2>
        <span className="text-xs text-muted">只描述历史位置，不构成买卖信号</span>
      </div>
      {history.isLoading ? <Notice loading /> : <Metrics items={[
        { label: '最近有效收盘', value: <>{formatNumber(latestClose, latestClose !== null && latestClose < 10 ? 4 : 2)} <span className="text-sm font-normal">{currency}</span></>, note: `${String(latest?.date || latestPublishedDate || '—')} · ${basisLabel(priceBasis)}` },
        { label: '所选区间变化', value: periodReturn === null ? '—' : percent(periodReturn * 100), note: rows.length ? `${start} 至 ${end}` : '无有效观察' },
        { label: '年化波动', value: volatility === null ? '—' : `${volatility.toFixed(2)}%`, note: '按实际相邻收盘收益计算，年化因子 252' },
        { label: '最大回撤', value: maxDrawdown === null ? '—' : percent(maxDrawdown * 100), note: '所选区间峰值至谷值' },
      ]} />}
      {history.error && <div className="space-y-2"><ActionableError
        title="历史行情暂时无法读取"
        action="请重试，或前往“来源与更新”检查数据源配置。"
        error={history.error}
        technicalLabel="日线错误技术详情"
      /><Button onClick={() => { void history.refetch() }}>重试日线</Button></div>}
      {!history.isLoading && !history.error && !rows.length && (
        <Notice empty={latestDate
          ? `${start} 至 ${end} 与已发布日期没有交集。最近有效日为 ${latestDate}，可查看最近一年。`
          : `${start} 至 ${end} 暂无已发布观察，请核对来源、权限和同步状态。`} />
      )}
      {uiState === 'offline' && <p className="text-xs text-danger">当前离线，页面仅展示本地已发布历史，不能声称读取了最新外部数据。</p>}
      {uiState === 'stale' && <p className="text-xs text-amber-600 dark:text-amber-400">最新有效日为 {latestDate}，距离所选截止日较久。结论基于旧快照，来源和计划日期需另行核对。</p>}
    </section>

    <section aria-label="主图与技术证据" className="space-y-3">
      <h2 className="font-medium text-foreground">行情与技术证据</h2>
      {!!rows.length && <InstrumentChart symbol={symbol} start={start} end={end}
        latestAvailableDate={latestPublishedDate} latestAvailableLoading={latestPublishedLoading}
        latestAvailableError={latestPublishedError} showSummary={false} />}
      {!!keyLevels.length && <div aria-label="关键价位风险" className="rounded-card border border-border bg-surface p-3">
        <div className="mb-2 text-xs font-medium text-secondary">关键技术价位风险</div>
        <div className="flex flex-wrap gap-2">
          {keyLevels.map((level, index) => <span key={`${String(level.type)}-${index}`} className="rounded-full bg-elevated px-2.5 py-1 text-xs text-secondary">
            {String(level.label || level.type || '价位')} · {formatNumber(level.value, 2)}
          </span>)}
        </div>
      </div>}
      {!!rows.length && <details className="rounded-card border border-border bg-surface p-3">
        <summary className="cursor-pointer text-sm font-medium text-accent">最近价格与来源明细</summary>
        <div className="mt-3"><Records rows={rows.slice(-10).reverse().map((row, index, reversed) => ({
          ...row,
          source: sourceLabel(row.source),
          price_basis: basisLabel(row.price_basis),
          close_change_pct: index + 1 < reversed.length && numeric(reversed[index + 1].close) && numeric(row.close)
            ? percent((Number(row.close) / Number(reversed[index + 1].close) - 1) * 100)
            : '—',
        }))} columns={[['date', '交易日'], ['close', '收盘价'], ['close_change_pct', '较前一交易日（%）'], ['volume', '成交量'], ['source', '来源'], ['price_basis', '价格口径']]} /></div>
      </details>}
      {technical.error && <div className="space-y-2"><ActionableError
        title="技术指标暂时无法读取"
        action="请重试，或前往“来源与更新”检查技术数据服务。"
        error={technical.error}
        technicalLabel="技术指标错误技术详情"
      /><Button onClick={() => { void technical.refetch() }}>重试技术</Button></div>}
    </section>

    <section aria-label="财务摘要与基准比较" className="space-y-4">
      <div aria-label="财务摘要" className="rounded-card border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-medium text-foreground">财务摘要</h2>
          <span className="text-xs text-muted">来源：原财务服务</span>
        </div>
        {view !== 'financial' && (financialStatus.isLoading ? <Notice loading /> : financialStatus.error
          ? <div className="space-y-2"><ActionableError
              title="财务来源状态暂时无法读取"
              action="请重试，或前往数据源配置检查连接。"
              actionLink={{ label: '前往数据源配置', to: financialSourceLink }}
              error={financialStatus.error}
              technicalLabel="财务来源状态技术详情"
            /><Button onClick={() => { void financialStatus.refetch() }}>重试财务状态</Button></div>
          : financialStatus.data?.available === false
            ? <ActionableError
                title="当前数据源暂不支持财务报表"
                action="可查看配置或切换来源。"
                actionLink={{ label: '前往数据源配置', to: financialSourceLink }}
                error={null}
                technicalLabel="财务来源技术详情"
              />
            : financials.isLoading ? <Notice loading /> : financials.error ? (isCapabilityError(financials.error)
              ? <ActionableError
                  title="当前数据源暂不支持财务报表"
                  action="可查看配置或切换来源。"
                  actionLink={{ label: '前往数据源配置', to: financialSourceLink }}
                  error={financials.error}
                  technicalLabel="财务错误技术详情"
                />
              : <ActionableError
                  title="财务数据暂时无法读取"
                  action="请稍后重试，或前往数据源配置检查连接和权限。"
                  actionLink={{ label: '前往数据源配置', to: financialSourceLink }}
                  error={financials.error}
                  technicalLabel="财务错误技术详情"
                />) : latestFinancial ? <>
          <div className="mt-2 text-xs text-secondary">{String(latestFinancial.period_end || '—')} · {String(latestFinancial.accounting_standard || '会计准则未提供')} · {String(latestFinancial.currency || 'CNY')} · 披露 {String(latestFinancial.announce_date || '—')}</div>
          <Metrics items={[
            { label: '营业收入', value: formatNumber(latestFinancial.revenue, 0), note: '原币金额' },
            { label: '归母净利润', value: formatNumber(latestFinancial.net_income_attributable ?? latestFinancial.net_income, 0), note: '原币金额' },
            { label: 'ROE', value: percent(latestFinancial.roe), note: '来源报告期口径' },
            { label: '毛利率', value: percent(latestFinancial.gross_margin), note: '来源报告期口径' },
            { label: '营收同比', value: percent(latestFinancial.revenue_yoy), note: '同口径同比' },
            { label: '净利润同比', value: percent(latestFinancial.net_income_yoy), note: '同口径同比' },
          ]} />
        </> : <Notice empty="原财务服务尚无可用报告期。可展开完整财务报表查看覆盖与同步入口。" />)}
        <Button onClick={() => update({ view: view === 'financial' ? 'price' : 'financial', statement: view === 'financial' ? '' : 'metrics' })}>
          {view === 'financial' ? '收起完整财务报表' : '展开完整财务报表'}
        </Button>
        {view === 'financial' && <div className="mt-4"><StockFinancialDetail
          symbol={symbol}
          name={name}
          parentContext={context}
          assistantReady={assistantReady}
          assistantLoading={assistant.isLoading}
        /><details className="mt-3"><summary className="cursor-pointer text-sm text-accent">财务数据覆盖与同步</summary><FinancialSyncPanel /></details></div>}
      </div>

      <div aria-label="股票与基准比较" className="rounded-card border border-border bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-medium text-foreground">相对 {benchmarkSymbol === '000300.SH' ? '沪深300' : benchmarkSymbol}</h2>
          <span className="text-xs text-muted">实际共同区间 {commonStart || '—'} 至 {commonEnd || '—'}</span>
        </div>
        {compare.isLoading ? <Notice loading /> : <>{compare.data?.reason && <Notice empty={compare.data.reason} />}
          {!!benchmarkStats.length && <div className="mt-3 grid gap-3 md:grid-cols-2">
            {benchmarkStats.map(item => <div key={item.symbol} className="rounded-md border border-border/60 bg-base/40 p-3 text-sm">
              <div className="font-medium">{item.symbol === symbol ? name : item.symbol === '000300.SH' ? '沪深300' : item.symbol}</div>
              <div className="mt-1 text-xs text-secondary">{item.symbol} · {basisLabel(item.priceBasis)} · {item.currency || '—'}</div>
              <div className="mt-2 space-y-1 text-xs">
                <div>区间收益 {percent(item.returnPct)}</div>
                <div>最大回撤 {percent(item.drawdownPct)}</div>
              </div>
            </div>)}
          </div>}
          {!!commonSeries.length && <div className="mt-3"><ComparisonChart series={commonSeries} scope={`${symbol}-${benchmarkSymbol}-common`} /></div>}
          {compare.error && <div className="space-y-2"><ActionableError
            title="股票与基准比较暂时无法读取"
            action="已成功的行情和来源结果仍保留，请重试比较模块。"
            error={compare.error}
            technicalLabel="比较错误技术详情"
          /><Button onClick={() => { void compare.refetch() }}>重试比较</Button></div>}
        </>}
        {compare.data?.warnings?.map(warning => <p key={warning} className="mt-2 text-xs text-secondary">{warning}</p>)}
        <p className="mt-2 text-xs text-secondary">共同日期才纳入归一走势。股票与基准保留各自原币和价基，未做汇率转换，不把收益版本差异直接解释为超额收益。</p>
      </div>
    </section>

    <section aria-label="来源与覆盖" className="space-y-2 rounded-card border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-medium text-foreground">来源与覆盖</h2><Link to={sourceLink} className="text-xs text-accent underline">来源与更新 ↗</Link></div>
      <dl className="grid gap-2 text-xs text-secondary sm:grid-cols-2">
        <div><dt className="inline text-muted">来源 </dt><dd className="inline">{view === 'financial' ? '原财务服务' : sourceDisplayName}</dd></div>
        <div><dt className="inline text-muted">最新有效日期 </dt><dd className="inline">{view === 'financial' ? String(latestFinancial?.period_end || '—') : latestDate || '—'}</dd></div>
        <div><dt className="inline text-muted">价格口径 </dt><dd className="inline">{view === 'financial' ? '原币财务披露' : basisLabel(priceBasis)}</dd></div>
        <div><dt className="inline text-muted">覆盖 </dt><dd className="inline">{view === 'financial'
          ? latestFinancial ? `报告期 ${String(latestFinancial.period_end || '—')} · 披露 ${String(latestFinancial.announce_date || '—')}` : '尚无可用报告期'
          : coverageRow ? `${coverageRow.rows} 行 · ${coverageRow.first_date || '—'} 至 ${coverageRow.last_date || '—'}` : rows.length ? `${rows.length} 行 · ${String(history.data?.summary.start_date || rows[0]?.date)} 至 ${String(history.data?.summary.end_date || latest?.date)}` : '尚无可用覆盖'}</dd></div>
      </dl>
      <details aria-label="来源与证据详情" className="rounded-md border border-border/60 bg-base/40 p-3 text-xs text-secondary">
        <summary className="cursor-pointer font-medium text-accent">来源与证据</summary>
        <dl className="mt-2 grid gap-1 sm:grid-cols-2">
          <div>dataset：{view === 'financial' ? 'financials' : 'daily'}</div>
          <div>generation：{generation ?? '—'}</div>
          <div>原始代码：{symbol}</div>
          <div>页面对象：asset.stock.detail</div>
        </dl>
      </details>
      {source?.issues?.map((issue, index) => <p key={index} className="text-xs text-amber-600 dark:text-amber-400">{String(issue.message || issue.status || '来源问题待核')}</p>)}
      {(sources.error || coverage.error) && <div className="space-y-2">
        <ActionableError
          title="来源或覆盖信息暂时无法读取"
          action="请重试对应模块，或前往“来源与更新”检查数据源配置。"
          actionLink={{ label: '前往来源与更新', to: sourceLink }}
          error={sources.error || coverage.error}
          technicalLabel="来源覆盖错误技术详情"
        />
        <div className="flex flex-wrap gap-2">
          {sources.error && <Button onClick={() => { void sources.refetch() }}>重试来源</Button>}
          {coverage.error && <Button onClick={() => { void coverage.refetch() }}>重试覆盖</Button>}
        </div>
      </div>}
      {uiState === 'partial' && <p className="text-xs text-amber-600 dark:text-amber-400">部分模块失败，已成功的历史与技术结果继续保留。使用对应模块的重试入口，不重置整页。</p>}
    </section>

    <section aria-label="页面 AI" className="space-y-3 rounded-card border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-medium text-foreground">页面 AI</h2>
        <span className="text-xs text-secondary">{view === 'financial'
          ? `${symbol} · ${String(latestFinancial?.period_end || '报告期待核')} · 原财务服务`
          : `${symbol} · ${start} 至 ${end} · ${basisLabel(priceBasis)} · 来源 ${sourceDisplayName}`}</span>
      </div>
      {!assistantReady && <p className="text-xs text-secondary">{assistant.isLoading ? '正在读取模型状态…' : '配置模型后可直接运行下方快捷问题。'}<Link to="/settings?tab=ai" className="ml-2 text-accent underline">去配置模型</Link></p>}
      {!pageContextMatchesView && <p className="text-xs text-secondary">正在同步当前页面的 AI 上下文…</p>}
      <div aria-label="页面 AI 问题" className="grid min-w-0 max-w-full grid-cols-1 gap-2">
        {pageQuestions.map(question => <Button key={question.id} disabled={!assistantReady || !pageContextMatchesView}
          title={!pageContextMatchesView ? '正在同步当前页面 AI 上下文' : assistantReady ? undefined : '配置模型后方可发送'}
          wrap
          onClick={() => { if (assistantReady && pageContextMatchesView) openPageAssistant(question.prompt) }}>
          {question.action ? `关注${name}` : question.label}
        </Button>)}
      </div>
    </section>

    <section aria-label="页面动作" className="space-y-3 rounded-card border border-border bg-surface p-4">
      <h2 className="font-medium text-foreground">可以继续</h2>
      <div className="flex flex-wrap gap-2">
        <Button onClick={recentYear}>查看最近一年</Button>
        <Button onClick={() => update({ view: 'financial', statement: 'metrics' })}>查看完整财务</Button>
      </div>
      <div className="rounded-md border border-border/60 bg-base/40 p-3">
        {favorites.isLoading ? <span className="text-sm text-secondary">关注状态读取中，写入动作暂不可用。</span>
          : favorites.error ? <div className="space-y-2"><ActionableError
              title="无法确认关注状态，本次操作未保存，请重试"
              action="重新读取关注列表后再操作。"
              error={favorites.error}
              technicalLabel="关注状态技术详情"
            /><Button onClick={() => { void favorites.refetch() }}>重试读取</Button></div>
            : favorited ? <span className="text-sm text-emerald-600 dark:text-emerald-400">已确认关注成功，来源为 {sourceDisplayName}</span>
              : <Button onClick={() => { favoriteMutation.reset(); setFavoritePreview(true) }}>加入关注</Button>}
      </div>
      {favoritePreview && <div aria-label="关注动作预览" className="space-y-2 rounded-md border border-accent/30 bg-accent/5 p-3 text-sm">
        <div className="font-medium">确认加入关注</div>
        <div>{name} · <span className="font-mono">{symbol}</span> · A 股</div>
        <div>当前未关注 → 目标已关注</div>
        <div className="grid gap-1 text-xs text-secondary">
          <div>只影响当前股票的关注列表，不影响其他股票。</div>
          <div>确认前不会写入。</div>
          <div>不会重复关注：同一股票重复确认也只保留一条。</div>
          <div>完成后会回读确认：只有关注列表出现该股票才显示成功。</div>
          <div>回执位置：当前股票页。</div>
        </div>
        {favoriteMutation.error && <ActionableError
          title="关注结果未能确认，本次操作未保存，请重试"
          action="请重新读取关注列表后再确认。"
          error={favoriteMutation.error}
          technicalLabel="关注结果技术详情"
        />}
        <div className="flex flex-wrap gap-2">
          <Button disabled={favoriteMutation.isPending} onClick={() => favoriteMutation.mutate()}>{favoriteMutation.isPending ? '写入并回读中…' : '确认加入关注'}</Button>
          <Button disabled={favoriteMutation.isPending} onClick={() => { favoriteMutation.reset(); setFavoritePreview(false) }}>取消</Button>
        </div>
      </div>}
    </section>
  </>
}

export function Stocks({ focus }: { focus?: 'index' } = {}) {
  const { params, update } = useSelection()
  const [locationParams, setLocationParams] = useSearchParams()
  const qc = useQueryClient()
  const defaults = initialDates()
  const tab = focus === 'index' ? 'index' : (params.get('tab') || 'overview')
  const market = params.get('market') || 'CN'
  const symbol = params.get('symbol') || ''
  const start = params.get('start') || defaults.start
  const end = params.get('end') || defaults.end
  const isSample = params.get('data_mode') === 'sample'
  const bundleId = params.get('bundle_id') || 'pbcio-demo-2026-12-01-v1'
  const sampleAssetType: 'stock' | 'index' = focus === 'index' || tab === 'index' || tab === 'sector' ? 'index' : 'stock'
  const sampleParams = {
    asset_type: sampleAssetType,
    symbol,
    start_date: start,
    end_date: end,
    bundle_id: bundleId,
  }
  const sampleHistory = useQuery({
    queryKey: QK.pbcioSampleObservations('daily', sampleParams),
    queryFn: () => api.pbcioSampleObservations('daily', sampleParams),
    enabled: isSample && !!symbol,
  })
  const search = params.get('q') || ''
  const category = params.get('category') || ''
  const exchange = params.get('exchange') || ''
  const securityType = params.get('security_type') || ''
  const offset = Number(params.get('offset') || 0)
  const scope = params.get('scope') || 'common'
  const catalogParams = { asset_type: tab === 'index' || tab === 'sector' ? 'index' : 'stock', market, q: search, category, exchange, security_type: securityType, common_only: tab === 'index' && scope === 'common' && !search && !category ? 1 : 0, offset, limit: 40 }
  const directory = useQuery({ queryKey: QK.pbcioCatalog(catalogParams), queryFn: () => api.pbcioCatalog(catalogParams), enabled: !isSample && tab !== 'overview' && tab !== 'basis' })
  const catalogCoverage = useQuery({ queryKey: QK.pbcioCoverage, queryFn: api.pbcioCoverage, enabled: !isSample && tab === 'stock' && market === 'CN' && !symbol })
  const selectedQuery = { q: symbol, limit: 20 }
  const selected = useQuery({ queryKey: QK.pbcioCatalog(selectedQuery), queryFn: () => api.pbcioCatalog(selectedQuery), enabled: !!symbol && !isSample })
  const entity = selected.data?.items.find(row => row.symbol === symbol)
  const directoryEntity = (directory.data?.items ?? []).find(row => row.symbol === symbol)
  const issuerCoverage = directory.data?.issuer_classification
  const quoteParams = { symbol, limit: 2 }
  const latestQuote = useQuery({ queryKey: QK.pbcioObservations('daily', quoteParams), queryFn: () => api.pbcioObservations('daily', quoteParams), enabled: !!symbol && !isSample, refetchInterval: isSample ? false : 60000 })
  // IDX-ALIAS-01 successor：前端不猜映射。旧 URL 先原样请求，只有当后端
  // observations 对同一请求回读出不同的官方 symbol 时，才用 replace 更新地址；
  // 后端没有 canonical 回应时 URL 保持原样。
  const quotedSymbol = isSample
    ? String(sampleHistory.data?.object.id || sampleHistory.data?.rows[0]?.symbol || '')
    : typeof latestQuote.data?.symbol === 'string' ? latestQuote.data.symbol : ''
  useEffect(() => {
    const current = locationParams.get('symbol') || ''
    if (current && quotedSymbol && quotedSymbol !== current) {
      setLocationParams(previous => {
        const next = new URLSearchParams(previous)
        next.set('symbol', quotedSymbol)
        return next
      }, { replace: true })
    }
  }, [quotedSymbol, locationParams, setLocationParams])
  // fail closed：只有后端目录按当前代码返回了同码对象（entity）才视为身份已确认，
  // 才允许把 symbol 写入比较集与页面 AI 上下文；别名查询会命中官方行、find 失败，
  // 因此确认前一律不发布，前端不参与任何判断。
  const sampleIdentityConfirmed = isSample && (
    sampleHistory.data?.object.id === symbol || sampleHistory.data?.rows[0]?.symbol === symbol
  )
  const identityConfirmed = Boolean(entity) || sampleIdentityConfirmed
  const isIndexDetailRoute = focus === 'index' || tab === 'index'
  // 指数详情必须先由后端目录确认同码对象；加载、失败、空目录和非同码响应都 fail closed。
  const identityBlocked = isIndexDetailRoute && !identityConfirmed
  const [confirmedSymbols, setConfirmedSymbols] = useState<ReadonlySet<string>>(new Set())
  useEffect(() => {
    if (identityConfirmed && symbol) setConfirmedSymbols(prev => new Set(prev).add(symbol))
  }, [identityConfirmed, symbol])
  const quote = (isSample ? sampleHistory.data?.rows.at(-1) : latestQuote.data?.rows.at(-1))
  const directoryLatestDate = typeof entity?.latest_date === 'string' && entity.latest_date
    ? entity.latest_date
    : typeof directoryEntity?.latest_date === 'string' && directoryEntity.latest_date
      ? directoryEntity.latest_date
      : undefined
  const latestPublishedDate = typeof quote?.date === 'string' ? quote.date : directoryLatestDate
  const latestPublishedPending = !latestPublishedDate && (
    isSample
      ? sampleHistory.isLoading || sampleHistory.isFetching && !sampleHistory.data
      : selected.isLoading || selected.isFetching && !selected.data ||
        latestQuote.isLoading || latestQuote.isFetching && !latestQuote.data
  )
  const latestPublishedError = !latestPublishedDate
    ? isSample ? sampleHistory.error : latestQuote.error ?? selected.error
    : undefined
  const [benchmark, setBenchmark] = useState('')
  const benchmarkSymbol = benchmark || (market === 'US' ? 'SPX.US' : '000300.SH')
  const [compareSymbols, setCompareSymbols] = useState<string[]>([])
  const isCnStockReference = tab === 'stock' && market === 'CN' && /\.(SH|SZ|BJ)$/.test(symbol)
  const dataMode = isSample ? 'sample' : 'published'
  const catalogUiState = directory.isLoading ? 'loading' : directory.error ? 'error' : (directory.data?.items.length ?? 0) > 0 ? 'ready' : 'empty'
  const pagePath = tab === 'stock' && market === 'CN'
    ? symbol
      ? `资产研究 / 股票 / ${entity?.name || symbol}`
      : '资产研究 / 股票 / 标的目录'
    : focus === 'index'
      ? '资产研究 / 指数研究'
      : '资产研究 / 股票 / ' + (VIEWS.find(([key]) => key === tab)?.[1] ?? '指数基差')
  const headerContext: AssistantContext = tab === 'stock' && market === 'CN'
    ? symbol
      ? {
          page_id: 'asset.stock.detail', page: pagePath, domain: '资产研究', asset_type: 'stock', market: 'CN',
          symbol: identityConfirmed ? symbol : undefined,
          symbols: [benchmarkSymbol], start_date: start, end_date: end, currency: String(quote?.currency || entity?.currency || 'CNY'),
          dataset: 'daily', generation: isSample ? undefined : latestQuote.data?.generation, action_ids: [],
          filters: {
            tab: 'stock', view: params.get('view') || 'price', price_basis: String(quote?.price_basis || ''),
            source: String(quote?.source || entity?.source || ''), benchmark_symbol: benchmarkSymbol,
            data_mode: dataMode, bundle_id: bundleId, provider_id: isSample ? sampleHistory.data?.provider_id || '' : '',
            data_origin: isSample ? sampleHistory.data?.data_origin || '' : '', network_required: false, credential_required: false,
            ui_state: isSample ? (sampleHistory.isLoading ? 'loading' : quote ? 'ready' : 'empty') : (latestQuote.isLoading ? 'loading' : quote ? 'ready' : 'empty'),
          },
        }
      : {
          page_id: 'asset.stock.catalog', page: pagePath, domain: '资产研究', asset_type: 'stock', market: 'CN',
          generation: catalogCoverage.data?.generation,
          action_ids: [],
          filters: { tab: 'stock', ui_state: catalogUiState, data_mode: 'published' },
        }
    : {
        page_id: focus === 'index' || tab === 'index' ? 'asset.index.detail' : 'asset.stock.general',
        action_ids: [],
        domain: '资产研究', asset_type: tab === 'index' || tab === 'sector' ? 'index' : 'stock',
        market: tab === 'overview' ? 'CN' : market,
        symbol: identityConfirmed ? symbol : undefined,
        symbols: compareSymbols,
        start_date: start, end_date: end,
        dataset: params.get('view') === 'members' ? 'index_constituents' : params.get('view') === 'financial' ? 'financials' : 'daily',
        report_period: params.get('period') || '',
        filters: {
          tab, category, exchange, security_type: securityType, common_only: !!catalogParams.common_only,
          statement: params.get('statement') || '', source: String(quote?.source || ''),
          ...(isSample ? {
            data_mode: 'sample', bundle_id: bundleId, provider_id: sampleHistory.data?.provider_id || '',
            data_origin: sampleHistory.data?.data_origin || '', network_required: false, credential_required: false,
          } : {}),
        },
      }
  // 指数根页的宽基环境面板会发布高优先级子上下文；用同一 header context
  // 覆盖它，确保页面级 page_id/action_ids 不被子面板丢失。
  usePageContext(headerContext, focus === 'index', 3)
  const stockComparison = useMutation({ mutationFn: () => api.pbcioCompare([symbol, benchmarkSymbol], start, end), onError: actionError })
  const memberQuery = { symbol, end_date: end, limit: 10000 }
  const members = useQuery({ queryKey: QK.pbcioObservations('index_constituents', memberQuery), queryFn: () => api.pbcioObservations('index_constituents', memberQuery), enabled: !isSample && !!symbol && params.get('view') === 'members' })
  const favorites = useMutation({ mutationFn: () => api.pbcioFavorite(symbol, true), onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioFavorites }), onError: actionError })
  // 比较请求原样发出，由后端做身份归一与去重；成功后用返回的官方 symbol
  // 回写比较集与页面 AI 上下文，前端不维护任何别名映射。
  const comparison = useMutation({
    mutationFn: () => api.pbcioCompare(compareSymbols, start, end),
    onSuccess: (data) => {
      // 以后端返回为准：空结果也清空比较集，不留下未归一/未确认对象。
      const official = [...new Set((data.series ?? []).map(row => String(row.symbol || '')).filter(Boolean))]
      setConfirmedSymbols(prev => {
        const next = new Set(prev)
        official.forEach(item => next.add(item))
        return next
      })
      setCompareSymbols(official)
    },
    onError: (error) => {
      // fail closed：失败时只保留后端已确认过的对象，任何未归一条目直接移除。
      setCompareSymbols(prev => prev.filter(item => confirmedSymbols.has(item)))
      actionError(error)
    },
  })
  const select = (row: ResearchRow) => update({ symbol: String(row.symbol), view: 'price', period: '', period_start: '', currency: '', accession: '' })
  return <>
    <ResearchHeader title={focus === 'index' ? '指数研究' : tab === 'stock' ? '股票研究' : '股票'} path={pagePath} context={headerContext} />
    <div className="pbcio-body space-y-5">
      {focus !== 'index' && <Tabs value={tab === 'basis' ? 'index' : tab} choices={VIEWS} onChange={value => update({ tab: value, symbol: '', q: '', offset: '', view: '', category: '', exchange: '', security_type: '' })} />}
      {tab === 'overview' ? <div className="[&>header]:hidden"><Dashboard /></div> : tab === 'basis' ? <FuturesBasis /> : <>
        {focus === 'index' && <Tabs value={market} choices={[['CN', 'A股'], ['HK', '港股'], ['US', '美股']]} onChange={value => update({ market: value, symbol: '', offset: '', category: '', exchange: '', security_type: '' })} />}
        {tab === 'index' && <Tabs value={scope} choices={[['common', '常看指数'], ['all', '全部指数目录']]} onChange={value => update({ scope: value, offset: '', category: '' })} />}
        {focus === 'index' && !symbol && <MarketEnvironmentPanel asOf={end} />}
        {focus === 'index' && !symbol && <IndexMarketOverview />}
        {focus === 'index' && !symbol && <IndexDiscovery />}
        <div className="flex flex-wrap items-center gap-3">
          {focus !== 'index' && <label className="text-sm">市场 <select aria-label="研究市场" value={market} className={inputClass} onChange={event => update({ market: event.target.value, symbol: '', offset: '', exchange: '', security_type: '' })}>
            <option value="CN">A 股</option>{(tab === 'index' || tab === 'sector') && <option value="HK">港股</option>}<option value="US">美股</option>
          </select></label>}
          <input aria-label="搜索股票或指数" className={inputClass} placeholder="名称或代码" value={search} onChange={event => update({ q: event.target.value, offset: '' })} />
          {market === 'US' && tab === 'stock' && <>
            <label className="text-sm">交易所 <select className={inputClass} value={exchange} onChange={event => update({ exchange: event.target.value, offset: '' })}><option value="">全部</option>{directory.data?.exchanges?.map(value => <option key={value}>{value}</option>)}</select></label>
            <label className="text-sm">证券类型 <select className={inputClass} value={securityType} onChange={event => update({ security_type: event.target.value, offset: '' })}><option value="">全部</option><option value="common">普通股</option><option value="adr">ADR</option><option value="reit">REIT</option><option value="unclassified">来源类型待核</option></select></label>
          </>}
          {(tab === 'index' || tab === 'sector') && <label className="text-sm">分类 <select value={category} className={inputClass} onChange={event => update({ category: event.target.value, offset: '', symbol: '' })}>
            <option value="">全部</option><option>宽基</option><option>行业</option><option>主题</option>
          </select></label>}
          {tab === 'index' && <Button onClick={() => update({ tab: 'basis', symbol: '' })}>股指期货基差</Button>}
          {tab === 'stock' && market === 'CN' && <a className="text-sm text-accent underline" href="/financials">在用财报列表与批量同步 ↗</a>}
        </div>
        {market === 'US' && tab === 'stock' && issuerCoverage && <p className="text-xs text-secondary">SEC行业属性已取得 {issuerCoverage.classification_available} / {issuerCoverage.total}；REIT筛选结合明确证券名称与SEC行业属性，普通股形式与REIT属性可重叠。</p>}
        <CatalogLayout selected={symbol} focusDetail={params.get('view') === 'financial'} onClear={() => update({ symbol: '', view: '', period: '', period_start: '', currency: '', accession: '' })} catalog={<section className="min-w-0 space-y-3">
            {isSample ? <>
              <div className="text-sm text-secondary">样本模式 · 内置演示标的不进目录</div>
              <Notice empty="样本数据不进入标的目录，右侧为所选样本详情。" />
            </> : <>
              <div className="text-sm text-secondary">目录 {directory.data?.total ?? 0} 项 · 第 {offset / 40 + 1} 页</div>
              <Notice error={directory.error} loading={directory.isLoading} empty={!directory.isLoading && !directory.data?.items.length ? '当前筛选没有匹配标的，可调整市场、分类或关键词。' : undefined} />
              {symbol ? <CatalogEntries rows={directory.data?.items ?? []} symbol={symbol} onSelect={select} /> : <div className="pbcio-directory-full"><Records rows={directory.data?.items ?? []} renderers={{ type: securityTypeLabel }} columns={tab === 'index' || tab === 'sector' ? [['name', '名称'], ['symbol', '原代码'], ['compiler', '编制方'], ['category', '分类'], ['day_change_pct', '较上次值（%）'], ['latest_date', '有效日期']] : [['name', '名称'], ['symbol', '代码'], ['type', '类型']]} onSelect={select} /></div>}
              <div className="flex gap-2"><Button disabled={!offset} onClick={() => update({ offset: String(Math.max(0, offset - 40)) })}>上一页</Button><Button disabled={offset + 40 >= (directory.data?.total ?? 0)} onClick={() => update({ offset: String(offset + 40) })}>下一页</Button></div>
            </>}
          </section>}>
          <section className="min-w-0 space-y-4">
            {!symbol ? <Notice empty="从目录选择标的查看历史、财务与来源。" />
              : identityBlocked ? (
                <div className="rounded-md border border-border bg-elevated/40 p-4 text-sm text-secondary" role="status">
                  <p>{selected.isLoading
                    ? '正在确认研究对象…'
                    : selected.isError
                      ? '暂时无法确认研究对象，请重试或返回目录。'
                      : (selected.data?.items.length ?? 0) === 0
                        ? '目录没有返回可确认的研究对象，详情已暂停展示。'
                        : '当前地址对应的研究对象尚未确认，详情已暂停展示。'}</p>
                  {selected.isError && <div className="mt-3"><Button onClick={() => void selected.refetch()}>重试确认</Button></div>}
                </div>
              ) : isSample && tab === 'stock' && market === 'CN' ? <SampleStockResearch
                symbol={symbol}
                start={start}
                end={end}
                bundleId={bundleId}
              /> : isSample && (tab === 'index' || tab === 'sector') ? <SampleIndexDiagnostic
                symbol={symbol}
                start={start}
                end={end}
                bundleId={bundleId}
              /> : isCnStockReference ? <CnStockResearch
              symbol={symbol}
              name={entity?.name || symbol}
              entity={entity}
              quote={quote}
              start={start}
              end={end}
              benchmarkSymbol={benchmarkSymbol}
              onBenchmarkChange={setBenchmark}
              latestPublishedDate={latestPublishedDate}
              latestPublishedLoading={latestPublishedPending}
              latestPublishedError={latestPublishedError}
            /> : <>
              <div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="text-lg font-semibold">{entity?.name || symbol}</h2><div className="text-xs text-secondary">{symbol} · {entity?.currency || ''} · {entity?.source || ''}</div>
                {quote && <div className="mt-1 text-sm">{quote.quote_state === 'provisional' ? '当日未定日线价格' : '最近有效收盘'} {formatNumber(quote.close, typeof quote.close === 'number' && quote.close < 1 ? 4 : 2)} {tab === 'index' || tab === 'sector' ? '点' : String(quote.currency || entity?.currency || '')} · {String(quote.date)}</div>}
              </div>
                <Button onClick={() => favorites.mutate()}>加入关注</Button>
              </div>
              {params.get('view') !== 'financial' && <DateRange start={start} end={end} onChange={update} />}
              {tab === 'stock' && params.get('view') !== 'financial' && <AskAI label="AI 个股分析" prompt="请研究当前个股，调用同一研究数据和技术计算，结合可取得的发行人财务与原披露，给出走势、价位、基本面和风险的客观分析，引用日期及来源。" />}
              {tab === 'stock' && <Tabs value={params.get('view') || 'price'} choices={[['price', '行情与技术'], ['financial', '财务报表']]} onChange={view => update({ view })} />}
              {(tab === 'index' || tab === 'sector') && <Tabs value={params.get('view') || 'price'} choices={[['price', '行情与技术'], ['members', '成分与权重']]} onChange={view => update({ view })} />}
              {params.get('view') === 'members' ? <><Notice error={members.error} loading={members.isLoading} empty={!members.isLoading && !members.data?.rows.length ? '该观察日以前暂无已发布的成分快照。可在数据源同步官方当前成分。' : undefined} /><IndexConstituentOverview rows={members.data?.rows ?? []} /><Records rows={members.data?.rows ?? []} columns={[['snapshot_date', '真实快照日'], ['constituent_name', '成分'], ['constituent_symbol', '代码'], ['weight', '原披露权重'], ['effective_date', '已核生效日']]} /><p className="text-xs text-secondary">未披露权重及单只证券加入日时保留空值；当前快照不会反推为历史成分。</p></> : params.get('view') === 'financial' ? <FinancialStatements key={'financial:' + symbol} symbol={symbol} name={entity?.name || symbol} market={market} /> :
                <InstrumentChart symbol={symbol} start={start} end={end}
                  isIndex={tab === 'index' || tab === 'sector' || entity?.asset_type === 'index'}
                  latestAvailableDate={latestPublishedDate}
                  latestAvailableLoading={latestPublishedPending}
                  latestAvailableError={latestPublishedError} />}
              {focus === 'index' && !isSample && <IndexAnalysisPanel symbol={symbol} name={entity?.name} start={start} end={end} />}
              {tab === 'stock' && params.get('view') !== 'financial' && <PriceReminderForm key={'reminder:' + symbol} symbol={symbol} />}
              {tab === 'stock' && params.get('view') !== 'financial' && <details className="space-y-3 rounded-lg border border-border p-3"><summary className="cursor-pointer text-sm font-medium">同区间参考指数比较</summary><div className="mt-3 flex flex-wrap gap-3"><input aria-label="个股比较基准" className={inputClass} value={benchmarkSymbol} onChange={event => setBenchmark(event.target.value)} /><Button disabled={stockComparison.isPending} onClick={() => stockComparison.mutate()}>比较原币价格变化</Button></div><Notice empty={stockComparison.data?.reason} /><ComparisonChart series={stockComparison.data?.series ?? []} scope={symbol + '-benchmark'} /><p className="text-xs text-secondary">按共同有效日归一为100，保留各自原币和披露价基；不同收益版本不直接解释为超额收益，未做汇率转换。</p></details>}
              {(tab === 'index' || tab === 'sector') && <>
                <Button
                  disabled={!identityConfirmed}
                  title={identityConfirmed ? undefined : '等待后端确认研究对象后再加入比较'}
                  onClick={() => setCompareSymbols(old => old.includes(symbol) ? old.filter(id => id !== symbol) : [...old.slice(-6), symbol])}
                >
                  {compareSymbols.includes(symbol) ? '移出比较' : '加入比较'}
                </Button>
                <div className="text-sm text-secondary">{compareSymbols.join(' · ')}</div>
                <Button disabled={compareSymbols.length < 2} onClick={() => comparison.mutate()}>比较共同区间</Button>
                {comparison.data?.reason && <Notice empty={comparison.data.reason} />}
                {comparison.data?.warnings?.map(warning => <p key={warning} className="text-xs text-secondary">{warning}</p>)}
                {comparison.data && <ComparisonChart series={comparison.data.series} scope="index-comparison" />}
              </>}
            </>}
          </section>
        </CatalogLayout>
      </>}
    </div>
  </>
}

function FuturesBasis() {
  const { params, update } = useSelection()
  const product = params.get('product') || 'IM'
  const contract = params.get('contract') || ''
  const expiry = params.get('expiry') || ''
  const dates = initialDates()
  const asOf = params.get('date') || dates.end
  const start = params.get('start') || dates.start
  const end = params.get('end') || dates.end
  const spot: Record<string, string> = { IF: '000300.SH', IH: '000016.SH', IC: '000905.SH', IM: '000852.SH' }
  const request = { contract, expiry_date: expiry, spot: spot[product], start_date: start, end_date: end }
  const matrix = useQuery({ queryKey: ['pbcio', 'futuresMatrix', product, asOf], queryFn: () => api.pbcioFuturesMatrix(product, asOf) })
  const basis = useQuery({ queryKey: QK.pbcioBasis(request), queryFn: () => api.pbcioBasis(request), enabled: !!contract && !!expiry })
  const lastBasis = basis.data?.rows.at(-1)
  const currentQuote = contract ? lastBasis || matrix.data?.rows.find(row => row.symbol === contract) : matrix.data?.rows[0]
  usePageContext({
    page: '资产研究 / 股票 / 指数 / 股指期货基差', page_id: 'asset.stock.general', action_ids: [],
    domain: '资产研究', asset_type: 'future',
    market: 'CN', symbol: contract, symbols: contract ? [contract, spot[product]] : [], start_date: start, end_date: end,
    dataset: 'futures_daily', generation: basis.data?.generation ?? matrix.data?.generation,
    filters: { product, contract, spot: spot[product], expiry_date: expiry, as_of: asOf,
      future_source: contract ? String(currentQuote?.future_source || '') : '', spot_source: String(currentQuote?.spot_source || '') },
  })
  return <section className="space-y-4">
    <Tabs value={product} choices={['IF', 'IH', 'IC', 'IM'].map(id => [id, id])} onChange={value => update({ product: value, contract: '', expiry: '' })} />
    <label className="text-sm">查看当日挂牌合约 <input type="date" className={inputClass} value={asOf} onChange={event => update({ date: event.target.value, end: event.target.value, contract: '', expiry: '' })} /></label>
    <Notice error={matrix.error} loading={matrix.isLoading}
      empty={matrix.data?.rows.length === 0 ? '所选日期暂无可核对的挂牌合约，可从数据源同步合约档案。' : undefined} />
    <p className="text-xs text-secondary">非交易日显示当时最近的有效收盘日，按该行情日计算剩余天数。期现日期不一致时暂停计算。</p>
    <p className="text-xs text-secondary">简单年化按基差率×365÷剩余自然日折算；不足5天不显示。该指标未纳入预期分红、资金成本和交易费用。</p>
    <Records rows={(matrix.data?.rows ?? []).map(row => ({
      ...row,
      basis_pct: typeof row.basis_ratio === 'number' ? (row.basis_ratio * 100).toFixed(3) + '%' : '—',
      annual_pct: typeof row.annualized_ratio === 'number' ? (row.annualized_ratio * 100).toFixed(3) + '%' : '—',
    }))} columns={[
      ['symbol', '实际合约'], ['date', '行情日'], ['basis', '基差点'], ['basis_pct', '基差率'],
      ['annual_pct', '简单年化'], ['expiry_date', '最后交易日'], ['status', '校验'],
    ]} onSelect={row => update({ contract: String(row.symbol), expiry: String(row.expiry_date) })} />
    <details className="rounded-lg border border-border p-4">
      <summary className="cursor-pointer text-sm font-medium">期现价格、结算与流动性明细</summary>
      <div className="mt-3"><Records rows={matrix.data?.rows ?? []} columns={[
        ['symbol', '实际合约'], ['date', '期货日期'], ['future_close', '期货收盘'], ['settlement', '日结算'],
        ['spot_date', '现货日期'], ['spot_close', '现货收盘'], ['future_source', '期货来源'], ['spot_source', '现货来源'],
        ['volume', '成交量（张）'], ['open_interest', '持仓量（张）'],
      ]} /></div>
    </details>
    <div className="flex flex-wrap gap-2"><input aria-label="期指合约" className={inputClass} placeholder="合约代码" value={contract} onChange={event => update({ contract: event.target.value })} /><input type="date" aria-label="最后交易日" className={inputClass} value={expiry} onChange={event => update({ expiry: event.target.value })} /></div>
    <Notice error={basis.error} loading={basis.isLoading} empty={basis.data?.reason} />
    <DateRange start={start} end={end} onChange={update} />
    <LineChart rows={basis.data?.rows ?? []} field="basis" scope={contract + '-basis'} unit="指数点" />
    <details className="rounded-lg border border-border p-4">
      <summary className="cursor-pointer text-sm font-medium">最近基差观测与复算输入</summary>
      <div className="mt-3"><Records rows={(basis.data?.rows ?? []).slice(-12).reverse().map(row => ({
        ...row,
        basis_pct: typeof row.basis_ratio === 'number' ? (row.basis_ratio * 100).toFixed(3) + '%' : '—',
        annual_pct: typeof row.annualized_ratio === 'number' ? (row.annualized_ratio * 100).toFixed(3) + '%' : '—',
      }))} columns={[
        ['date', '交易日'], ['future_close', '期货收盘'], ['settlement', '日结算'], ['spot_close', '现货收盘'],
        ['basis', '基差点'], ['basis_pct', '基差率'], ['annual_pct', '简单年化'],
        ['future_source', '期货来源'], ['spot_source', '现货来源'],
      ]} /></div>
    </details>
  </section>
}

export function IndexResearch() {
  return <Stocks focus="index" />
}
