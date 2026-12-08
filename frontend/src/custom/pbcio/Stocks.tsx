import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnalysisKChart } from '@/components/stock-analysis/AnalysisKChart'
import { StockFinancialDetail } from '@/components/financials/StockFinancialDetail'
import { FinancialSyncPanel } from '@/components/data/FinancialSyncPanel'
import { StockPanel } from '@/components/StockPanel'
import { Dashboard } from '@/pages/Dashboard'
import { api, type KlineRow } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { ResearchRow } from '@/lib/pbcioTypes'
import { PriceReminderForm } from './Reminders'
import { IndexAnalysisPanel } from './IndexAnalysisPanel'
import { IndexConstituentOverview } from './index-analysis/IndexConstituentOverview'
import { InstrumentCoverageTimeline } from './index-analysis/InstrumentCoverageTimeline'
import { IndexMarketOverview } from './index-analysis/MarketOverview'
import {
  AskAI, Button, CatalogEntries, CatalogLayout, ComparisonChart, DateRange, inputClass, initialDates, LineChart, Notice, Records, ResearchHeader, securityTypeLabel,
  Tabs, Metrics, actionError, basisLabel, displayValue, formatNumber, signedNumber, usePageContext, useSelection,
} from './ui'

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
    page: '资产研究 / 股票 / 个股研究 / 财务报表', domain: '资产研究', asset_type: 'stock', market, symbol,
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
    <Notice error={financials.error ?? filings.error} loading={financials.isLoading} />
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

function InstrumentChart({ symbol, start, end, isIndex = false, latestAvailableDate, latestAvailableLoading = false, latestAvailableError }: {
  symbol: string
  start: string
  end: string
  isIndex?: boolean
  latestAvailableDate?: string
  latestAvailableLoading?: boolean
  latestAvailableError?: unknown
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
    {!!history.data?.rows.length && <Metrics items={[
      { label: '区间价格变化', value: signedNumber(typeof history.data.summary.change_ratio === 'number' ? history.data.summary.change_ratio * 100 : null) + '%', note: '所选来源的价格变化' },
      { label: '价格最大回撤', value: formatNumber(typeof history.data.summary.max_drawdown_ratio === 'number' ? history.data.summary.max_drawdown_ratio * 100 : null) + '%', note: '按有效价格观测计算' },
      { label: '实际观察区间', value: displayValue(history.data.summary.count) + ' 日', note: String(history.data.summary.start_date || '') + ' 至 ' + String(history.data.summary.end_date || '') },
    ]} />}
    <Tabs value={frequency} choices={[
      ['daily', '日线技术'], ['week', '周线'], ['month', '月线'],
      ...(/\.(SH|SZ|BJ)$/.test(symbol) ? [['native', '日线与分时'] as const] : []),
    ]} onChange={setFrequency} />
    <Notice error={history.error ?? (!latestAvailableDate ? latestAvailableError : undefined)}
      loading={history.isLoading || history.isFetching && !history.data?.rows.length}
      empty={gapSettled && !history.data?.rows.length ? emptyReason : undefined} />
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
      <Notice error={technical.error} loading={technical.isLoading}
        empty={technical.isSuccess && !levels ? '当前区间暂无日线关键价位。' : undefined} />
    </>}
    {frequency !== 'native' && !!(rows.length || closeOnlyRows.length) && <div className="text-sm text-secondary">
      {rows.length || closeOnlyRows.length} 个有效周期 · 实际观察 {String(history.data?.summary.start_date || history.data?.rows[0]?.date || '—')} 至 {String(history.data?.summary.end_date || lastObservation?.date || '—')} · 来源 {String(lastObservation?.source ?? '—')}
      {' · 价格口径 ' + (isIndex && lastObservation?.price_basis === 'raw' ? '原指数点位（收益版本按源披露）' : basisLabel(lastObservation?.price_basis))}
      {history.data?.rows.every(row => row.volume == null) && ' · 来源未提供标准化成交量'}
    </div>}
  </section>
}

export function Stocks({ focus }: { focus?: 'index' } = {}) {
  const { params, update } = useSelection()
  const qc = useQueryClient()
  const defaults = initialDates()
  const tab = focus === 'index' ? 'index' : (params.get('tab') || 'overview')
  const market = params.get('market') || 'CN'
  const symbol = params.get('symbol') || ''
  const start = params.get('start') || defaults.start
  const end = params.get('end') || defaults.end
  const search = params.get('q') || ''
  const category = params.get('category') || ''
  const exchange = params.get('exchange') || ''
  const securityType = params.get('security_type') || ''
  const offset = Number(params.get('offset') || 0)
  const scope = params.get('scope') || 'common'
  const catalogParams = { asset_type: tab === 'index' || tab === 'sector' ? 'index' : 'stock', market, q: search, category, exchange, security_type: securityType, common_only: tab === 'index' && scope === 'common' && !search && !category ? 1 : 0, offset, limit: 40 }
  const directory = useQuery({ queryKey: QK.pbcioCatalog(catalogParams), queryFn: () => api.pbcioCatalog(catalogParams), enabled: tab !== 'overview' && tab !== 'basis' })
  const selectedQuery = { q: symbol, limit: 20 }
  const selected = useQuery({ queryKey: QK.pbcioCatalog(selectedQuery), queryFn: () => api.pbcioCatalog(selectedQuery), enabled: !!symbol })
  const entity = selected.data?.items.find(row => row.symbol === symbol)
  const directoryEntity = (directory.data?.items ?? []).find(row => row.symbol === symbol)
  const issuerCoverage = directory.data?.issuer_classification
  const quoteParams = { symbol, limit: 2 }
  const latestQuote = useQuery({ queryKey: QK.pbcioObservations('daily', quoteParams), queryFn: () => api.pbcioObservations('daily', quoteParams), enabled: !!symbol, refetchInterval: 60000 })
  const quote = latestQuote.data?.rows.at(-1)
  const directoryLatestDate = typeof entity?.latest_date === 'string' && entity.latest_date
    ? entity.latest_date
    : typeof directoryEntity?.latest_date === 'string' && directoryEntity.latest_date
      ? directoryEntity.latest_date
      : undefined
  const latestPublishedDate = typeof quote?.date === 'string' ? quote.date : directoryLatestDate
  const latestPublishedPending = !latestPublishedDate && (
    selected.isLoading || selected.isFetching && !selected.data ||
    latestQuote.isLoading || latestQuote.isFetching && !latestQuote.data
  )
  const latestPublishedError = !latestPublishedDate ? latestQuote.error ?? selected.error : undefined
  const [benchmark, setBenchmark] = useState('')
  const benchmarkSymbol = benchmark || (market === 'US' ? 'SPX.US' : '000300.SH')
  const stockComparison = useMutation({ mutationFn: () => api.pbcioCompare([symbol, benchmarkSymbol], start, end), onError: actionError })
  const memberQuery = { symbol, end_date: end, limit: 10000 }
  const members = useQuery({ queryKey: QK.pbcioObservations('index_constituents', memberQuery), queryFn: () => api.pbcioObservations('index_constituents', memberQuery), enabled: !!symbol && params.get('view') === 'members' })
  const favorites = useMutation({ mutationFn: () => api.pbcioFavorite(symbol, true), onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioFavorites }), onError: actionError })
  const [compareSymbols, setCompareSymbols] = useState<string[]>([])
  const comparison = useMutation({ mutationFn: () => api.pbcioCompare(compareSymbols, start, end), onError: actionError })
  const select = (row: ResearchRow) => update({ symbol: String(row.symbol), view: 'price', period: '', period_start: '', currency: '', accession: '' })
  return <>
    <ResearchHeader title={focus === 'index' ? '指数研究' : '股票'} path={focus === 'index' ? '资产研究 / 指数研究' : '资产研究 / 股票 / ' + (VIEWS.find(([key]) => key === tab)?.[1] ?? '指数基差')} context={{
      domain: '资产研究', asset_type: tab === 'index' || tab === 'sector' ? 'index' : 'stock', market: tab === 'overview' ? 'CN' : market, symbol, symbols: compareSymbols,
      start_date: start, end_date: end, dataset: params.get('view') === 'members' ? 'index_constituents' : params.get('view') === 'financial' ? 'financials' : 'daily',
      report_period: params.get('period') || '', filters: { tab, category, exchange, security_type: securityType, common_only: !!catalogParams.common_only, statement: params.get('statement') || '', source: String(quote?.source || '') },
    }} />
    <div className="pbcio-body space-y-5">
      {focus !== 'index' && <Tabs value={tab === 'basis' ? 'index' : tab} choices={VIEWS} onChange={value => update({ tab: value, symbol: '', q: '', offset: '', view: '', category: '', exchange: '', security_type: '' })} />}
      {tab === 'overview' ? <div className="[&>header]:hidden"><Dashboard /></div> : tab === 'basis' ? <FuturesBasis /> : <>
        {focus === 'index' && <Tabs value={market} choices={[['CN', 'A股'], ['HK', '港股'], ['US', '美股']]} onChange={value => update({ market: value, symbol: '', offset: '', category: '', exchange: '', security_type: '' })} />}
        {tab === 'index' && <Tabs value={scope} choices={[['common', '常看指数'], ['all', '全部指数目录']]} onChange={value => update({ scope: value, offset: '', category: '' })} />}
        {focus === 'index' && !symbol && <IndexMarketOverview />}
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
            <div className="text-sm text-secondary">目录 {directory.data?.total ?? 0} 项 · 第 {offset / 40 + 1} 页</div>
            <Notice error={directory.error} loading={directory.isLoading} empty={!directory.isLoading && !directory.data?.items.length ? '当前筛选没有匹配标的，可调整市场、分类或关键词。' : undefined} />
            {symbol ? <CatalogEntries rows={directory.data?.items ?? []} symbol={symbol} onSelect={select} /> : <div className="pbcio-directory-full"><Records rows={directory.data?.items ?? []} renderers={{ type: securityTypeLabel }} columns={tab === 'index' || tab === 'sector' ? [['name', '名称'], ['symbol', '原代码'], ['compiler', '编制方'], ['category', '分类'], ['day_change_pct', '较上次值（%）'], ['latest_date', '有效日期']] : [['name', '名称'], ['symbol', '代码'], ['type', '类型']]} onSelect={select} /></div>}
            <div className="flex gap-2"><Button disabled={!offset} onClick={() => update({ offset: String(Math.max(0, offset - 40)) })}>上一页</Button><Button disabled={offset + 40 >= (directory.data?.total ?? 0)} onClick={() => update({ offset: String(offset + 40) })}>下一页</Button></div>
          </section>}>
          <section className="min-w-0 space-y-4">
            {!symbol ? <Notice empty="从目录选择标的查看历史、财务与来源。" /> : <>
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
              {focus === 'index' && <IndexAnalysisPanel symbol={symbol} name={entity?.name} start={start} end={end} />}
              {tab === 'stock' && params.get('view') !== 'financial' && <PriceReminderForm key={'reminder:' + symbol} symbol={symbol} />}
              {tab === 'stock' && params.get('view') !== 'financial' && <details className="space-y-3 rounded-lg border border-border p-3"><summary className="cursor-pointer text-sm font-medium">同区间参考指数比较</summary><div className="mt-3 flex flex-wrap gap-3"><input aria-label="个股比较基准" className={inputClass} value={benchmarkSymbol} onChange={event => setBenchmark(event.target.value)} /><Button disabled={stockComparison.isPending} onClick={() => stockComparison.mutate()}>比较原币价格变化</Button></div><Notice empty={stockComparison.data?.reason} /><ComparisonChart series={stockComparison.data?.series ?? []} scope={symbol + '-benchmark'} /><p className="text-xs text-secondary">按共同有效日归一为100，保留各自原币和披露价基；不同收益版本不直接解释为超额收益，未做汇率转换。</p></details>}
              {(tab === 'index' || tab === 'sector') && <>
                <Button onClick={() => setCompareSymbols(old => old.includes(symbol) ? old.filter(id => id !== symbol) : [...old.slice(-6), symbol])}>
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
    page: '资产研究 / 股票 / 指数 / 股指期货基差', domain: '资产研究', asset_type: 'future',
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
