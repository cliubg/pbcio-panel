// @vitest-environment jsdom
import { act, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { getResearchContext, setResearchContext } from '@/lib/researchContext'
import * as aiReportStore from '@/lib/aiReportStore'
import { toast } from '@/components/Toast'
import { Funds } from './Funds'
import { IndexResearch, Stocks } from './Stocks'
import { IndexAnalysisPanel } from './IndexAnalysisPanel'
import { Assets } from './Assets'
import { Overview, Strategies, Tracking } from './Strategies'
import { StrategyDashboard } from './StrategyDashboard'
import { CatalogLayout, Records, ResearchHeader, usePageContext } from './ui'
import { SourceManager, SourceRouting, SyncForm } from './SourceManagement'
import { Coverage, Sources, Tasks } from './Data'

const chartRows = vi.hoisted(() => vi.fn())
const assistantClient = vi.hoisted(() => ({
  status: { configured: true, provider: 'test', model: 'test', supports_tools: true },
}))
const assistantStore = vi.hoisted(() => ({
  setPageContext: vi.fn(),
  openAssistant: vi.fn(),
  sendMessage: vi.fn(),
}))
vi.mock('@/components/charts/FinancialPlot', () => ({ FinancialPlot: () => <div>真实图表组件占位</div> }))
vi.mock('@/components/stock-analysis/AnalysisKChart', async importOriginal => {
  const original = await importOriginal<typeof import('@/components/stock-analysis/AnalysisKChart')>()
  return { ...original, AnalysisKChart: (props: Parameters<typeof original.AnalysisKChart>[0]) => {
    chartRows(props.rows)
    return <original.AnalysisKChart {...props} />
  } }
})
vi.mock('@/components/data/FinancialSyncPanel', () => ({ FinancialSyncPanel: () => null }))
vi.mock('@/components/StockPanel', () => ({ StockPanel: () => null }))
vi.mock('@/pages/Dashboard', () => ({ Dashboard: () => null }))
vi.mock('@/pages/settings/DataSources', async importOriginal => ({
  ...await importOriginal<typeof import('@/pages/settings/DataSources')>(),
  SettingsDataSourcesPanel: () => <div>在用行情配置</div>,
}))
vi.mock('@/components/Toast', () => ({ toast: vi.fn() }))
vi.mock('@/custom/assistant/client', async importOriginal => ({
  ...await importOriginal<typeof import('@/custom/assistant/client')>(),
  fetchAssistantStatus: vi.fn(async () => assistantClient.status),
}))
vi.mock('@/custom/assistant/store', () => ({
  setPageContext: assistantStore.setPageContext,
  openAssistant: assistantStore.openAssistant,
  sendMessage: assistantStore.sendMessage,
  useAssistantStore: () => ({ sending: false }),
}))

let root: Root
let host: HTMLDivElement
let client: QueryClient

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div'); document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  chartRows.mockClear()
  assistantClient.status = { configured: true, provider: 'test', model: 'test', supports_tools: true }
  assistantStore.setPageContext.mockClear()
  assistantStore.openAssistant.mockClear()
  assistantStore.sendMessage.mockClear()
  vi.mocked(toast).mockClear()
  vi.spyOn(api, 'pbcioCatalog').mockResolvedValue({ items: [], total: 0, categories: ['债券型-中短债'] })
  vi.spyOn(api, 'pbcioObservations').mockResolvedValue({ symbol: '', dataset: '', rows: [], summary: {}, generation: 1 })
  vi.spyOn(api, 'pbcioSources').mockResolvedValue({ sources: [], routes: {}, schedules: [], generation: 1 })
  vi.spyOn(api, 'pbcioCoverage').mockResolvedValue({ datasets: [], generation: 1 })
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({ levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] }, summary: '', series: {}, dates: [] })
  vi.spyOn(api, 'pbcioCompare').mockResolvedValue({ series: [] })
  vi.spyOn(api, 'pbcioFavorites').mockResolvedValue({ symbols: [] })
  vi.spyOn(api, 'pbcioFavorite').mockResolvedValue({})
  vi.spyOn(api, 'financialMetrics').mockResolvedValue({ data: [] })
  vi.spyOn(api, 'financialStatus').mockResolvedValue({ available: true, tables: {}, last_sync: {} })
  vi.spyOn(api, 'financialIncome').mockResolvedValue({ data: [] })
  vi.spyOn(api, 'financialBalanceSheet').mockResolvedValue({ data: [] })
  vi.spyOn(api, 'financialCashFlow').mockResolvedValue({ data: [] })
  vi.spyOn(api, 'financialShares').mockResolvedValue({ data: [] })
  vi.spyOn(api, 'pbcioFinancialMetrics').mockResolvedValue({ rows: [{ label: '净利率', value: 25, unit: '%' }] })
  vi.spyOn(api, 'pbcioIndexAnalysis').mockResolvedValue({
    symbol: '', bond_market: 'CN',
    fear_greed: { available: false, reason: '样本不足' },
    erp: { available: false, reason: '样本不足' },
    metrics: { available: false, reason: '样本不足' },
    sources: { daily: [], valuation: [], bond: [] },
  })
  vi.spyOn(api, 'pbcioIndexRiskMatrix').mockResolvedValue({
    available: false, benchmarks: [], note: '', generation: 1,
  })
  vi.spyOn(api, 'pbcioIndexMarketOverview').mockResolvedValue({
    available: false, reason: '样本不足', markets: [], series: [], generation: 1,
  })
  vi.spyOn(api, 'pbcioIndexCoverage').mockResolvedValue({
    available: true,
    as_of: '2026-12-08',
    cells: [
      { market: 'CN', category: '宽基', total_count: 33, available_count: 33, missing_count: 0, coverage_pct: 100, latest_date: '2026-12-08', valuation_available_count: 6, valuation_missing_count: 27, valuation_coverage_pct: 18.2, valuation_latest_date: '2026-12-08', valuation_sources: [{ name: 'csi', display_name: '中证指数官方成分与估值', enabled: true, markets: ['CN'], categories: ['宽基', '行业', '主题'] }] },
      { market: 'CN', category: '行业', total_count: 172, available_count: 172, missing_count: 0, coverage_pct: 100, latest_date: '2026-12-08', valuation_available_count: 0, valuation_missing_count: 172, valuation_coverage_pct: 0, valuation_sources: [{ name: 'csi', display_name: '中证指数官方成分与估值', enabled: true, markets: ['CN'], categories: ['宽基', '行业', '主题'] }] },
      { market: 'CN', category: '主题', total_count: 92, available_count: 92, missing_count: 0, coverage_pct: 100, latest_date: '2026-12-08', valuation_available_count: 0, valuation_missing_count: 92, valuation_coverage_pct: 0, valuation_sources: [{ name: 'csi', display_name: '中证指数官方成分与估值', enabled: true, markets: ['CN'], categories: ['宽基', '行业', '主题'] }] },
      { market: 'HK', category: '宽基', total_count: 2, available_count: 2, missing_count: 0, coverage_pct: 100, latest_date: '2026-12-08' },
      { market: 'HK', category: '行业', total_count: 0, available_count: 0, missing_count: 0, coverage_pct: undefined, latest_date: undefined },
      { market: 'HK', category: '主题', total_count: 1, available_count: 1, missing_count: 0, coverage_pct: 100, latest_date: '2026-12-08', valuation_available_count: 0, valuation_missing_count: 1, valuation_coverage_pct: 0, valuation_sources: [] },
      { market: 'US', category: '宽基', total_count: 9, available_count: 9, missing_count: 0, coverage_pct: 100, latest_date: '2026-12-08', valuation_available_count: 1, valuation_missing_count: 8, valuation_coverage_pct: 11.1, valuation_latest_date: '2026-09-01', valuation_sources: [{ name: 'shiller', display_name: '标普 500 长期估值', enabled: true, markets: ['US'], categories: ['宽基'] }] },
      { market: 'US', category: '行业', total_count: 1, available_count: 1, missing_count: 0, coverage_pct: 100, latest_date: '2026-12-08', valuation_available_count: 0, valuation_missing_count: 1, valuation_coverage_pct: 0, valuation_sources: [] },
      { market: 'US', category: '主题', total_count: 1, available_count: 0, missing_count: 1, coverage_pct: 0, latest_date: undefined, valuation_available_count: 0, valuation_missing_count: 1, valuation_coverage_pct: 0, valuation_sources: [] },
    ],
    totals: {
      total_count: 311, available_count: 309, missing_count: 2, coverage_pct: 99.4,
      valuation_available_count: 7, valuation_missing_count: 304, valuation_coverage_pct: 2.3,
    },
    note: '覆盖同时区分行情和估值。',
    generation: 73,
  })
  vi.spyOn(api, 'pbcioIndexRelative').mockResolvedValue({
    available: false, reason: '共同交易日不足',
  })
  vi.spyOn(api, 'pbcioIndexMarketEnvironment').mockResolvedValue({
    schema_version: 1,
    scope_mode: 'standalone',
    environment_id: 'idxme-research-root',
    snapshot_id: null,
    research_set_revision: null,
    generation: 72,
    requested_as_of: '2026-12-08',
    status: 'ready',
    requested_combinations: [{ benchmark_symbol: '000300.SH', bond_market: 'CN' }],
    items: [{
      benchmark_symbol: '000300.SH',
      benchmark_name: '沪深300',
      benchmark_market: 'CN',
      role: 'research_object',
      bond_leg: { market: 'CN', label: 'CN10Y', symbol: 'CGB.CN' },
      status: 'ready',
      erp: {
        available: true, status: 'ready', current_spread_pct: 3.24, historical_percentile: 68.5,
        zscore: 0.72, pe_input: 13.8, earnings_yield_pct: 7.25, bond_yield_input: 2.01,
        valuation_date: '2026-11-30', bond_observation_date: '2026-12-08', sample_count: 180,
        history_start: '2025-01-02', history: [], sources: ['tsp', 'chinabond'],
      },
      fear_greed: {
        available: true, status: 'ready', score: 62.4, label: '贪婪',
        market_observation_date: '2026-12-08', bond_observation_date: '2026-12-08',
        observations: 420, history_start: '2025-01-02', history_change_20d: 4.2,
        components: [
          { key: 'momentum', label: '价格动量', available: true, value: 5.3, unit: '%', score: 71 },
          { key: 'volatility', label: '波动率', available: true, value: 16.2, unit: '%', score: 58 },
          { key: 'strength', label: '价格强度', available: true, value: -8.1, unit: '%', score: 64 },
          { key: 'rsi', label: 'RSI(14)', available: true, value: 61.2, unit: '', score: 61.2 },
          { key: 'safe_haven', label: '避险需求', available: true, value: 2.1, unit: '%', score: 58 },
        ],
        history: [], regime_distribution: [], omitted_inputs: [], sources: ['tsp', 'chinabond'],
      },
      inputs: {
        daily: { available: true, source: 'tsp', sources: ['tsp'], first_date: '2025-01-02', latest_date: '2026-12-08', row_count: 420 },
        valuation: { available: true, source: 'tsp', sources: ['tsp'], first_date: '2025-01-31', latest_date: '2026-11-30', row_count: 180 },
        bond: { available: true, source: 'chinabond', sources: ['chinabond'], first_date: '2025-01-02', latest_date: '2026-12-08', row_count: 420 },
      },
      evidence: [
        { evidence_id: 'ev-daily', generation: 72, dataset: 'daily', symbol: '000300.SH', source: 'tsp', as_of: '2026-12-08', fields: ['date', 'close'] },
        { evidence_id: 'ev-valuation', generation: 72, dataset: 'index_valuation', symbol: '000300.SH', source: 'tsp', as_of: '2026-11-30', fields: ['date', 'pe'] },
        { evidence_id: 'ev-bond', generation: 72, dataset: 'yield_curve', symbol: 'CGB.CN', source: 'chinabond', as_of: '2026-12-08', fields: ['date', 'yield'] },
      ],
      gaps: [],
    }],
    warnings: [],
  })
  vi.spyOn(api, 'pbcioIndexCrossSection').mockResolvedValue({
    available: false, market: 'CN', category: '宽基', available_count: 0, requested_count: 0, items: [], missing: [], generation: 1,
  })
  vi.spyOn(api, 'pbcioQuantDashboard').mockResolvedValue({
    schema_version: 1, generated_at: '', formal_enabled: false, strategies: [],
    summary: {}, comparison: { available: false, series: [] }, notes: [],
  })
  vi.spyOn(api, 'pbcioQuantStrategy').mockImplementation(async id => {
    const strategy = (await api.pbcioQuant()).strategies.find(item => item.id === id)
    if (!strategy) throw new Error('Strategy fixture missing')
    return strategy
  })
})
afterEach(async () => {
  await act(async () => root.unmount())
  client.clear(); host.remove(); setResearchContext(null); vi.restoreAllMocks(); vi.unstubAllGlobals()
})

async function mount(component: React.ReactNode, path: string) {
  await act(async () => root.render(<MemoryRouter initialEntries={[path]}><QueryClientProvider client={client}>{component}</QueryClientProvider></MemoryRouter>))
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
}

function visibleText(element: Element): string {
  const clone = element.cloneNode(true) as Element
  for (const details of clone.querySelectorAll('details:not([open])')) {
    const summary = details.querySelector(':scope > summary')
    details.replaceChildren(...(summary ? [summary.cloneNode(true)] : []))
  }
  return clone.textContent ?? ''
}

function installCnStockFixture({ configured = true }: { configured?: boolean } = {}) {
  const symbol = '600519.SH'
  const benchmark = '000300.SH'
  const entity = { symbol, name: '贵州茅台', market: 'CN', asset_type: 'stock', currency: 'CNY', source: 'tushare' }
  const rows = [
    { symbol, date: '2026-12-01', open: 102, high: 104, low: 101, close: 103, volume: 1200, source: 'tushare', price_basis: 'qfq', currency: 'CNY' },
    { symbol, date: '2026-12-02', open: 103, high: 112, low: 103, close: 111, volume: 1500, source: 'tushare', price_basis: 'qfq', currency: 'CNY' },
    { symbol, date: '2026-12-03', open: 111, high: 121, low: 110, close: 120, volume: 1800, source: 'tushare', price_basis: 'qfq', currency: 'CNY' },
    { symbol, date: '2026-12-04', open: 119, high: 120, low: 104, close: 105, volume: 1700, source: 'tushare', price_basis: 'qfq', currency: 'CNY' },
    { symbol, date: '2026-12-08', open: 106, high: 116, low: 105, close: 115, volume: 1600, source: 'tushare', price_basis: 'qfq', currency: 'CNY' },
  ]
  vi.mocked(api.pbcioCatalog).mockImplementation(async (params = {}) => {
    if (params.q === symbol || params.asset_type === 'stock') return { items: [entity], total: 1 }
    return { items: [], total: 0 }
  })
  vi.mocked(api.pbcioObservations).mockImplementation(async (dataset, params = {}) => {
    if (dataset !== 'daily') return { symbol, dataset, rows: [], summary: {}, generation: 87 }
    if (params.limit === 2) return { symbol, dataset, rows: rows.slice(-2), summary: {}, generation: 87, source: 'tushare' }
    return {
      symbol, dataset, rows, source: 'tushare', generation: 87,
      summary: {
        count: rows.length, start_date: rows[0].date, end_date: rows.at(-1)!.date,
        change_ratio: 15 / 100, max_drawdown_ratio: -12.5 / 100,
      },
    }
  })
  vi.mocked(api.pbcioTechnical).mockResolvedValue({
    levels: {
      sr: [{ type: 'sr', label: '成交密集区', value: 118.5, side: 'resistance' }],
      pivot: [{ type: 'pivot', label: '支撑位 S1', value: 101.5, side: 'support', rank: 1 }],
      extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [],
    },
    summary: '技术摘要', series: {}, dates: rows.map(row => row.date),
  })
  vi.mocked(api.pbcioCompare).mockResolvedValue({
    series: [
      { symbol, price_basis: 'qfq', currency: 'CNY', points: [
        { date: '2026-12-01', value: 100 }, { date: '2026-12-02', value: 107.77 },
        { date: '2026-12-03', value: 116.5 }, { date: '2026-12-04', value: 101.94 },
        { date: '2026-12-08', value: 115 },
      ] },
      { symbol: benchmark, price_basis: 'price_index', currency: 'CNY', points: [
        { date: '2026-12-01', value: 100 }, { date: '2026-12-02', value: 104 },
        { date: '2026-12-03', value: 110 }, { date: '2026-12-04', value: 108 },
        { date: '2026-12-08', value: 109 },
      ] },
    ],
    warnings: ['股票与基准价基分别按来源披露。'],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{
      name: 'tushare', display_name: 'Tushare', datasets: ['daily'], config_fields: [], config: {},
      enabled: true, configured: true,
      coverage: [{ dataset: 'daily', source: 'tushare', entities: 1, rows: rows.length, first_date: rows[0].date, last_date: rows.at(-1)!.date, oldest_entity_date: rows[0].date, updated_at: '2026-12-08T12:00:00Z' }],
    }],
    routes: { daily: 'tushare' }, schedules: [], generation: 87,
  })
  vi.mocked(api.pbcioCoverage).mockResolvedValue({
    datasets: [{ dataset: 'daily', source: 'tushare', entities: 1, rows: rows.length, first_date: rows[0].date, last_date: rows.at(-1)!.date, oldest_entity_date: rows[0].date, updated_at: '2026-12-08T12:00:00Z' }],
    generation: 87,
  })
  vi.mocked(api.financialMetrics).mockResolvedValue({ data: [{
    symbol, period_end: '2026-09-30', announce_date: '2026-10-25', currency: 'CNY', accounting_standard: 'CAS',
    revenue: 100_000_000, net_income_attributable: 25_000_000, roe: 12.3, gross_margin: 91.2,
    revenue_yoy: 8.5, net_income_yoy: 10.2,
  }] })
  assistantClient.status = { configured, provider: configured ? 'test' : '', model: configured ? 'test' : '', supports_tools: configured }
  return { symbol, benchmark }
}

it('publishes the complete A-share stock context and keeps the catalog on an explicit empty action allowlist', async () => {
  const { symbol, benchmark } = installCnStockFixture()
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)
  expect(getResearchContext()).toMatchObject({
    page_id: 'asset.stock.detail',
    page: '资产研究 / 股票 / 贵州茅台',
    domain: '资产研究',
    asset_type: 'stock',
    market: 'CN',
    symbol,
    symbols: [benchmark],
    start_date: '2026-12-01',
    end_date: '2026-12-08',
    currency: 'CNY',
    dataset: 'daily',
    generation: 87,
    filters: {
      tab: 'stock',
      view: 'price',
      price_basis: 'qfq',
      source: 'tushare',
      benchmark_symbol: benchmark,
      data_mode: 'published',
      ui_state: 'ready',
    },
    action_ids: ['research_favorite'],
  })

  await act(async () => root.unmount())
  root = createRoot(host)
  client.clear()
  await mount(<Stocks />, '/research/stocks?tab=stock&market=CN')
  expect(getResearchContext()).toMatchObject({
    page_id: 'asset.stock.catalog',
    page: '资产研究 / 股票 / 标的目录',
    generation: 87,
    action_ids: [],
  })
})

it('renders A-share L3 returns, drawdown and key levels from the same daily and compare queries', async () => {
  const { symbol, benchmark } = installCnStockFixture()
  const network = vi.fn()
  vi.stubGlobal('fetch', network)
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)

  expect(api.pbcioCompare).toHaveBeenCalledWith([symbol, benchmark], '2026-12-01', '2026-12-08', 'daily')
  const benchmarkEvidence = host.querySelector('[aria-label="股票与基准比较"]')
  expect(benchmarkEvidence?.textContent).toContain('贵州茅台')
  expect(benchmarkEvidence?.textContent).toContain('区间收益 +15.00%')
  expect(benchmarkEvidence?.textContent).toContain('最大回撤 -12.50%')
  expect(benchmarkEvidence?.textContent).toContain('沪深300')
  expect(benchmarkEvidence?.textContent).toContain('区间收益 +9.00%')
  expect(benchmarkEvidence?.textContent).toContain('最大回撤 -1.82%')
  expect(host.querySelector('[aria-label="关键价位风险"]')?.textContent).toContain('118.50')
  expect(network.mock.calls.every(call => !String(call[0]).includes('/api/stock-analysis/analyze') && !String(call[0]).includes('/review'))).toBe(true)
})

it('keeps the A-share C3 modules in order and puts the current stock question first', async () => {
  const { symbol } = installCnStockFixture()
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)

  const labels = ['研究对象与条件', '当前结论', '主图与技术证据', '财务摘要与基准比较', '来源与覆盖', '页面 AI', '页面动作']
  const nodes = labels.map(label => host.querySelector(`[aria-label="${label}"]`))
  expect(nodes.every(Boolean)).toBe(true)
  const positions = nodes.map(node => Array.from(host.querySelectorAll('*')).indexOf(node!))
  expect(positions).toEqual([...positions].sort((left, right) => left - right))
  const pageAi = host.querySelector('[aria-label="页面 AI"]')!
  const firstQuestion = pageAi.querySelector('button')
  expect(firstQuestion?.textContent).toContain('当前股票最近走势')
  expect(host.textContent).toContain('可以继续')
  expect(host.textContent).not.toContain('下一步与动作')
})

it('keeps the page object, source, manual favorite and question previews visible without a configured model', async () => {
  const { symbol } = installCnStockFixture({ configured: false })
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)

  expect(host.textContent).toContain('贵州茅台')
  expect(host.textContent).toContain('Tushare')
  expect(host.textContent).toContain('加入关注')
  const pageAi = host.querySelector('[aria-label="页面 AI"]')!
  expect(pageAi.textContent).toContain('配置模型后可直接运行')
  const question = [...pageAi.querySelectorAll<HTMLButtonElement>('button')]
    .find(button => button.textContent?.includes('当前股票最近走势'))!
  expect(question.disabled).toBe(true)
  await act(async () => question.click())
  expect(assistantStore.openAssistant).not.toHaveBeenCalled()
  expect(assistantStore.sendMessage).not.toHaveBeenCalled()
  expect(api.pbcioFavorite).not.toHaveBeenCalled()
})

it('uses a full-width wrapping question card layout for the 390px page AI group', async () => {
  const { symbol } = installCnStockFixture({ configured: false })
  const originalWidth = window.innerWidth
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: 390 })
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)

  const questions = host.querySelector('[aria-label="页面 AI 问题"]')!
  expect(questions.className).toContain('grid-cols-1')
  expect(questions.className).toContain('max-w-full')
  const buttons = [...questions.querySelectorAll<HTMLButtonElement>('button')]
  expect(buttons.length).toBeGreaterThanOrEqual(4)
  expect(buttons.every(button => button.style.whiteSpace === 'normal')).toBe(true)
  expect(buttons.every(button => button.textContent?.includes('当前') || button.textContent?.includes('比较') || button.textContent?.includes('关注'))).toBe(true)
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: originalWidth })
})

it('renders no interval return when the selected range has no valid observation', async () => {
  const { symbol } = installCnStockFixture()
  const original = vi.mocked(api.pbcioObservations).getMockImplementation()!
  vi.mocked(api.pbcioObservations).mockImplementation(async (dataset, params = {}) => {
    if (dataset === 'daily' && params.start_date) {
      return { symbol, dataset, rows: [], summary: {}, generation: 87, source: 'tushare' }
    }
    return original(dataset, params)
  })
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2020-01-01&end=2020-12-31`)

  const conclusion = host.querySelector('[aria-label="当前结论"]')!
  expect(conclusion.textContent).toContain('所选区间变化')
  expect(conclusion.textContent).toContain('—')
  expect(conclusion.textContent).toContain('没有交集')
  expect(conclusion.textContent).not.toContain('0.00%')
})

it('retries a failed daily query without removing the stock object, source or error context', async () => {
  const { symbol } = installCnStockFixture()
  const original = vi.mocked(api.pbcioObservations).getMockImplementation()!
  let historyCalls = 0
  vi.mocked(api.pbcioObservations).mockImplementation(async (dataset, params = {}) => {
    if (dataset === 'daily' && params.start_date) {
      historyCalls += 1
      if (historyCalls === 1) throw new Error('日线暂不可用')
    }
    return original(dataset, params)
  })
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)
  const visible = visibleText(host)
  expect(visible).toContain('历史行情暂时无法读取')
  expect(visible).toContain('请重试，或前往“来源与更新”检查数据源配置')
  expect(visible).not.toContain('日线暂不可用')
  expect(host.textContent).toContain('日线暂不可用')
  expect(host.querySelector('[aria-label="研究对象与条件"]')?.textContent).toContain('贵州茅台')
  expect(host.querySelector('[aria-label="来源与覆盖"]')?.textContent).toContain('Tushare')

  const retry = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '重试日线')!
  await act(async () => retry.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(historyCalls).toBe(2)
  expect(host.querySelector('[aria-label="当前结论"]')?.textContent).toContain('区间')
  expect(host.querySelector('[aria-label="来源与覆盖"]')?.textContent).toContain('Tushare')
})

it('retries a failed comparison module while preserving successful daily and source modules', async () => {
  const { symbol } = installCnStockFixture()
  vi.mocked(api.pbcioCompare).mockRejectedValue(new Error('比较服务暂不可用'))
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)
  expect(api.pbcioCompare).toHaveBeenCalledTimes(1)
  expect(host.querySelector('[aria-label="当前结论"]')?.textContent).toContain('115.00')
  expect(host.querySelector('[aria-label="来源与覆盖"]')?.textContent).toContain('Tushare')
  const visible = visibleText(host)
  expect(visible).toContain('股票与基准比较暂时无法读取')
  expect(visible).toContain('已成功的行情和来源结果仍保留')
  expect(visible).not.toContain('比较服务暂不可用')
  expect(host.textContent).toContain('比较服务暂不可用')
  expect(host.textContent).toContain('部分模块失败')

  const retry = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '重试比较')!
  await act(async () => retry.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(api.pbcioCompare).toHaveBeenCalledTimes(2)
  expect(host.textContent).toContain('比较服务暂不可用')
  expect(host.querySelector('[aria-label="当前结论"]')?.textContent).toContain('115.00')
  expect(host.querySelector('[aria-label="来源与覆盖"]')?.textContent).toContain('Tushare')
})

it('cancels favorite preview without writing and clears it when page conditions change', async () => {
  const { symbol } = installCnStockFixture()
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)
  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '加入关注')!.click())
  expect(host.querySelector('[aria-label="关注动作预览"]')).not.toBeNull()
  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '取消')!.click())
  expect(host.querySelector('[aria-label="关注动作预览"]')).toBeNull()
  expect(api.pbcioFavorite).not.toHaveBeenCalled()

  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '加入关注')!.click())
  const start = host.querySelector<HTMLInputElement>('[aria-label="起始日期"]')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(start, '2026-12-02')
    start.dispatchEvent(new Event('input', { bubbles: true }))
  })
  expect(host.querySelector('[aria-label="关注动作预览"]')).toBeNull()
  expect(getResearchContext()?.start_date).toBe('2026-12-02')
})

it('previews a manual favorite before POST and only reports success after GET readback contains the stock', async () => {
  const { symbol } = installCnStockFixture()
  let followed = false
  vi.mocked(api.pbcioFavorites).mockImplementation(async () => ({ symbols: followed ? [symbol] : [] }))
  vi.mocked(api.pbcioFavorite).mockImplementation(async () => { followed = true; return {} })
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)

  const add = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '加入关注')!
  await act(async () => add.click())
  expect(host.querySelector('[aria-label="关注动作预览"]')?.textContent).toContain('当前未关注')
  expect(host.querySelector('[aria-label="关注动作预览"]')?.textContent).toContain('目标已关注')
  expect(api.pbcioFavorite).not.toHaveBeenCalled()

  const confirm = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '确认加入关注')!
  await act(async () => confirm.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(api.pbcioFavorite).toHaveBeenCalledExactlyOnceWith(symbol, true)
  expect(api.pbcioFavorites).toHaveBeenCalledTimes(2)
  expect(host.textContent).toContain('已确认关注成功，来源为 Tushare')
  expect(getResearchContext()?.action_ids).toEqual([])
})

it('does not claim favorite success when the post-write GET readback omits the stock', async () => {
  const { symbol } = installCnStockFixture()
  vi.mocked(api.pbcioFavorites).mockResolvedValue({ symbols: [] })
  vi.mocked(api.pbcioFavorite).mockResolvedValue({})
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)

  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '加入关注')!.click())
  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '确认加入关注')!.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(host.querySelector('[aria-label="关注动作预览"]')?.textContent).toContain('关注结果未能确认')
  expect(host.querySelector('[aria-label="关注结果技术详情"]')?.textContent).toContain('GET 回读未包含当前股票')
  expect(host.textContent).not.toContain('已确认关注成功，来源为 Tushare')
  expect(getResearchContext()?.action_ids).toEqual(['research_favorite'])
})

it.each([
  ['already followed', () => Promise.resolve({ symbols: ['600519.SH'] }), '已确认关注成功，来源为 Tushare'],
  ['read failed', () => Promise.reject(new Error('关注状态不可用')), '无法确认关注状态，本次操作未保存，请重试'],
] as const)('keeps favorite actions fail closed when state is %s', async (_name, readback, expectedText) => {
  const { symbol } = installCnStockFixture()
  vi.mocked(api.pbcioFavorites).mockImplementation(readback)
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(host.textContent).toContain(expectedText)
  expect(getResearchContext()?.action_ids).toEqual([])
})

it('publishes financial subview context above the parent and restores the stock page when the view closes', async () => {
  const { symbol } = installCnStockFixture()
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)
  expect(getResearchContext()).toMatchObject({ dataset: 'daily', page_id: 'asset.stock.detail', action_ids: ['research_favorite'] })

  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '财务报表')!.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(getResearchContext()).toMatchObject({
    page_id: 'asset.stock.detail',
    symbol,
    dataset: 'financials',
    report_period: '2026-09-30',
    currency: 'CNY',
    generation: 87,
    filters: { statement: 'metrics', source: '原财务服务' },
    action_ids: ['research_favorite'],
  })

  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '利润表')!.click())
  expect(getResearchContext()?.filters?.statement).toBe('income')
  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '行情与技术')!.click())
  expect(getResearchContext()).toMatchObject({ dataset: 'daily', filters: { statement: '' } })
})

it('replaces price and comparison AI questions with financial-context questions in the financial subview', async () => {
  const { symbol } = installCnStockFixture()
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)
  expect(host.querySelector('[aria-label="页面 AI"]')?.textContent).toContain('比较 600519.SH 与 000300.SH')
  expect(host.textContent).not.toContain('当前行情、财务和比较证据中哪些有数据支撑')

  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '财务报表')!.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  const pageAi = host.querySelector('[aria-label="页面 AI"]')!
  expect(pageAi.textContent).toContain('2026-09-30')
  expect(pageAi.textContent).toContain('原财务服务')
  expect(pageAi.textContent).not.toContain('当前共同有效区间的走势、回撤和关键价位风险')
  expect(pageAi.textContent).not.toContain('当前股票最近走势')

  assistantStore.setPageContext.mockClear()
  const question = [...pageAi.querySelectorAll<HTMLButtonElement>('button')]
    .find(button => button.textContent?.includes('当前报告期'))!
  await act(async () => question.click())
  expect(assistantStore.openAssistant).toHaveBeenCalledOnce()
  expect(assistantStore.setPageContext).toHaveBeenCalledWith(expect.objectContaining({
    dataset: 'financials',
    report_period: '2026-09-30',
  }))
  expect(assistantStore.sendMessage.mock.calls[0][0]).not.toContain('比较 000300.SH')
})

it('uses shared accent semantic tokens for the financial AI entry and historical-report action', async () => {
  const { symbol } = installCnStockFixture()
  vi.spyOn(aiReportStore, 'findLatestHistoryReport').mockResolvedValue({
    id: 'report-financial',
    symbol,
    name: '贵州茅台',
    content: '历史财务分析',
    created_at: '2026-12-08T10:00:00+08:00',
    focus: '财务质量',
  })
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&view=financial&statement=metrics&start=2026-12-01&end=2026-12-08`)

  const aiButton = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent?.includes('AI 财务分析'))!
  expect(aiButton.className).toContain('accent')
  expect(aiButton.className).not.toMatch(/purple|fuchsia/)
  await act(async () => aiButton.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))

  const reanalyze = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '重新分析')!
  expect(reanalyze.className).toContain('accent')
  expect(reanalyze.className).not.toMatch(/purple|fuchsia/)
  expect(host.querySelector('.bg-purple-400\\/12')).toBeNull()
})

it('disables the financial analysis entry and shows the configuration link without a model', async () => {
  const { symbol } = installCnStockFixture({ configured: false })
  const findReport = vi.spyOn(aiReportStore, 'findLatestHistoryReport')
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&view=financial&statement=metrics`)

  const aiButton = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent?.includes('AI 财务分析'))!
  expect(aiButton.disabled).toBe(true)
  expect(host.textContent).toContain('配置模型后使用财务分析')
  expect(host.querySelector('a[href="/settings?tab=ai"]')).not.toBeNull()
  await act(async () => aiButton.click())
  expect(findReport).not.toHaveBeenCalled()
})

it('turns a financial 403 into an actionable business error and keeps the raw exception in details', async () => {
  const { symbol } = installCnStockFixture()
  vi.mocked(api.financialMetrics).mockRejectedValue(new Error('403 Forbidden: provider capability missing'))
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&view=financial&statement=metrics`)

  const visible = visibleText(host)
  expect(visible).toContain('当前数据源暂不支持财务报表')
  expect(visible).toContain('可查看配置或切换来源')
  expect(visible).not.toContain('403 Forbidden')
  const details = host.querySelector('[aria-label="财务错误技术详情"]')
  expect(details?.textContent).toContain('403 Forbidden: provider capability missing')
})

it('does not request financial rows or emit a raw capability toast when financial status is unavailable', async () => {
  const { symbol } = installCnStockFixture()
  vi.mocked(api.financialStatus).mockResolvedValue({ available: false, tables: {}, last_sync: {} })
  vi.mocked(api.financialMetrics).mockRejectedValue(new Error('capability not available: financial; configure a source'))
  vi.mocked(api.financialIncome).mockRejectedValue(new Error('capability not available: financial; configure a source'))
  vi.mocked(api.financialBalanceSheet).mockRejectedValue(new Error('capability not available: financial; configure a source'))
  vi.mocked(api.financialCashFlow).mockRejectedValue(new Error('capability not available: financial; configure a source'))
  vi.mocked(api.financialShares).mockRejectedValue(new Error('capability not available: financial; configure a source'))

  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&view=financial&statement=metrics`)

  expect(api.financialMetrics).not.toHaveBeenCalled()
  expect(api.financialIncome).not.toHaveBeenCalled()
  expect(api.financialBalanceSheet).not.toHaveBeenCalled()
  expect(api.financialCashFlow).not.toHaveBeenCalled()
  expect(api.financialShares).not.toHaveBeenCalled()
  expect(toast).not.toHaveBeenCalledWith(expect.stringMatching(/capability not available/i), 'error')
  const visible = visibleText(host)
  expect(visible).toContain('当前数据源暂不支持财务报表')
  expect(visible).toContain('可查看配置或切换来源')
  expect(visible).not.toContain('capability not available')
  expect(host.querySelector('a[href="/settings?tab=data-sources"]')).not.toBeNull()
})

it('keeps user-visible stock copy free of implementation identifiers and prompt internals', async () => {
  const { symbol } = installCnStockFixture()
  const originalObservations = vi.mocked(api.pbcioObservations).getMockImplementation()!
  vi.mocked(api.pbcioObservations).mockImplementation(async (dataset, params = {}) => {
    const result = await originalObservations(dataset, params)
    return { ...result, source: result.source === 'tushare' ? 'tsp' : result.source, rows: result.rows.map(row => ({ ...row, source: row.source === 'tushare' ? 'tsp' : row.source })) }
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'tsp', display_name: 'Tushare', datasets: ['daily'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: { daily: 'tsp' }, schedules: [], generation: 87,
  })
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)

  const visible = visibleText(host)
  expect(visible).not.toMatch(/只读|动作 ·|daily|generation|SnapshotRef|revision|GET|fail closed|action[_ ]?id|research_favorite|Q-\d+|(^|\W)tsp(\W|$)/i)
  expect(visible).toContain('本机原生历史')
  expect(visible).not.toContain('Tushare')
  expect(host.textContent).not.toMatch(/(^|\W)tsp(\W|$)/i)
  expect(host.querySelector('[aria-label="来源与覆盖"] a')?.getAttribute('href')).toContain('source=tsp')

  const prompts = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')]
  for (const button of prompts) await act(async () => button.click())
  for (const [prompt] of assistantStore.sendMessage.mock.calls) {
    expect(prompt).not.toMatch(/generation|dataset|SnapshotRef|revision/i)
  }
})

it('keeps published Tushare rows and native history rows labeled separately', async () => {
  const { symbol } = installCnStockFixture()
  const original = vi.mocked(api.pbcioObservations).getMockImplementation()!
  vi.mocked(api.pbcioObservations).mockImplementation(async (dataset, params = {}) => {
    const result = await original(dataset, params)
    if (dataset !== 'daily') return result
    return {
      ...result,
      source: 'tsp',
      rows: result.rows.map((row, index) => ({ ...row, source: params.start_date && index === 0 ? 'tushare' : 'tsp' })),
    }
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [
      { name: 'tsp', display_name: 'Tushare', datasets: ['daily'], config_fields: [], config: {}, enabled: true, configured: true },
      { name: 'tushare', display_name: 'Tushare', datasets: ['daily'], config_fields: [], config: {}, enabled: true, configured: true },
    ],
    routes: { daily: 'tsp' }, schedules: [], generation: 87,
  })

  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)
  const visible = visibleText(host)

  expect(visible).toContain('本机原生历史')
  expect(host.textContent).toContain('Tushare')
  expect(host.textContent).not.toMatch(/(^|\W)tsp(\W|$)/i)
  expect(host.querySelector('[aria-label="来源与覆盖"]')?.textContent).toContain('本机原生历史')
})

it('uses business copy in the stock header and page AI while retaining technical context internally', async () => {
  const { symbol } = installCnStockFixture()
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)

  const object = host.querySelector('[aria-label="研究对象与条件"]')!
  const pageAi = host.querySelector('[aria-label="页面 AI"]')!
  expect(object.textContent).not.toContain('数据集 daily')
  expect(object.textContent).not.toContain('generation')
  expect(pageAi.textContent).not.toContain('只读')
  expect(pageAi.textContent).not.toContain('动作 ·')
  expect(pageAi.textContent).not.toContain('daily')
  expect(pageAi.textContent).not.toContain('generation')
  expect(pageAi.textContent).not.toContain('research_favorite')
  expect([...pageAi.querySelectorAll('button')].some(button => button.textContent === '关注贵州茅台')).toBe(true)

  const evidence = host.querySelector('details[aria-label="来源与证据详情"]')!
  expect(evidence.querySelector('summary')?.textContent).toBe('来源与证据')
  expect(evidence.textContent).toContain('dataset')
  expect(evidence.textContent).toContain('daily')
  expect(evidence.textContent).toContain('generation')
  expect(getResearchContext()).toMatchObject({ dataset: 'daily', generation: 87, action_ids: ['research_favorite'] })
})

it('explains favorite confirmation with consequences and readback in user language', async () => {
  const { symbol } = installCnStockFixture()
  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)
  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '加入关注')!.click())

  const preview = host.querySelector('[aria-label="关注动作预览"]')!
  expect(preview.textContent).toContain('不会重复关注')
  expect(preview.textContent).toContain('完成后会回读确认')
  expect(preview.textContent).toContain('确认前不会写入')
  expect(preview.textContent).toContain('只影响当前股票的关注列表')
  for (const internal of ['action_label', 'resource_id', 'idempotency', 'preview_required', 'readback', 'receipt_target', 'research_favorite']) {
    expect(preview.textContent).not.toContain(internal)
  }
})

it('displays readable labels for an unconfigured strategy and paused trading', async () => {
  await mount(<Records rows={[{ name: 'V3', status: 'unconfigured' }, { name: 'DPM', status: 'HALT' }]}
    columns={[['name', '策略'], ['status', '状态']]} />, '/')
  expect(Array.from(host.querySelectorAll('tbody tr')).map(row => row.textContent)).toEqual([
    'V3待配置', 'DPM暂停买卖',
  ])
})

it('keeps catalog resizing responsive and ignores callbacks queued before a page unmounts', async () => {
  let resize = () => {}
  const disconnect = vi.fn()
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback: ResizeObserverCallback) { resize = () => callback([], this as unknown as ResizeObserver) }
    observe() {}
    disconnect = disconnect
  })
  const width = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1024)
  await mount(<CatalogLayout selected="ONE.US" catalog="目录" onClear={() => {}}>详情</CatalogLayout>, '/research/stocks')
  expect(host.querySelector('[aria-label="标的目录"]')).not.toBeNull()
  width.mockReturnValue(640)
  await act(async () => resize())
  expect(host.querySelector('[aria-label="标的目录"]')).toBeNull()
  await act(async () => root.render(<div>其他页面</div>))
  expect(disconnect).toHaveBeenCalledOnce()
  expect(() => resize()).not.toThrow()
})

it('keeps the existing settings entry instead of wrapping it in a second source manager', async () => {
  await mount(<SourceManager />, '/settings?source_view=config&source=tushare')
  expect(host.textContent).toContain('在用行情配置')
  expect(host.textContent).not.toContain('数据链路与更新')
  expect(host.textContent).not.toContain('在用 A 股行情能力')
})

it('links native pipeline receipts to the data job detail and offers a failed rerun', async () => {
  vi.spyOn(api, 'pbcioSources').mockResolvedValue({
    sources: [], routes: {}, schedules: [], generation: 1,
    native_pipeline_health: {
      daily: {
        status: 'failed', job_id: 'pipeline-failed', target_date: '2026-12-11',
        rows_received: null, latest_date: null, error_category: 'upstream_failed',
        checked_at: '2026-12-11T15:36:00+08:00', projection_source: 'pipeline_job_receipt',
      },
    },
  })
  vi.spyOn(api, 'dataStatus').mockResolvedValue({
    last_pipeline_run: null, next_pipeline_run: null,
  } as unknown as Awaited<ReturnType<typeof api.dataStatus>>)
  await mount(<Sources />, '/research/sources')
  expect([...host.querySelectorAll('a')].some(link => link.getAttribute('href') === '/data?job=pipeline-failed')).toBe(true)
  expect([...host.querySelectorAll('button')].some(button => button.textContent === '失败重跑')).toBe(true)
})

it('keeps task parameters in an opt-in section while normal updates use the form', async () => {
  await mount(<SyncForm />, '/research/tasks')
  const extra = host.querySelector<HTMLTextAreaElement>('[aria-label="附加同步参数"]')!
  const advanced = extra.closest('details')!
  expect(advanced.open).toBe(false)
  expect(host.querySelector('[aria-label="同步标的"]')?.closest('details')).toBeNull()
  await act(async () => advanced.querySelector('summary')!.click())
  expect(advanced.open).toBe(true)
})

it('renders the merged index research page with A/HK/US market tabs', async () => {
  await mount(<IndexResearch />, '/research/indices?market=HK')
  expect(host.textContent).toContain('指数研究')
  const buttons = [...host.querySelectorAll('button')].map(button => button.textContent?.trim())
  expect(buttons).toContain('A股')
  expect(buttons).toContain('港股')
  expect(buttons).toContain('美股')
})

it('mounts the broad market environment panels on the index root and keeps them off detail pages', async () => {
  await mount(<IndexResearch />, '/research/indices?market=CN')
  expect(api.pbcioIndexMarketEnvironment).toHaveBeenCalledWith(
    ['000300.SH', '000016.SH', '000510.SH', '000905.SH', '000852.SH', '000688.SH', 'SPX.US'],
    ['CN'],
    expect.any(String),
  )
  expect(host.querySelector('[aria-label="宽基市场环境"]')).not.toBeNull()

  await act(async () => root.unmount())
  root = createRoot(host)
  await mount(<IndexResearch />, '/research/indices?market=CN&symbol=000300.SH')
  expect(host.querySelector('[aria-label="宽基市场环境"]')).toBeNull()
})

it('shows a neutral broad index overview before drilling into a single index', async () => {
  vi.mocked(api.pbcioIndexMarketOverview).mockResolvedValue({
    available: true,
    common_start: '2025-12-09',
    common_end: '2026-12-08',
    common_observations: 240,
    generation: 67,
    note: '只在共同已发布交易日归一。',
    markets: [
      { symbol: '000300.SH', name: '沪深300', market: 'CN', available: true, latest_date: '2026-12-08', source: 'csi', period_return_pct: -13.15, volatility_20d: 18.31, drawdown_52w: -20.67, quality: { first_date: '2025-12-09', latest_date: '2026-12-08', observations: 242, common_observations: 240, common_coverage_pct: 99.2, latest_lag_days: 0, status: 'aligned' } },
      { symbol: 'HSI.HK', name: '恒生指数', market: 'HK', available: true, latest_date: '2026-12-08', source: 'yahoo', period_return_pct: -12.47, volatility_20d: 16.9, drawdown_52w: -19.36, quality: { first_date: '2025-12-09', latest_date: '2026-12-08', observations: 246, common_observations: 240, common_coverage_pct: 97.6, latest_lag_days: 0, status: 'aligned' } },
      { symbol: 'SPX.US', name: '标普500', market: 'US', available: true, latest_date: '2026-12-08', source: 'shiller', period_return_pct: 5.49, volatility_20d: 27.27, drawdown_52w: -7.63, quality: { first_date: '2025-12-09', latest_date: '2026-12-08', observations: 250, common_observations: 240, common_coverage_pct: 96, latest_lag_days: 0, status: 'aligned' } },
    ],
    series: [
      { symbol: '沪深300', price_basis: 'price_index', currency: 'CNY', points: [{ date: '2025-12-09', value: 100 }, { date: '2026-12-08', value: 112.3 }] },
      { symbol: '恒生指数', price_basis: 'price_index', currency: 'HKD', points: [{ date: '2025-12-09', value: 100 }, { date: '2026-12-08', value: 108.1 }] },
      { symbol: '标普500', price_basis: 'price_index', currency: 'USD', points: [{ date: '2025-12-09', value: 100 }, { date: '2026-12-08', value: 105.6 }] },
    ],
  })
  vi.mocked(api.pbcioIndexCrossSection).mockResolvedValue({
    available: true, market: 'CN', category: '宽基', as_of: '2026-12-08',
    available_count: 2, requested_count: 2, universe_total: 7, scan_limit: 20, generation: 72,
    range: { start: '2025-12-09', end: '2026-12-08', days: 366 },
    items: [
      { symbol: '000300.SH', name: '沪深300', market: 'CN', latest_date: '2026-12-08', period_return_pct: -13.15, momentum_20d: -1.12, volatility_20d: 18.31, drawdown_52w: -20.67, observations: 240 },
      { symbol: '000016.SH', name: '上证50', market: 'CN', latest_date: '2026-12-08', period_return_pct: -9.2, momentum_20d: 0.4, volatility_20d: 14.2, drawdown_52w: -15.1, observations: 240 },
    ],
    missing: [],
    note: '按区间价格变化排序。',
  })

  await mount(<IndexResearch />, '/research/indices?market=CN')

  expect(host.textContent).toContain('宽基总览')
  expect(host.textContent).toContain('沪深300')
  expect(host.textContent).toContain('恒生指数')
  expect(host.textContent).toContain('标普500')
  expect(host.textContent).toContain('共同日期归一走势')
  expect(host.textContent).toContain('240 个共同日')
  expect(host.textContent).toContain('跨市场数据质量')
  expect(host.textContent).toContain('共同日 240/242 个观察 · 占本市场样本 99.2%')
  expect(host.textContent).toContain('共同日对齐')
  expect(host.textContent).toContain('收益—风险象限')
  expect(host.textContent).toContain('区间收益领先')
  expect(host.textContent).toContain('标普500 · +5.49%')
  expect(host.textContent).toContain('指数横截面')
  expect(host.textContent).toContain('区间收益横截面')
  expect(host.querySelector('[aria-label*="指数收益风险散点"]')).not.toBeNull()
  expect(host.textContent).toContain('沪深300')
  expect(host.textContent).toContain('-13.15%')
})

it('changes the index cross-section research window without leaving the overview', async () => {
  await mount(<IndexResearch />, '/research/indices?market=CN')

  const quarter = [...host.querySelectorAll('button')].find(button => button.textContent?.trim() === '近3月')!
  expect(quarter).not.toBeUndefined()
  await act(async () => quarter.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))

  expect(api.pbcioIndexCrossSection).toHaveBeenLastCalledWith('CN', '宽基', 90, 20, 0)
})

it('keeps the cross-section category aligned with the page filter', async () => {
  await mount(<IndexResearch />, '/research/indices?market=CN&category=行业')
  expect(api.pbcioIndexCrossSection).toHaveBeenLastCalledWith('CN', '行业', 366, 20, 0)
})

it('uses the coverage matrix to navigate across markets and categories', async () => {
  await mount(<IndexResearch />, '/research/indices?market=CN&category=宽基')
  expect(host.textContent).toContain('指数覆盖地图')
  expect(host.textContent).toContain('309')
  expect(host.textContent).toContain('估值覆盖')
  const usIndustry = host.querySelector<HTMLButtonElement>('[aria-label="美股行业覆盖 1/1"]')!
  expect(usIndustry).not.toBeNull()
  await act(async () => usIndustry.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(api.pbcioIndexCrossSection).toHaveBeenLastCalledWith('US', '行业', 366, 20, 0)
})

it('links valuation gaps to registered source cards and states when no source exists', async () => {
  await mount(<IndexResearch />, '/research/indices?market=CN&category=行业')

  const valuation = host.querySelector<HTMLAnchorElement>('[aria-label="A股行业估值：打开中证指数官方成分与估值"]')
  expect(valuation).not.toBeNull()
  expect(valuation?.getAttribute('href')).toBe('/settings?tab=data-sources&source_view=routing&dataset=index_valuation&source=csi&market=CN&category=%E8%A1%8C%E4%B8%9A')
  expect(host.textContent).toContain('暂无已注册估值源')
})

it('refetches coverage when the user returns from source management', async () => {
  let calls = 0
  vi.mocked(api.pbcioIndexCoverage).mockImplementation(async () => {
    calls += 1
    return {
      available: true, as_of: '2026-12-08', cells: [], note: '覆盖刷新测试', generation: calls,
      totals: {
        total_count: 0, available_count: 0, missing_count: 0, coverage_pct: 0,
        valuation_available_count: 0, valuation_missing_count: 0, valuation_coverage_pct: 0,
      },
    }
  })

  await mount(<IndexResearch />, '/research/indices?market=CN')
  await act(async () => root.render(<div>离开指数页</div>))
  await mount(<IndexResearch />, '/research/indices?market=CN')

  expect(calls).toBeGreaterThanOrEqual(2)
})

it('shows index breadth and can page through a category without losing the research window', async () => {
  vi.mocked(api.pbcioIndexCrossSection).mockImplementation(async (_market, _category, days, _limit, offset) => ({
    available: true, market: 'CN', category: '行业', as_of: '2026-12-08',
    available_count: 2, requested_count: 2, universe_total: 22, scan_limit: 20,
    offset, next_offset: (offset ?? 0) + 2, has_more: (offset ?? 0) === 0,
    range: { start: '2025-12-08', end: '2026-12-09', days: days ?? 366 },
    summary: {
      positive_count: 1, negative_count: 1, unchanged_count: 0,
      up_share_pct: 50, median_return_pct: 1.25,
      average_volatility_20d: 18.4, average_drawdown_52w: -12.3,
      leader: { symbol: 'A.SH', name: '行业A', period_return_pct: 8.2 },
      laggard: { symbol: 'B.SH', name: '行业B', period_return_pct: -5.7 },
    },
    distribution: [
      { label: '≤ -20%', count: 0, pct: 0 }, { label: '-20% ~ -10%', count: 0, pct: 0 },
      { label: '-10% ~ -5%', count: 0, pct: 0 }, { label: '-5% ~ 0%', count: 1, pct: 50 },
      { label: '0% ~ 5%', count: 0, pct: 0 }, { label: '5% ~ 10%', count: 1, pct: 50 },
      { label: '10% ~ 20%', count: 0, pct: 0 }, { label: '> 20%', count: 0, pct: 0 },
    ],
    items: [
      { symbol: 'A.SH', name: '行业A', market: 'CN', latest_date: '2026-12-08', period_return_pct: 8.2, volatility_20d: 20.1, drawdown_52w: -9.5, observations: 240 },
      { symbol: 'B.SH', name: '行业B', market: 'CN', latest_date: '2026-12-08', period_return_pct: -5.7, volatility_20d: 16.7, drawdown_52w: -15.1, observations: 240 },
    ],
    missing: [], generation: 73,
    correlation: {
      available: true,
      symbols: [
        { symbol: 'A.SH', name: '行业A' },
        { symbol: 'B.SH', name: '行业B' },
      ],
      matrix: [
        [{ correlation: 1, samples: 240 }, { correlation: 0.72, samples: 238 }],
        [{ correlation: 0.72, samples: 238 }, { correlation: 1, samples: 240 }],
      ],
      average_pairwise: 0.72,
      highest_pair: {
        left: { symbol: 'A.SH', name: '行业A' },
        right: { symbol: 'B.SH', name: '行业B' },
        correlation: 0.72, samples: 238,
      },
      lowest_pair: {
        left: { symbol: 'A.SH', name: '行业A' },
        right: { symbol: 'B.SH', name: '行业B' },
        correlation: 0.72, samples: 238,
      },
      minimum_observations: 20,
      note: '按共同已发布交易日计算。',
    },
    note: '按区间价格变化排序。',
  }))

  await mount(<IndexResearch />, '/research/indices?market=CN')
  expect(host.textContent).toContain('区间收益中位数')
  expect(host.textContent).toContain('上涨占比')
  expect(host.textContent).toContain('50.0%')
  expect(host.textContent).not.toContain('%%')
  expect(host.querySelector('[aria-label="指数区间收益分布"]')).not.toBeNull()
  expect(host.textContent).toContain('指数相关性矩阵')
  expect(host.textContent).toContain('平均两两相关')
  expect(host.querySelector('[aria-label="指数相关性热力矩阵"]')).not.toBeNull()

  const next = [...host.querySelectorAll('button')].find(button => button.textContent?.trim() === '下一批')!
  await act(async () => next.click())
  expect(api.pbcioIndexCrossSection).toHaveBeenLastCalledWith('CN', '宽基', 366, 20, 2)
})

it('shows an index-specific coverage gap without claiming that the latest quote is available', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [{ symbol: 'HSI.HK', name: '恒生指数', market: 'HK', asset_type: 'index', category: '宽基' }],
    total: 1,
  })
  await mount(<IndexResearch />, '/research/indices?market=HK&symbol=HSI.HK')
  await vi.waitFor(() => expect(host.textContent).toContain('覆盖查询已经完成'))
  expect(host.textContent).toContain('核对来源卡片和同步日志')
  expect(host.textContent).toContain('来源与更新')
})

it('uses the latest published quote to explain a range miss instead of asking for another sync', async () => {
  const symbol = '000010.SH'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [{ symbol, name: '上证180', market: 'CN', asset_type: 'index', category: '宽基', source: 'tsp' }],
    total: 1,
  })
  vi.mocked(api.pbcioObservations).mockImplementation(async (_dataset, params) => {
    if (params?.limit === 2) {
      return {
        symbol, dataset: 'daily', generation: 1, summary: {},
        rows: [{ symbol, date: '2026-12-08', close: 9157.11, source: 'tsp' }],
      }
    }
    return {
      symbol, dataset: 'daily', rows: [], summary: {}, generation: 1,
      reason: '尚无该区间的已发布日线，请在数据管理同步该标的。',
    }
  })
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({
    levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] },
    summary: '', dates: [], series: {},
  })

  await mount(<IndexResearch />, `/research/indices?market=CN&symbol=${symbol}&start=2020-01-01&end=2020-12-31`)

  await vi.waitFor(() => expect(host.textContent).toContain('最新日期为 2026-12-08'))
  expect(host.textContent).toContain('不需要重复同步')
  expect(host.querySelector('[aria-label="指数区间覆盖诊断"]')).not.toBeNull()
  expect(host.textContent).toContain('所选区间早于最新覆盖')
  expect(host.textContent).not.toContain('尚无该区间的已发布日线')
  expect(host.textContent).not.toContain('请先在数据管理核对标的')
  const reset = await vi.waitFor(() => [...host.querySelectorAll('button')].find(button => button.textContent?.trim() === '查看最近一年指数行情')!)
  await act(async () => reset.click())
  expect(api.pbcioObservations).toHaveBeenCalledWith('daily', expect.objectContaining({
    symbol, start_date: '2025-12-08', end_date: '2026-12-08',
  }))
})

it('uses catalog coverage when the latest quote request is empty for an index range miss', async () => {
  const symbol = '000010.SH'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [{
      symbol, name: '上证180', market: 'CN', asset_type: 'index', category: '宽基',
      source: 'tsp', latest_date: '2026-12-08',
    }],
    total: 1,
  })
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol, dataset: 'daily', rows: [], summary: {}, generation: 1,
  })
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({
    levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] },
    summary: '', dates: [], series: {},
  })

  await mount(<IndexResearch />, `/research/indices?market=CN&symbol=${symbol}&start=2020-01-01&end=2020-12-31`)

  await vi.waitFor(() => expect(host.textContent).toContain('最新日期为 2026-12-08'))
  expect(host.textContent).toContain('不需要重复同步')
  expect(host.textContent).not.toContain('可先在“来源与更新”核对数据源与同步区间')
})

it('uses the visible directory coverage when selected-index metadata is incomplete', async () => {
  const symbol = '000010.SH'
  vi.mocked(api.pbcioCatalog).mockImplementation(async params => {
    if (params?.q === symbol) {
      return {
        items: [{ symbol, name: '上证180', market: 'CN', asset_type: 'index', category: '宽基', source: 'tsp' }],
        total: 1,
      }
    }
    return {
      items: [{ symbol, name: '上证180', market: 'CN', asset_type: 'index', category: '宽基', source: 'tsp', latest_date: '2026-12-08' }],
      total: 1,
    }
  })
  vi.mocked(api.pbcioObservations).mockImplementation(async (_dataset, params) => ({
    symbol, dataset: 'daily', generation: 1, summary: {},
    rows: params?.limit === 2 ? [] : [],
  }))
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({
    levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] },
    summary: '', dates: [], series: {},
  })

  await mount(<IndexResearch />, `/research/indices?market=CN&symbol=${symbol}&start=2020-01-01&end=2020-12-31`)

  await vi.waitFor(() => expect(host.textContent).toContain('最新日期为 2026-12-08'))
  expect(host.textContent).toContain('不需要重复同步')
  expect(host.textContent).not.toContain('覆盖查询已经完成')
})

it('surfaces a latest-coverage read error instead of asking for another sync', async () => {
  const symbol = '000010.SH'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [{ symbol, name: '上证180', market: 'CN', asset_type: 'index', category: '宽基', source: 'tsp' }],
    total: 1,
  })
  vi.mocked(api.pbcioObservations).mockImplementation(async (_dataset, params) => {
    if (params?.limit === 2) throw new Error('最新覆盖请求失败')
    return { symbol, dataset: 'daily', rows: [], summary: {}, generation: 1 }
  })
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({
    levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] },
    summary: '', dates: [], series: {},
  })

  await mount(<IndexResearch />, `/research/indices?market=CN&symbol=${symbol}&start=2020-01-01&end=2020-12-31`)

  expect(host.textContent).toContain('最新覆盖请求失败')
  expect(host.textContent).not.toContain('核对来源卡片和同步日志')
})

it('waits for the latest quote before deciding that an index range has no published rows', async () => {
  const symbol = '000010.SH'
  let resolveLatest: (value: Awaited<ReturnType<typeof api.pbcioObservations>>) => void = () => {}
  const latest = new Promise<Awaited<ReturnType<typeof api.pbcioObservations>>>(resolve => { resolveLatest = resolve })
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [{ symbol, name: '上证180', market: 'CN', asset_type: 'index', category: '宽基', source: 'tsp' }],
    total: 1,
  })
  vi.mocked(api.pbcioObservations).mockImplementation(async (_dataset, params) => {
    if (params?.limit === 2) return latest
    return { symbol, dataset: 'daily', rows: [], summary: {}, generation: 1 }
  })
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({
    levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] },
    summary: '', dates: [], series: {},
  })

  await mount(<IndexResearch />, `/research/indices?market=CN&symbol=${symbol}&start=2020-01-01&end=2020-12-31`)

  expect(host.textContent).toContain('正在读取已发布数据')
  expect(host.textContent).not.toContain('与已发布日期没有交集')
  expect(host.textContent).not.toContain('可先在“来源与更新”核对数据源与同步区间')

  await act(async () => resolveLatest({
    symbol, dataset: 'daily', generation: 1, summary: {},
    rows: [{ symbol, date: '2026-12-08', close: 9157.11, source: 'tsp' }],
  }))
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(host.textContent).toContain('最新日期为 2026-12-08')
  expect(host.textContent).toContain('不需要重复同步')
})

it('visualizes selected index coverage against the actual published observation span', async () => {
  const symbol = '000010.SH'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [{ symbol, name: '上证180', market: 'CN', asset_type: 'index', category: '宽基', source: 'tsp', latest_date: '2026-12-08' }],
    total: 1,
  })
  vi.mocked(api.pbcioObservations).mockImplementation(async (_dataset, params) => {
    if (params?.limit === 2) {
      return {
        symbol, dataset: 'daily', generation: 1, source: 'tsp', summary: {},
        rows: [{ symbol, date: '2026-12-08', close: 9157.112, source: 'tsp' }],
      }
    }
    return {
      symbol, dataset: 'daily', generation: 1, source: 'tsp',
      rows: [
        { symbol, date: '2026-12-01', open: 9000, high: 9100, low: 8950, close: 9050, source: 'tsp' },
        { symbol, date: '2026-12-02', open: 9050, high: 9160, low: 9010, close: 9150, source: 'tsp' },
      ],
      summary: { count: 2, start_date: '2026-12-01', end_date: '2026-12-02', change_ratio: 0.011, max_drawdown_ratio: -0.01 },
    }
  })
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({
    levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] },
    summary: '', dates: [], series: {},
  })

  await mount(<IndexResearch />, `/research/indices?market=CN&symbol=${symbol}&start=2026-12-01&end=2026-12-08`)

  await vi.waitFor(() => expect(host.querySelector('[aria-label="指数区间覆盖诊断"]')?.textContent).toContain('区间有已发布数据'))
  const timeline = host.querySelector('[aria-label="指数区间覆盖诊断"]')
  expect(timeline).not.toBeNull()
  expect(timeline?.textContent).toContain('2026-12-01 → 2026-12-02')
  expect(timeline?.querySelector('[aria-label="指数查询窗口与实际发布覆盖时间线"]')).not.toBeNull()
})

it('renders ERP decomposition, valuation lag and the four-combination broad index matrix', async () => {
  vi.mocked(api.pbcioIndexAnalysis).mockResolvedValue({
    symbol: 'SPX.US',
    bond_market: 'CN',
    fear_greed: {
      available: true, score: 36.5, label: '恐惧', observations: 500,
      components: [{ key: 'momentum', label: '价格动量', available: true, value: -2.1, unit: '%', score: 36, note: '样本' }],
      history: [
        { date: '2026-09-01', score: 29.5, label: '恐惧', components: { momentum: 29.5 } },
        { date: '2026-10-15', score: 33.2, label: '恐惧', components: { momentum: 33.2 } },
        { date: '2026-12-07', score: 36.5, label: '恐惧', components: { momentum: 36.5 } },
      ],
      regime_distribution: [
        { label: '极度恐惧', count: 0, pct: 0 },
        { label: '恐惧', count: 20, pct: 15.9 },
        { label: '中性', count: 34, pct: 27 },
        { label: '贪婪', count: 72, pct: 57.1 },
        { label: '极度贪婪', count: 0, pct: 0 },
      ],
      history_change_20d: 7,
      note: '简化版恐贪指数',
    },
    erp: {
      available: true, latest: -0.94, latest_date: '2026-09-01', latest_pe: 25.9,
      latest_bond_yield: 1.68, samples: 60, mean: -1.1, std: 0.5, zscore: -1.4,
      percentile: 8.8, band_low: -1.6, band_high: -0.6, bond_source: '国债曲线',
      series: [
        { date: '2026-07-01', erp: -1.3, pe: 27.3, bond_yield: 1.74 },
        { date: '2026-08-01', erp: -1.1, pe: 27.1, bond_yield: 1.71 },
        { date: '2026-09-01', erp: -0.94, pe: 25.9, bond_yield: 1.68 },
      ],
    },
    metrics: {
      available: true, as_of: '2026-12-07', observations: 500, momentum_20d: 1.2,
      momentum_60d: 3.1, volatility_20d: 14.2, drawdown_52w: -3.4, rsi_14: 58.2,
      ma20_deviation: 0.8, ma60_deviation: 2.1,
    },
    sources: { daily: ['yahoo'], valuation: ['shiller'], bond: ['chinabond'] },
  })
  vi.mocked(api.pbcioIndexRiskMatrix).mockResolvedValue({
    available: true,
    generation: 67,
    note: '四个格子的最新日期可能不同。',
    benchmarks: [
      {
        symbol: '000300.SH', name: '沪深300', market: 'CN',
        combinations: {
          CN: { available: true, latest: 6.08, latest_date: '2026-12-08', latest_pe: 13.11, latest_bond_yield: 1.55, percentile: 74.5, zscore: 0.68 },
          US: { available: true, latest: 2.62, latest_date: '2026-12-08', latest_pe: 13.11, latest_bond_yield: 5.01, percentile: 9.6, zscore: -1.48 },
        },
      },
      {
        symbol: 'SPX.US', name: '标普500', market: 'US',
        combinations: {
          CN: { available: true, latest: 2.17, latest_date: '2026-09-01', latest_pe: 25.9, latest_bond_yield: 1.68, percentile: 94.1, zscore: 1.3 },
          US: { available: true, latest: -0.94, latest_date: '2026-09-01', latest_pe: 25.9, latest_bond_yield: 5.01, percentile: 8.8, zscore: -1.4 },
        },
      },
    ],
  })

  await mount(<IndexAnalysisPanel symbol="SPX.US" name="标普500" />, '/research/indices?market=US&symbol=SPX.US')

  expect(host.textContent).toContain('盈利收益率')
  expect(host.textContent).toContain('股债收益差')
  expect(host.textContent).toContain('恐贪轨迹')
  expect(host.textContent).toContain('指数分析总览')
  expect(host.textContent).toContain('信号分化')
  expect(host.querySelector('[aria-label="指数分析总览"]')).not.toBeNull()
  expect(host.textContent).toContain('数据来源与截止日')
  expect(host.querySelector('[aria-label="指数分析来源状态"]')).not.toBeNull()
  expect(host.textContent).toContain('情绪 × 估值联合象限')
  expect(host.textContent).toContain('低估偏恐惧')
  expect(host.querySelector('[aria-label="情绪与估值联合象限"]')).not.toBeNull()
  expect(host.textContent).toContain('历史区间分布')
  expect(host.textContent).toContain('近 20 日 +7.0')
  expect(host.textContent).toContain('估值截止 2026-09-01，行情截止 2026-12-07')
  expect(host.textContent).toContain('宽基股债收益差组合')
  expect(host.textContent).toContain('沪深300')
  expect(host.textContent).toContain('74.5%')
  expect(host.textContent).toContain('+0.68σ')
  const benchmarkSelect = host.querySelector<HTMLSelectElement>('[aria-label="ERP宽基指数"]')!
  const bondSelect = host.querySelector<HTMLSelectElement>('[aria-label="ERP国债基准"]')!
  await act(async () => {
    benchmarkSelect.value = 'SPX.US'
    benchmarkSelect.dispatchEvent(new Event('change', { bubbles: true }))
    bondSelect.value = 'US'
    bondSelect.dispatchEvent(new Event('change', { bubbles: true }))
  })
  expect(host.textContent).toContain('标普500 × 美债 10Y')
  expect(host.textContent).toContain('-0.94%')
})

it('opens an index detail from the full directory and returns without losing its filters', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol: '000300.SH', name: '沪深300', market: 'CN', asset_type: 'index', category: '宽基', compiler: '中证指数有限公司', day_change_pct: -1.333547, latest_date: '2026-12-04' }], total: 1 })
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({ levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] }, summary: '', series: {}, dates: [] })
  await mount(<Stocks />, '/research/stocks?tab=index&market=CN&category=宽基&q=沪深')
  expect(host.querySelector('[aria-label="标的详情"]')).toBeNull()
  expect(host.textContent).not.toContain('从目录选择标的查看历史、财务与来源。')
  const select = [...host.querySelectorAll('button')].find(button => button.textContent?.includes('沪深300'))!
  await act(async () => select.click())
  await vi.waitFor(() => expect(host.querySelector('[aria-label="标的详情"]')).not.toBeNull())
  const back = [...host.querySelectorAll('button')].find(button => button.textContent === '返回全目录')!
  await act(async () => back.click())
  expect(host.querySelector('[aria-label="标的详情"]')).toBeNull()
  expect((host.querySelector('[aria-label="搜索股票或指数"]') as HTMLInputElement).value).toBe('沪深')
  expect(getResearchContext()?.filters?.category).toBe('宽基')
})

it.each([
  { tab: 'index', market: 'CN', symbol: '000010.SH' },
  { tab: 'stock', market: 'US', symbol: 'AAPL.US' },
])('keeps the technical levels grouped across daily, weekly and monthly views for $symbol', async ({ tab, market, symbol }) => {
  const row = { symbol, date: '2026-12-04', open: 10, high: 12, low: 9, close: 11, volume: 100 }
  vi.mocked(api.pbcioObservations).mockResolvedValue({ symbol, dataset: 'daily', rows: [row], summary: {}, generation: 1 })
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({
    levels: {
      sr: [{ type: 'sr', label: '成交密集区', value: 12.4, side: 'resistance' }],
      pivot: [{ type: 'pivot', label: '支撑位 S1', value: 10.6, side: 'support', rank: 1 }],
      extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [],
    },
    summary: '旧技术摘要文本', dates: [row.date], series: {},
  })
  if (tab === 'index') {
    vi.mocked(api.pbcioCatalog).mockResolvedValue({
      items: [{ symbol, name: symbol === '000010.SH' ? '上证180' : symbol, market, asset_type: 'index', category: '宽基' }],
      total: 1,
    })
  }
  await mount(<Stocks />, `/research/stocks?tab=${tab}&market=${market}&symbol=${symbol}`)
  const detail = await vi.waitFor(() => host.querySelector('[aria-label="标的详情"]')!)
  for (const period of ['日线技术', '周线', '月线']) {
    await act(async () => [...detail.querySelectorAll('button')].find(button => button.textContent === period)!.click())
    await vi.waitFor(() => expect(detail.querySelector('[aria-label="关键价位明细"]')).not.toBeNull())
    const levels = detail.querySelector('[aria-label="关键价位明细"]')
    expect(levels?.textContent).toContain('成交密集区')
    expect(levels?.textContent).toContain('支撑位 S1')
    expect(detail.textContent).not.toContain('旧技术摘要文本')
    if (period !== '日线技术') expect(detail.textContent).toContain('日线价位参考')
  }
})

it('keeps a close-only index as a line on the aggregated views without presenting a technical summary as levels', async () => {
  const symbol = 'SAMPLE.HK'
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol, dataset: 'daily', rows: [
      { symbol, date: '2026-11-27', close: 97 },
      { symbol, date: '2026-11-30', close: 98 },
      { symbol, date: '2026-12-01', close: 99 },
      { symbol, date: '2026-12-04', close: 100 },
    ], summary: {}, generation: 1,
  })
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({
    levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] },
    summary: '该来源只提供收盘价', dates: [], series: {},
  })
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [{ symbol, name: '样本指数', market: 'HK', asset_type: 'index', category: '宽基' }],
    total: 1,
  })
  await mount(<Stocks />, `/research/stocks?tab=index&market=HK&symbol=${symbol}`)
  const detail = await vi.waitFor(() => host.querySelector('[aria-label="标的详情"]')!)
  for (const [period, count] of [['日线技术', 4], ['周线', 2], ['月线', 2]] as const) {
    await act(async () => [...detail.querySelectorAll('button')].find(button => button.textContent === period)!.click())
    await vi.waitFor(() => expect(detail.textContent).toContain('当前来源提供收盘序列'))
    expect(detail.textContent).toContain(`${count} 个有效周期`)
    expect(detail.querySelector('[aria-label="关键价位明细"]')).toBeNull()
  }
})

it('describes an empty index range with its symbol and dates instead of stock copy', async () => {
  const symbol = '000010.SH'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [{ symbol, name: '上证180', market: 'CN', asset_type: 'index', category: '宽基' }],
    total: 1,
  })
  vi.mocked(api.pbcioObservations).mockResolvedValue({ symbol, dataset: 'daily', rows: [], summary: {}, generation: 1 })
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({
    levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] },
    summary: '', dates: [], series: {},
  })

  await mount(<Stocks />, `/research/stocks?tab=stock&market=CN&symbol=${symbol}&start=2026-12-09&end=2026-12-09`)

  expect(host.textContent).toContain('2026-12-09 至 2026-12-09')
  expect(host.textContent).toContain(symbol)
  expect(host.textContent).not.toContain('尚无该区间的已发布日线')
})

it('keeps the source investment type independent from the fund category in queries and AI context', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [], total: 0, categories: ['指数型-股票'], investment_types: ['被动指数型', '增强指数型'] })
  await mount(<Funds />, '/research/funds?category=指数型-股票&invest_type=增强指数型')
  const select = host.querySelector('[aria-label="投资方式（源报）"]') as HTMLSelectElement
  expect(select.value).toBe('增强指数型')
  expect(api.pbcioCatalog).toHaveBeenCalledWith(expect.objectContaining({ category: '指数型-股票', invest_type: '增强指数型' }))
  expect(getResearchContext()?.filters?.invest_type).toBe('增强指数型')
  await act(async () => { select.value = '被动指数型'; select.dispatchEvent(new Event('change', { bubbles: true })) })
  expect(api.pbcioCatalog).toHaveBeenLastCalledWith(expect.objectContaining({ category: '指数型-股票', invest_type: '被动指数型' }))
  expect(getResearchContext()?.filters?.category).toBe('指数型-股票')
  expect(getResearchContext()?.filters?.invest_type).toBe('被动指数型')
})

it('uses the explicit catalog operation in a legacy fund profile', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol: '510300.SH', name: '样本ETF', market: 'CN', asset_type: 'fund', category: '指数型-股票', operation_type: 'ETF' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({ symbol: '510300.SH', dataset, source: 'tushare', rows: dataset === 'fund_profiles' ? [{ symbol: '510300.SH', name: '样本ETF', operation_type: '股票型' }] : [], summary: {}, generation: 1 }))
  await mount(<Funds />, '/research/funds?symbol=510300.SH')
  const terms = [...host.querySelectorAll('dt')]
  const operation = terms.find(term => term.textContent === '运作类型')!
  expect(operation.nextElementSibling?.textContent).toBe('ETF')
})

it.each([
  ['profile', 'fund_profiles', 'tushare', {}],
  ['managers', 'fund_managers', 'tushare', {}],
  ['assets', 'fund_assets', 'eastmoney', {}],
  ['holdings', 'fund_holdings', 'eastmoney', { period_end: '2026-03-31' }],
  ['nav', 'fund_nav', 'tushare', { start_date: '2026-01-01', end_date: '2026-06-30' }],
  ['dividends', 'fund_dividends', 'tushare', { start_date: '2026-01-01', end_date: '2026-06-30' }],
  ['filings', 'fund_filings', 'eastmoney', { start_date: '2026-01-01', end_date: '2026-06-30', category: 'manager' }],
] as const)('refreshes fund %s with its actual snapshot or observation scope', async (view, dataset, source, scope) => {
  vi.mocked(api.pbcioObservations).mockImplementation(async requested => ({ symbol: '000001.OF', dataset: requested,
    source: ['fund_holdings', 'fund_assets', 'fund_filings'].includes(requested) ? 'eastmoney' : 'tushare',
    generation: 1, summary: {}, rows: requested === 'fund_holdings' ? [{ symbol: '000001.OF', period_end: '2026-03-31' }] : [],
  }))
  const sync = vi.spyOn(api, 'pbcioSync').mockResolvedValue({ job: null } as unknown as Awaited<ReturnType<typeof api.pbcioSync>>)
  vi.spyOn(api, 'pbcioFundPerformance').mockResolvedValue({ series: [], basis: '样本', reason: '样本无净值' })
  await mount(<Funds />, `/research/funds?symbol=000001.OF&view=${view}&start=2026-01-01&end=2026-06-30&report_period=2026-03-31`)
  const refresh = [...host.querySelectorAll('button')].find(button => button.textContent === '同步当前资料')!
  await act(async () => refresh.click())
  expect(sync).toHaveBeenCalledExactlyOnceWith(source, dataset, { symbol: '000001.OF', ...scope }, 0)
})

it('shows the separate REIT issuer property and its classification coverage', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol: 'ONE.US', name: '样本公司', market: 'US', asset_type: 'stock', type: 'common', issuer_type: 'reit' }], total: 1, issuer_classification: { total: 2, profiles_available: 1, classification_available: 1, sec_reits: 1, name_reit_labels: 0 } })
  await mount(<Stocks />, '/research/stocks?tab=stock&market=US&security_type=reit')
  expect(host.textContent).toContain('普通股 · REIT')
  expect(host.textContent).toContain('SEC行业属性已取得 1 / 2')
})

it('shows official cash fund yields separately and uses the same source in the assistant and sync', async () => {
  const symbol = '000198.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [
    { symbol, name: '货币基金样本', market: 'CN', asset_type: 'fund', category: '货币市场型' },
  ], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'csrc_eid', generation: 1, summary: {},
    rows: dataset === 'fund_money_yield' ? [{
      symbol, date: '2026-12-07', income_per_10000: 0.4123, seven_day_annualized_yield: 0.01913,
      source_income_amount: 41.23, source_income_shares: 1000000,
      source_url: 'http://eid.csrc.gov.cn/fund/disclose/fund_detail.do?fundId=10',
    }] : [],
  }))
  vi.spyOn(api, 'pbcioFundPerformance').mockResolvedValue({ series: [], basis: '样本', reason: '样本无净值' })
  const sync = vi.spyOn(api, 'pbcioSync').mockResolvedValue({ job: null } as unknown as Awaited<ReturnType<typeof api.pbcioSync>>)
  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav&start=2026-12-01&end=2026-12-07`)
  const section = host.querySelector('[aria-label="货币基金收益"]')!
  expect(section?.textContent).toContain('0.4123')
  expect(section?.textContent).toContain('1.913')
  expect(section?.textContent).toContain('折算每万份收益')
  expect(section?.textContent).toContain('41.23／1,000,000份')
  expect(section?.textContent).toContain('未披露')
  expect(section.querySelector('a[href*="fund_detail.do"]')).not.toBeNull()
  expect(host.textContent).not.toContain('比较参考指数')
  expect(getResearchContext()?.dataset).toBe('fund_money_yield')
  const refresh = [...host.querySelectorAll('button')].find(button => button.textContent === '同步当前资料')!
  await act(async () => refresh.click())
  expect(sync).toHaveBeenCalledExactlyOnceWith('csrc_eid', 'fund_money_yield',
    { symbol, start_date: '2026-12-01', end_date: '2026-12-07' }, 0)
})

it('requires a disclosed share class before charting a shared trading code', async () => {
  const symbol = '370010.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [
    { symbol, name: '同码货币基金样本', market: 'CN', asset_type: 'fund', category: '货币型' },
  ], total: 1 })
  vi.spyOn(api, 'pbcioFundPerformance').mockResolvedValue({ series: [], basis: '样本', reason: '样本无净值' })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'csrc_eid', generation: 1, summary: {},
    rows: dataset === 'fund_money_yield' ? [
      { symbol, date: '2026-12-07', source_share_class: 'A', source_share_name: '样本A', income_per_10000: 0.4123, seven_day_annualized_yield: 0.01913 },
      { symbol, date: '2026-12-07', source_share_class: 'B', source_share_name: '样本B', income_per_10000: 0.5279, seven_day_annualized_yield: 0.02021 },
    ] : [],
  }))
  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav`)
  const section = host.querySelector('[aria-label="货币基金收益"]')!
  expect(section.textContent).toContain('请选择要查看收益的披露份额')
  expect(section.querySelector('tbody')).toBeNull()
  const chooser = section.querySelector('select')!
  await act(async () => {
    chooser.value = 'B'
    chooser.dispatchEvent(new Event('change', { bubbles: true }))
  })
  expect(section.querySelector('tbody')?.textContent).toContain('0.5279')
  expect(section.querySelector('tbody')?.textContent).not.toContain('0.4123')
  expect(getResearchContext()?.filters?.source_share_class).toBe('B')
})

it('builds fund conclusion, source coverage, and same-source AI sections', async () => {
  const symbol = '000001.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '基金结构样本', market: 'CN', asset_type: 'fund', category: '债券型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'csrc_eid', generation: 17,
    summary: {},
    rows: dataset === 'fund_profiles' ? [{
      symbol, name: '基金结构样本', fund_type: '债券型', announcement_date: '2026-12-01', frequency: 'daily',
    }] : [],
  }))
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{
      name: 'csrc_eid', display_name: '证监会基金电子披露', datasets: ['fund_profiles'], config_fields: [], config: {},
      enabled: true, configured: true, issues: [{ status: 'open', symbol, message: '档案公告仍待核对' }],
    }],
    routes: {}, schedules: [], generation: 4,
  })
  vi.mocked(api.pbcioCoverage).mockResolvedValue({
    datasets: [{ dataset: 'fund_profiles', source: 'csrc_eid', entities: 1, rows: 12, first_date: '2026-01-01', last_date: '2026-12-01', oldest_entity_date: '2026-01-01', updated_at: '2026-12-01' }],
    generation: 4,
  })

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=profile`)

  const conclusion = host.querySelector('[aria-label="当前结论"]')!
  const coverage = host.querySelector('[aria-label="来源与覆盖"]')!
  const ai = host.querySelector('[aria-label="页面 AI"]')!
  expect(conclusion.textContent).toContain('基金结构样本')
  expect(coverage.textContent).toContain('证监会基金电子披露')
  expect(coverage.textContent).toContain('2026-12-01')
  expect(coverage.textContent).toContain('日频')
  expect(coverage.textContent).toContain('17')
  expect(coverage.textContent).toContain('档案公告仍待核对')
  const prompts = [...ai.querySelectorAll('button[data-prompt]')].map(button => button.getAttribute('data-prompt')!)
  expect(prompts.length).toBeGreaterThanOrEqual(2)
  expect(prompts.length).toBeLessThanOrEqual(4)
  expect(prompts.every(prompt => prompt.includes('只用当前页面同源数据'))).toBe(true)
  const sourceQuestion = [...ai.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '当前来源与缺口')!
  expect(sourceQuestion.getAttribute('data-prompt')).toContain('已登记问题')
  expect(getResearchContext()).toMatchObject({ page_id: 'asset.fund.research', action_ids: [] })
  expect([...host.querySelectorAll('button')].some(button => button.textContent === '同步当前资料')).toBe(true)
})

it('shows an empty fund NAV conclusion with a sync entry instead of a zero change', async () => {
  const symbol = '000002.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '空净值基金', market: 'CN', asset_type: 'fund', category: '混合型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'tushare', generation: 1, summary: {}, rows: [],
  }))
  vi.spyOn(api, 'pbcioFundPerformance').mockResolvedValue({ series: [], basis: '样本', reason: '该区间没有共同有效观察日' })

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav&start=2026-01-01&end=2026-01-02`)

  const conclusion = host.querySelector('[aria-label="当前结论"]')!
  expect(conclusion.textContent).toContain('该区间没有共同有效观察日')
  expect(conclusion.textContent).not.toMatch(/区间变化\s*0(?:\.0+)?%/)
  expect(conclusion.textContent).not.toContain('0.00%')
  expect([...conclusion.querySelectorAll('button')].some(button => button.textContent === '同步当前资料')).toBe(true)
})

it('requires a disclosed share class in the fund NAV conclusion and AI question', async () => {
  const symbol = '370010.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '同码基金', market: 'CN', asset_type: 'fund', category: '货币型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'csrc_eid', generation: 1, summary: {},
    rows: dataset === 'fund_money_yield' ? [
      { date: '2026-12-07', source_share_class: 'A', source_share_name: '样本A', income_per_10000: 0.4123, seven_day_annualized_yield: 0.01913 },
      { date: '2026-12-07', source_share_class: 'B', source_share_name: '样本B', income_per_10000: 0.5279, seven_day_annualized_yield: 0.02021 },
    ] : [],
  }))
  vi.spyOn(api, 'pbcioFundPerformance').mockResolvedValue({ series: [], basis: '样本', reason: '样本无净值' })

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav`)

  const conclusion = host.querySelector('[aria-label="当前结论"]')!
  const question = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '净值区间如何变化') as HTMLButtonElement
  expect(conclusion.textContent).toContain('请选择披露份额')
  expect(question.disabled).toBe(true)
  expect(question.getAttribute('data-prompt')).toContain('份额类别 未选择')
  expect(question.getAttribute('data-prompt')).toContain('复权')
  expect(host.textContent).not.toContain('0.5279')

  const chooser = host.querySelector<HTMLSelectElement>('[aria-label="货币基金收益"] select')!
  await act(async () => {
    chooser.value = 'B'
    chooser.dispatchEvent(new Event('change', { bubbles: true }))
  })

  expect(conclusion.textContent).toContain('样本B')
  expect(question.disabled).toBe(false)
  expect(question.getAttribute('data-prompt')).toContain('份额类别 样本B')
  expect(host.querySelector('[aria-label="货币基金收益"]')?.textContent).toContain('0.5279')
})

it('disables fund AI until the current object and filters are republished', async () => {
  const symbol = '000009.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '上下文基金', market: 'CN', asset_type: 'fund', category: '混合型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'tushare', generation: 1, summary: {},
    rows: dataset === 'fund_nav' ? [
      { date: '2026-12-01', unit_nav: 1.1 },
      { date: '2026-12-08', unit_nav: 1.2 },
    ] : [],
  }))
  vi.spyOn(api, 'pbcioFundPerformance').mockResolvedValue({ series: [], basis: '共同有效日', reason: '' })

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav&start=2026-12-01&end=2026-12-08`)

  const ready = getResearchContext()!
  const question = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '净值区间如何变化') as HTMLButtonElement
  expect(question.disabled).toBe(false)

  await act(async () => setResearchContext({ ...ready, start_date: '2026-01-01' }))
  expect(question.disabled).toBe(true)
  expect(question.title).toContain('上下文')

  await act(async () => setResearchContext(ready))
  expect(question.disabled).toBe(false)
})

it('gates only the reference-index question while the comparison query is loading', async () => {
  const symbol = '000010.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '加载比较基金', market: 'CN', asset_type: 'fund', category: '混合型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'tushare', generation: 1, summary: {},
    rows: dataset === 'fund_nav' ? [
      { date: '2026-12-01', unit_nav: 1.1 },
      { date: '2026-12-08', unit_nav: 1.2 },
    ] : [],
  }))
  let resolvePerformance: (value: Awaited<ReturnType<typeof api.pbcioFundPerformance>>) => void = () => {}
  vi.spyOn(api, 'pbcioFundPerformance').mockImplementation(() => new Promise(resolve => { resolvePerformance = resolve }))

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav&start=2026-12-01&end=2026-12-08`)

  const range = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '净值区间如何变化') as HTMLButtonElement
  const benchmark = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '与参考指数如何比较') as HTMLButtonElement
  expect(range.disabled).toBe(false)
  expect(benchmark.disabled).toBe(true)
  expect(benchmark.title).toContain('参考指数比较仍在读取')

  await act(async () => resolvePerformance({ series: [{ symbol, points: [{ date: '2026-12-01', value: 1.1 }, { date: '2026-12-08', value: 1.2 }] }, { symbol: '000300.SH', points: [{ date: '2026-12-01', value: 100 }, { date: '2026-12-08', value: 101 }] }], basis: '共同有效日', reason: '' }))
  await vi.waitFor(() => expect(benchmark.disabled).toBe(false))
})

it('gates and retries only a failed reference-index comparison query', async () => {
  const symbol = '000011.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '失败比较基金', market: 'CN', asset_type: 'fund', category: '混合型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'tushare', generation: 1, summary: {},
    rows: dataset === 'fund_nav' ? [
      { date: '2026-12-01', unit_nav: 1.1 },
      { date: '2026-12-08', unit_nav: 1.2 },
    ] : [],
  }))
  vi.spyOn(api, 'pbcioFundPerformance').mockRejectedValueOnce(new Error('comparison unavailable'))

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav&start=2026-12-01&end=2026-12-08`)

  const range = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '净值区间如何变化') as HTMLButtonElement
  const benchmark = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '与参考指数如何比较') as HTMLButtonElement
  expect(range.disabled).toBe(false)
  expect(benchmark.disabled).toBe(true)
  expect(benchmark.title).toContain('参考指数比较查询失败')

  vi.spyOn(api, 'pbcioFundPerformance').mockResolvedValue({ series: [{ symbol, points: [{ date: '2026-12-01', value: 1.1 }, { date: '2026-12-08', value: 1.2 }] }, { symbol: '000300.SH', points: [{ date: '2026-12-01', value: 100 }, { date: '2026-12-08', value: 101 }] }], basis: '共同有效日', reason: '' })
  const retry = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '重试参考指数比较')!
  await act(async () => retry.click())
  await vi.waitFor(() => expect(benchmark.disabled).toBe(false))
})

it('disables the reference-index question for a money-market yield view', async () => {
  const symbol = '000014.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '收益口径基金', market: 'CN', asset_type: 'fund', category: '货币市场型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'csrc_eid', generation: 1, summary: {},
    rows: dataset === 'fund_money_yield' ? [
      { date: '2026-12-07', source_share_class: 'A', source_share_name: '样本A', income_per_10000: 0.41, seven_day_annualized_yield: 0.019 },
    ] : [],
  }))
  vi.spyOn(api, 'pbcioFundPerformance').mockResolvedValue({ series: [], basis: '样本', reason: '样本无净值' })

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav&start=2026-12-01&end=2026-12-07`)

  const benchmark = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '与参考指数如何比较') as HTMLButtonElement
  const range = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '净值区间如何变化') as HTMLButtonElement
  expect(benchmark.disabled).toBe(true)
  expect(benchmark.title).toContain('收益口径没有可比较的净值证据')
  expect(range.disabled).toBe(false)
})

it('disables the reference-index question when comparison returns an empty reason', async () => {
  const symbol = '000015.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '空比较基金', market: 'CN', asset_type: 'fund', category: '混合型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'tushare', generation: 1, summary: {},
    rows: dataset === 'fund_nav' ? [
      { date: '2026-12-01', unit_nav: 1.1 },
      { date: '2026-12-08', unit_nav: 1.2 },
    ] : [],
  }))
  vi.spyOn(api, 'pbcioFundPerformance').mockResolvedValue({ series: [], basis: '共同有效日', reason: '该区间没有共同有效观察日' })

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav&start=2026-12-01&end=2026-12-08`)

  const benchmark = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '与参考指数如何比较') as HTMLButtonElement
  const range = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '净值区间如何变化') as HTMLButtonElement
  expect(benchmark.disabled).toBe(true)
  expect(benchmark.title).toContain('该区间没有共同有效观察日')
  expect(range.disabled).toBe(false)
})

it('clears a stale comparison error when leaving the NAV view', async () => {
  const symbol = '000016.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '切换视图基金', market: 'CN', asset_type: 'fund', category: '混合型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'tushare', generation: 1, summary: {},
    rows: dataset === 'fund_nav' ? [
      { date: '2026-12-01', unit_nav: 1.1 },
      { date: '2026-12-08', unit_nav: 1.2 },
    ] : dataset === 'fund_profiles' ? [{ symbol, name: '切换视图基金', announcement_date: '2026-12-01' }] : [],
  }))
  vi.spyOn(api, 'pbcioFundPerformance').mockRejectedValueOnce(new Error('comparison unavailable'))

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav&start=2026-12-01&end=2026-12-08`)
  expect([...host.querySelectorAll('button')].some(button => button.textContent === '重试参考指数比较')).toBe(true)

  const profileTab = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '基金档案')!
  await act(async () => profileTab.click())

  expect(host.textContent).not.toContain('参考指数比较查询失败')
  expect([...host.querySelectorAll('button')].some(button => button.textContent === '重试参考指数比较')).toBe(false)
})

it('does not attribute another source coverage row to the active fund source', async () => {
  const symbol = '000012.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '覆盖错配基金', market: 'CN', asset_type: 'fund', category: '债券型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'tushare', generation: 5,
    summary: {},
    rows: dataset === 'fund_profiles' ? [{ symbol, name: '覆盖错配基金', announcement_date: '2026-12-01' }] : [],
  }))
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'tushare', display_name: 'Tushare', datasets: ['fund_profiles'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })
  vi.mocked(api.pbcioCoverage).mockResolvedValue({
    datasets: [{ dataset: 'fund_profiles', source: 'eastmoney', entities: 9, rows: 999, first_date: '2020-01-01', last_date: '2020-12-31', oldest_entity_date: '2020-01-01', updated_at: '2020-12-31' }],
    generation: 1,
  })

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=profile`)

  const coverage = host.querySelector('[aria-label="来源与覆盖"]')!
  expect(coverage.textContent).toContain('Tushare')
  expect(coverage.textContent).toContain('当前已发布覆盖未返回')
  expect(coverage.textContent).not.toContain('999')
  expect(coverage.textContent).not.toContain('eastmoney')
})

it('shows a positive NAV registration conflict count and omits the zero case', async () => {
  const symbol = '000013.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '登记冲突基金', market: 'CN', asset_type: 'fund', category: '混合型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'tushare', generation: 1,
    summary: dataset === 'fund_nav' ? { nav_registration_conflicts: 2 } : {},
    rows: dataset === 'fund_nav' ? [{ date: '2026-12-08', unit_nav: 1.2 }] : [],
  }))
  vi.spyOn(api, 'pbcioFundPerformance').mockResolvedValue({ series: [], basis: '共同有效日', reason: '' })

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav&start=2026-12-01&end=2026-12-08`)
  expect(host.textContent).toContain('2 个估值日的登记净值有差异')

  await act(async () => root.unmount())
  host.remove()
  setResearchContext(null)
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client.clear()
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'tushare', generation: 1,
    summary: dataset === 'fund_nav' ? { nav_registration_conflicts: 0 } : {},
    rows: dataset === 'fund_nav' ? [{ date: '2026-12-08', unit_nav: 1.2 }] : [],
  }))
  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav&start=2026-12-01&end=2026-12-08`)
  expect(host.textContent).not.toContain('个估值日的登记净值有差异')
})

it('keeps manager identity separate in the fund page AI prompt', async () => {
  const symbol = '000003.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '经理基金', market: 'CN', asset_type: 'fund', category: '混合型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'csrc_eid', generation: 1,
    summary: dataset === 'fund_managers' ? { as_of: '2026-12-08' } : {},
    rows: dataset === 'fund_managers' ? [{ name: '现任甲', begin_date: '2025-01-01', appointment_state: 'current' }] : [],
  }))

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=managers`)

  const question = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '现任经理是谁') as HTMLButtonElement
  expect(question.disabled).toBe(false)
  expect(question.getAttribute('data-prompt')).toContain('观察日 2026-12-08')
  expect(question.getAttribute('data-prompt')).toContain('不把不同公司的同名经理合并')
  const prompts = [...host.querySelectorAll('[aria-label="页面 AI"] button[data-prompt]')]
  expect(prompts.length).toBeGreaterThanOrEqual(2)
  expect(prompts.length).toBeLessThanOrEqual(4)
})

it('retries a failed fund view query without clearing the other published modules', async () => {
  const symbol = '000008.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '恢复查询基金', market: 'CN', asset_type: 'fund', category: '混合型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => {
    if (dataset === 'fund_managers') throw new Error('manager query unavailable')
    return { symbol, dataset, source: 'tushare', generation: 1, summary: {}, rows: [] }
  })

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=managers`)

  const conclusion = host.querySelector('[aria-label="当前结论"]')!
  expect(conclusion.textContent).toContain('基金经理查询')
  const retry = [...conclusion.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '重试基金经理')!
  expect([...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')].every(button => button.disabled)).toBe(true)

  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'csrc_eid', generation: 2,
    summary: dataset === 'fund_managers' ? { as_of: '2026-12-08' } : {},
    rows: dataset === 'fund_managers' ? [{ name: '恢复后经理', begin_date: '2026-01-01', appointment_state: 'current' }] : [],
  }))
  await act(async () => retry.click())

  await vi.waitFor(() => expect(host.textContent).toContain('恢复后经理'))
  expect(host.querySelector('[aria-label="当前结论"]')?.textContent).not.toContain('基金经理查询')
  expect(host.textContent).toContain('恢复查询基金')
  expect([...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')].every(button => !button.disabled)).toBe(true)
})

it('keeps the fund NAV benchmark question on shared days without claiming a formal benchmark', async () => {
  const symbol = '000007.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '比较基金', market: 'CN', asset_type: 'fund', category: '混合型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'tushare', generation: 6,
    summary: {},
    rows: dataset === 'fund_nav' ? [
      { date: '2026-12-01', unit_nav: 1.10 },
      { date: '2026-12-08', unit_nav: 1.15 },
    ] : [],
  }))
  vi.spyOn(api, 'pbcioFundPerformance').mockResolvedValue({ series: [{ symbol, points: [{ date: '2026-12-01', value: 1.1 }, { date: '2026-12-08', value: 1.15 }] }, { symbol: '000300.SH', points: [{ date: '2026-12-01', value: 100 }, { date: '2026-12-08', value: 101 }] }], basis: '共同有效日', reason: '' })

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=nav&benchmark=000300.SH&start=2026-12-01&end=2026-12-08`)

  const question = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '与参考指数如何比较') as HTMLButtonElement
  expect(question.disabled).toBe(false)
  expect(question.getAttribute('data-prompt')).toContain('份额类别 未披露份额类别')
  expect(question.getAttribute('data-prompt')).toContain('参考指数不是产品正式业绩基准')
  expect(question.getAttribute('data-prompt')).toContain('分红与复权因子未匹配时不下超额结论')
  expect(host.querySelector('[aria-label="当前结论"]')?.textContent).toContain('参考指数不是产品正式业绩基准')
})

it('states both holding weight denominators and avoids inferring announcement timing', async () => {
  const symbol = '000004.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '持仓基金', market: 'CN', asset_type: 'fund', category: '股票型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'eastmoney', generation: 2,
    summary: dataset === 'fund_holdings' ? { by_period: { '2026-09-30': { count: 1, nav_weight_sum: 0.2, stock_assets_weight_sum: 0.2 } } } : {},
    rows: dataset === 'fund_holdings' ? [{ period_end: '2026-09-30', holding_name: '样本证券', weight_nav_ratio: 0.2 }] : [],
  }))

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=holdings&report_period=2026-09-30`)

  const question = [...host.querySelectorAll('[aria-label="页面 AI"] button')].find(button => button.textContent === '最近披露持仓是什么') as HTMLButtonElement
  expect(question.disabled).toBe(false)
  expect(question.getAttribute('data-prompt')).toContain('权重分母（占净值或占股票资产）')
  expect(question.getAttribute('data-prompt')).toContain('不推断公告时点')
})

it('keeps fund results when source status fails and retries that module independently', async () => {
  const symbol = '000005.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '局部失败基金', market: 'CN', asset_type: 'fund', category: '股票型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'eastmoney', generation: 3,
    summary: dataset === 'fund_holdings' ? { by_period: { '2026-09-30': { count: 1 } } } : {},
    rows: dataset === 'fund_holdings' ? [{ period_end: '2026-09-30', holding_name: '仍可见证券', weight_stock_assets_ratio: 0.2 }] : [],
  }))
  vi.mocked(api.pbcioSources).mockRejectedValueOnce(new Error('source status unavailable'))

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=holdings&report_period=2026-09-30`)

  expect(host.textContent).toContain('仍可见证券')
  expect(host.querySelector('[aria-label="来源与覆盖"]')?.textContent).toContain('来源状态')
  const retry = [...host.querySelectorAll('button')].find(button => button.textContent === '重试来源状态')!
  expect([...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')].every(button => button.disabled)).toBe(true)

  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'eastmoney', display_name: '东方财富', datasets: ['fund_holdings'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })
  await act(async () => retry.click())
  await vi.waitFor(() => expect(host.querySelector('[aria-label="来源与覆盖"]')?.textContent).toContain('东方财富'))
  expect(host.textContent).toContain('仍可见证券')
  expect([...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')].every(button => !button.disabled)).toBe(true)
})

it('shows fund AI previews without a model and keeps them disabled with a configuration entry', async () => {
  assistantClient.status = { configured: false, provider: '', model: '', supports_tools: false }
  const symbol = '000006.OF'
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol, name: '无模型基金', market: 'CN', asset_type: 'fund', category: '债券型' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol, dataset, source: 'tushare', generation: 1, summary: {},
    rows: dataset === 'fund_profiles' ? [{ symbol, name: '无模型基金', announcement_date: '2026-12-01' }] : [],
  }))

  await mount(<Funds />, `/research/funds?symbol=${symbol}&view=profile`)

  const ai = host.querySelector('[aria-label="页面 AI"]')!
  const questions = [...ai.querySelectorAll<HTMLButtonElement>('button[data-prompt]')]
  expect(questions.length).toBeGreaterThanOrEqual(2)
  expect(questions.every(button => button.disabled)).toBe(true)
  expect(ai.textContent).toContain('配置模型后可运行下方问题')
  expect(ai.querySelector('a[href="/settings?tab=ai"]')).not.toBeNull()
})

it('resolves the legacy policy-bond code and keeps spread benchmarks in the same compiler', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [
    { symbol: 'CFETS_CDB.CN', name: 'CFETS 国开债', type: 'yield', source: 'chinamoney', currency: 'CNY', market: 'CN', asset_type: 'series' },
    { symbol: 'CFETS_CGB.CN', name: 'CFETS 国债', type: 'yield', source: 'chinamoney', currency: 'CNY', market: 'CN', asset_type: 'series' },
    { symbol: 'DGS10', name: '美国十年时序', type: 'yield', source: 'fred', currency: 'USD', market: 'US', asset_type: 'series' },
  ], total: 3 })
  vi.spyOn(api, 'pbcioSpread').mockResolvedValue({ rows: [] })
  await mount(<Assets />, '/research/bonds?tab=spread&symbol=CDB.CN')
  expect(api.pbcioObservations).toHaveBeenCalledWith('yield_curve', expect.objectContaining({ symbol: 'CFETS_CDB.CN' }))
  const curve = [...host.querySelectorAll('select')].find(select => select.getAttribute('aria-label') === '研究曲线')!
  expect([...curve.options].map(option => option.value)).toContain('CFETS_CDB.CN')
  expect([...curve.options].map(option => option.value)).not.toContain('DGS10')
  await act(async () => { curve.value = 'CFETS_CDB.CN'; curve.dispatchEvent(new Event('change', { bubbles: true })) })
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(api.pbcioSpread).toHaveBeenLastCalledWith(expect.objectContaining({ credit_symbol: 'CFETS_CDB.CN', benchmark_symbol: 'CFETS_CGB.CN' }))
})

it('links a confirmed listed NAV registration to the same disclosed share', async () => {
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol: '160001.SZ', dataset, source: 'csrc_eid', generation: 1,
    summary: dataset === 'fund_nav' ? { nav_registration_dates: 1 } : {},
    rows: dataset === 'fund_nav' ? [{
      date: '2026-12-04', symbol: '160001.SZ', unit_nav: 1.2, nav_canonical_symbol: '160001.OF',
      nav_registration_evidence: { evidence_url: 'https://example.com/registration' },
    }] : [],
  }))
  await mount(<Funds />, '/research/funds?symbol=160001.SZ&view=nav')
  expect(host.textContent).toContain('160001.SZ 与 160001.OF 共用已核验的份额净值')
  expect(host.querySelector('a[href="https://example.com/registration"]')?.textContent).toBe('登记核验证据')
  expect(host.querySelector('a[href="/research/sources?source=csrc_eid&dataset=fund_nav&symbol=160001.SZ"]')?.textContent).toBe('管理净值来源')
  expect(getResearchContext()).toMatchObject({ symbol: '160001.SZ', dataset: 'fund_nav' })
})

it('offers the published CDB benchmark alongside ChinaBond credit alone', async () => {
  const spread = vi.spyOn(api, 'pbcioSpread').mockResolvedValue({ rows: [] })
  await mount(<Assets />, '/research/bonds?tab=spread&credit=MTN_AAA.CN&benchmark=CGB.CN')
  const base = [...host.querySelectorAll('select')].find(element => element.closest('label')?.textContent?.startsWith('基准'))!
  const choices = [...base.options].map(option => option.value)
  expect(choices).toContain('CHINABOND_CDB.CN')
  expect(choices).not.toContain('CFETS_CDB.CN')
  await act(async () => { base.value = 'CHINABOND_CDB.CN'; base.dispatchEvent(new Event('change', { bubbles: true })) })
  expect(spread).toHaveBeenLastCalledWith(expect.objectContaining({ credit_symbol: 'MTN_AAA.CN', benchmark_symbol: 'CHINABOND_CDB.CN' }))
  expect(getResearchContext()).toMatchObject({ filters: { benchmark_symbol: 'CHINABOND_CDB.CN' } })
})

it('shows a single fund holdings report and carries its selected period to the assistant', async () => {
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({ symbol: '000001.OF', dataset, source: 'eastmoney', generation: 1, summary: dataset === 'fund_holdings' ? { by_period: { '2026-06-30': { count: 2, nav_weight_sum: .35 } } } : {}, rows: dataset === 'fund_holdings' ? [
    { period_end: '2026-03-31', holding_name: '旧期持仓', holding_code: 'OLD', weight_nav_ratio: .9 },
    { period_end: '2026-06-30', holding_name: '最新持仓甲', holding_code: 'NEW1', weight_nav_ratio: .2 },
    { period_end: '2026-06-30', holding_name: '最新持仓乙', holding_code: 'NEW2', weight_nav_ratio: .15 },
  ] : [] }))
  await mount(<Funds />, '/research/funds?symbol=000001.OF&view=holdings')
  expect(host.textContent).toContain('最新持仓甲')
  expect(host.textContent).not.toContain('旧期持仓')
  expect(host.textContent).toContain('35.00%')
  expect(getResearchContext()?.report_period).toBe('2026-06-30')
  const period = host.querySelector('[aria-label="披露报告期"]') as HTMLSelectElement
  await act(async () => { period.value = '2026-03-31'; period.dispatchEvent(new Event('change', { bubbles: true })) })
  expect(host.textContent).toContain('旧期持仓')
  expect(host.textContent).not.toContain('最新持仓甲')
  expect(getResearchContext()?.report_period).toBe('2026-03-31')
})

it('shows the registered source issue inside asset research', async () => {
  vi.mocked(api.pbcioSources).mockResolvedValue({ sources: [{ name: 'fred', display_name: 'FRED', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true, issues: [{ symbol: 'DEXCHUS', status: 'open', message: '三日已公布数据尚未同步' }] }], routes: {}, schedules: [], generation: 1 })
  vi.mocked(api.pbcioObservations).mockResolvedValue({ symbol: 'DEXCHUS', dataset: 'series', source: 'fred', rows: [{ date: '2026-11-23', value: 7, frequency: 'daily', unit: 'CNY/USD' }], summary: {}, generation: 1 })
  await mount(<Assets />, '/research/fx?symbol=DEXCHUS')
  expect(host.textContent).toContain('三日已公布数据尚未同步')
})

it('renders the FX conclusion, coverage, and three same-source questions', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DEXCHUS', dataset: 'series', source: 'fred', generation: 8,
    summary: { count: 2, start_date: '2026-12-01', end_date: '2026-12-08', last: 7.1, change_ratio: 0.014 },
    rows: [
      { date: '2026-12-01', value: 7, frequency: 'daily', unit: 'CNY/USD', source: 'fred' },
      { date: '2026-12-08', value: 7.1, frequency: 'daily', unit: 'CNY/USD', source: 'fred' },
    ],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'fred', display_name: 'FRED', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 3,
  })

  await mount(<Assets />, '/research/fx?symbol=DEXCHUS&start=2026-12-01&end=2026-12-08')

  expect(host.textContent).toContain('当前可研究序列 4 条')
  const conclusion = host.querySelector('[aria-label="当前结论"]')!
  const coverage = host.querySelector('[aria-label="来源与覆盖"]')!
  const ai = host.querySelector('[aria-label="页面 AI"]')!
  expect(conclusion.textContent).toContain('纽约时点')
  expect(conclusion.textContent).not.toContain('在岸即期')
  expect(conclusion.textContent).toContain('每美元兑人民币')
  expect(conclusion.textContent).toContain('日频')
  expect(conclusion.textContent).toContain('2026-12-08')
  expect(conclusion.textContent).toContain('FRED')
  expect(coverage.textContent).toContain('FRED')
  expect(coverage.textContent).toContain('日频')
  expect(coverage.textContent).toContain('8')
  const questions = [...ai.querySelectorAll<HTMLButtonElement>('button[data-prompt]')]
  expect(questions).toHaveLength(3)
  const prompts = questions.map(button => button.getAttribute('data-prompt')!)
  expect(prompts[0]).toContain('周频数据不按日解释')
  expect(prompts[0]).toContain('单位、频率、最新观察日和来源')
  expect(prompts[1]).toContain('不同频率不做日频对齐、不填补空档')
  expect(prompts[1]).toContain('各自最新观察日与来源')
  expect(prompts[2]).toContain('只用当前页面同源数据，不调用其他资产页面')
  expect(getResearchContext()).toMatchObject({ page_id: 'asset.fx.research', action_ids: [] })
})

it('gates FQ2 until two series are selected and the comparison actually runs', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DEXCHUS', dataset: 'series', source: 'fred', generation: 2,
    summary: { count: 1, start_date: '2026-12-08', end_date: '2026-12-08', last: 7.1, change_ratio: 0 },
    rows: [{ date: '2026-12-08', value: 7.1, frequency: 'daily', unit: 'CNY/USD', source: 'fred' }],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'fred', display_name: 'FRED', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })
  vi.spyOn(api, 'pbcioCompare').mockResolvedValue({
    series: [
      { symbol: 'DEXCHUS', points: [{ date: '2026-12-08', value: 7.1 }] },
      { symbol: 'CFETS_USDCNY.CN', points: [{ date: '2026-12-08', value: 7.05 }] },
    ],
  })

  await mount(<Assets />, '/research/fx?symbol=DEXCHUS&start=2026-12-01&end=2026-12-08')

  const fq2 = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')].find(button => button.textContent === '共同日期比较')!
  expect(fq2.disabled).toBe(true)
  expect(fq2.title).toContain('至少两个序列')
  expect(fq2.getAttribute('data-prompt')).toContain('请先选择至少两个序列')
  expect(fq2.getAttribute('data-prompt')).not.toContain('仅使用已加入比较的序列')

  const add = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '加入比较')!
  await act(async () => add.click())
  const seriesSelect = [...host.querySelectorAll<HTMLSelectElement>('select')].find(select => [...select.options].some(option => option.value === 'DEXCHUS'))!
  await act(async () => {
    seriesSelect.value = 'CFETS_USDCNY.CN'
    seriesSelect.dispatchEvent(new Event('change', { bubbles: true }))
  })
  const addSecond = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '加入比较')!
  await act(async () => addSecond.click())
  const compare = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '比较共同观察区间')!
  await act(async () => compare.click())

  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  await vi.waitFor(() => expect(fq2.disabled).toBe(false))
  expect(fq2.getAttribute('data-prompt')).toContain('仅使用已加入比较的序列')
  expect(fq2.getAttribute('data-prompt')).toContain('不同频率不做日频对齐、不填补空档')
  expect(host.querySelector('[aria-label="共同日期比较"]')?.textContent).toContain('真实图表组件占位')

  const endInput = host.querySelector<HTMLInputElement>('[aria-label="截止日期"]')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(endInput, '2026-12-09')
    endInput.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await vi.waitFor(() => expect(getResearchContext()?.end_date).toBe('2026-12-09'))
  await vi.waitFor(() => {
    const questionsAfterDate = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')]
    expect(questionsAfterDate.find(button => button.textContent === '当前序列如何变化')?.disabled).toBe(false)
  })
  const fq2AfterDate = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')].find(button => button.textContent === '共同日期比较')!
  expect(fq2AfterDate.disabled).toBe(true)
  expect(fq2AfterDate.title).toContain('区间或数据版本已变化')
  expect(host.querySelector('[aria-label="共同日期比较"]')?.textContent).not.toContain('真实图表组件占位')
})

it('keeps FQ1 and FQ3 available while the comparison query is loading', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DEXCHUS', dataset: 'series', source: 'fred', generation: 5,
    summary: { count: 1, start_date: '2026-12-08', end_date: '2026-12-08', last: 7.1, change_ratio: 0 },
    rows: [{ date: '2026-12-08', value: 7.1, frequency: 'daily', unit: 'CNY/USD', source: 'fred' }],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'fred', display_name: 'FRED', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })
  let resolveComparison: (value: Awaited<ReturnType<typeof api.pbcioCompare>>) => void = () => {}
  vi.spyOn(api, 'pbcioCompare').mockImplementation(() => new Promise(resolve => { resolveComparison = resolve }))

  await mount(<Assets />, '/research/fx?symbol=DEXCHUS&start=2026-12-01&end=2026-12-08')
  const add = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '加入比较')!
  await act(async () => add.click())
  const seriesSelect = [...host.querySelectorAll<HTMLSelectElement>('select')].find(select => [...select.options].some(option => option.value === 'DEXCHUS'))!
  await act(async () => {
    seriesSelect.value = 'CFETS_USDCNY.CN'
    seriesSelect.dispatchEvent(new Event('change', { bubbles: true }))
  })
  const addSecond = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '加入比较')!
  await act(async () => addSecond.click())
  const compare = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '比较共同观察区间')!
  await act(async () => compare.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))

  const questions = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')]
  expect(questions.find(button => button.textContent === '共同日期比较')?.disabled).toBe(true)
  expect(questions.find(button => button.textContent === '共同日期比较')?.title).toContain('正在进行')
  expect(questions.find(button => button.textContent === '当前序列如何变化')?.disabled).toBe(false)
  expect(questions.find(button => button.textContent === '当前来源与缺口')?.disabled).toBe(false)

  await act(async () => resolveComparison({
    series: [
      { symbol: 'DEXCHUS', points: [{ date: '2026-12-08', value: 7.1 }] },
      { symbol: 'CFETS_USDCNY.CN', points: [{ date: '2026-12-08', value: 7.05 }] },
    ],
  }))
  await vi.waitFor(() => expect(questions.find(button => button.textContent === '共同日期比较')?.disabled).toBe(false))
})

it('keeps an observation source exact and does not borrow another configured source', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DXY', dataset: 'series', source: 'ice', generation: 4,
    summary: { count: 1, start_date: '2026-12-08', end_date: '2026-12-08', last: 104, change_ratio: 0 },
    rows: [{ date: '2026-12-08', value: 104, frequency: 'daily', unit: 'index', source: 'ice' }],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'fred', display_name: 'FRED', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })

  await mount(<Assets />, '/research/fx?symbol=DXY&start=2026-12-01&end=2026-12-08')

  const coverage = host.querySelector('[aria-label="来源与覆盖"]')!
  expect(coverage.textContent).toContain('ice')
  expect(coverage.textContent).not.toContain('FRED')
  expect(coverage.textContent).toContain('未在已配置来源中匹配')
})

it('disables FX AI until page identity, dataset, generation, source, and dates are republished', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DEXCHUS', dataset: 'series', source: 'fred', generation: 7,
    summary: { count: 1, start_date: '2026-12-08', end_date: '2026-12-08', last: 7.1, change_ratio: 0 },
    rows: [{ date: '2026-12-08', value: 7.1, frequency: 'daily', unit: 'CNY/USD', source: 'fred' }],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'fred', display_name: 'FRED', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })

  await mount(<Assets />, '/research/fx?symbol=DEXCHUS&start=2026-12-01&end=2026-12-08')

  const ready = getResearchContext()!
  const fq1 = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')].find(button => button.textContent === '当前序列如何变化')!
  expect(fq1.disabled).toBe(false)

  const staleContexts: Array<Partial<typeof ready>> = [
    { page_id: 'asset.bond.research' },
    { dataset: 'yield_curve' },
    { generation: 99 },
    { start_date: '2020-01-01' },
    { filters: { ...ready.filters, source: 'chinabond' } },
  ]
  for (const stale of staleContexts) {
    await act(async () => setResearchContext({ ...ready, ...stale }))
    expect(fq1.disabled).toBe(true)
    expect(fq1.title).toContain('上下文')

    await act(async () => setResearchContext(ready))
    expect(fq1.disabled).toBe(false)
  }
})

it('disables and recovers FQ2 after a failed comparison', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DEXCHUS', dataset: 'series', source: 'fred', generation: 3,
    summary: { count: 1, start_date: '2026-12-08', end_date: '2026-12-08', last: 7.1, change_ratio: 0 },
    rows: [{ date: '2026-12-08', value: 7.1, frequency: 'daily', unit: 'CNY/USD', source: 'fred' }],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'fred', display_name: 'FRED', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })
  vi.spyOn(api, 'pbcioCompare').mockRejectedValueOnce(new Error('comparison unavailable'))

  await mount(<Assets />, '/research/fx?symbol=DEXCHUS&start=2026-12-01&end=2026-12-08')
  const add = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '加入比较')!
  await act(async () => add.click())
  const seriesSelect = [...host.querySelectorAll<HTMLSelectElement>('select')].find(select => [...select.options].some(option => option.value === 'DEXCHUS'))!
  await act(async () => {
    seriesSelect.value = 'CFETS_USDCNY.CN'
    seriesSelect.dispatchEvent(new Event('change', { bubbles: true }))
  })
  const addSecond = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '加入比较')!
  await act(async () => addSecond.click())
  const compare = [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '比较共同观察区间')!
  await act(async () => compare.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))

  const fq2 = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')].find(button => button.textContent === '共同日期比较')!
  expect(fq2.disabled).toBe(true)
  expect(fq2.title).toContain('共同日期比较查询失败')
  expect(fq2.getAttribute('data-prompt')).not.toContain('仅使用已加入比较的序列')
  const questions = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')]
  expect(questions.find(button => button.textContent === '当前序列如何变化')?.disabled).toBe(false)
  expect(questions.find(button => button.textContent === '当前来源与缺口')?.disabled).toBe(false)

  vi.spyOn(api, 'pbcioCompare').mockResolvedValue({
    series: [
      { symbol: 'DEXCHUS', points: [{ date: '2026-12-08', value: 7.1 }] },
      { symbol: 'CFETS_USDCNY.CN', points: [{ date: '2026-12-08', value: 7.05 }] },
    ],
  })
  await act(async () => compare.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  await vi.waitFor(() => expect(fq2.disabled).toBe(false))
  expect(fq2.getAttribute('data-prompt')).toContain('仅使用已加入比较的序列')
})

it('keeps the CFETS RMB index weekly in the conclusion and AI prompts', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'CFETS_RMB.CN', dataset: 'series', source: 'chinamoney', generation: 4,
    summary: { count: 1, start_date: '2026-12-05', end_date: '2026-12-05', last: 98.2, change_ratio: 0.002 },
    rows: [{ date: '2026-12-05', value: 98.2, unit: 'index', source: 'chinamoney' }],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'chinamoney', display_name: '中国外汇交易中心', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })

  await mount(<Assets />, '/research/fx?symbol=CFETS_RMB.CN&start=2026-12-01&end=2026-12-08')

  const conclusion = host.querySelector('[aria-label="当前结论"]')!
  expect(conclusion.textContent).toContain('周频')
  expect(conclusion.textContent).not.toContain('日频')
  const prompts = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button[data-prompt]')].map(button => button.getAttribute('data-prompt')!)
  expect(prompts[0]).toContain('周频数据不按日解释')
  expect(prompts[1]).toContain('不同频率不做日频对齐、不填补空档')
})

it('explains an empty FX interval and links to supplementation without a zero conclusion', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DEXCHUS', dataset: 'series', source: 'fred', generation: 1,
    summary: {}, reason: '所选区间没有已发布序列数据', rows: [],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'fred', display_name: 'FRED', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })

  await mount(<Assets />, '/research/fx?symbol=DEXCHUS&start=2026-12-01&end=2026-12-02')

  const conclusion = host.querySelector('[aria-label="当前结论"]')!
  expect(conclusion.textContent).toContain('所选区间没有已发布序列数据')
  expect(conclusion.textContent).toContain('补数入口')
  expect(conclusion.textContent).not.toContain('0.00%')
})

it('shows an unconfigured FX source state with a supplementation path', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DXY', dataset: 'series', source: 'ice', generation: 2,
    summary: { count: 1, start_date: '2026-12-08', end_date: '2026-12-08', last: 104, change_ratio: 0 },
    rows: [{ date: '2026-12-08', value: 104, frequency: 'daily', unit: 'index', source: 'ice' }],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({ sources: [], routes: {}, schedules: [], generation: 1 })

  await mount(<Assets />, '/research/fx?symbol=DXY&start=2026-12-01&end=2026-12-08')

  const coverage = host.querySelector('[aria-label="来源与覆盖"]')!
  expect(coverage.textContent).toContain('当前序列来源尚未配置')
  expect(coverage.textContent).toContain('补数入口')
})

it('retries only the failed FX observation module and preserves source coverage', async () => {
  vi.mocked(api.pbcioObservations).mockRejectedValueOnce(new Error('series unavailable'))
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'fred', display_name: 'FRED', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })

  await mount(<Assets />, '/research/fx?symbol=DEXCHUS&start=2026-12-01&end=2026-12-08')

  const coverage = host.querySelector('[aria-label="来源与覆盖"]')!
  expect(coverage.textContent).toContain('序列查询')
  expect(coverage.textContent).toContain('来源未返回')
  expect(coverage.textContent).not.toContain('FRED')
  const retry = [...coverage.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '重试序列查询')!
  expect([...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')].every(button => button.disabled)).toBe(true)

  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DEXCHUS', dataset: 'series', source: 'fred', generation: 2,
    summary: { count: 1, start_date: '2026-12-08', end_date: '2026-12-08', last: 7.1, change_ratio: 0 },
    rows: [{ date: '2026-12-08', value: 7.1, frequency: 'daily', unit: 'CNY/USD', source: 'fred' }],
  })
  await act(async () => retry.click())
  await vi.waitFor(() => expect(host.querySelector('[aria-label="当前结论"]')?.textContent).toContain('2026-12-08'))
  expect(host.querySelector('[aria-label="来源与覆盖"]')?.textContent).toContain('FRED')
  const questions = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')]
  expect(questions.find(button => button.textContent === '当前序列如何变化')?.disabled).toBe(false)
  expect(questions.find(button => button.textContent === '当前来源与缺口')?.disabled).toBe(false)
  expect(questions.find(button => button.textContent === '共同日期比较')?.disabled).toBe(true)
})

it('uses the selected bond as the assistant object instead of the default sovereign curve', async () => {
  await mount(<Assets />, '/research/bonds?tab=bond&bond=SAMPLE.IB')
  expect(getResearchContext()).toMatchObject({ symbol: 'SAMPLE.IB', asset_type: 'bond', dataset: 'bond_valuation' })
})

it('shows a matched individual-bond reference and clears it when the selected benchmark is incompatible', async () => {
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol: 'SAMPLE.IB', dataset, generation: 3, summary: {},
    source: 'ifind',
    rows: dataset === 'bond_profiles' ? [{ name: '合成中票', issuer: '合成发行人', type: '中期票据', coupon_rate_ratio: .023, rating: 'AAA' }]
      : dataset === 'bond_valuation' ? [{ date: '2026-01-05', value: .021, unit: 'ratio', valuation_kind: 'valuation', valuation_provider: 'ChinaBond', source: 'ifind' }] : [],
  }))
  vi.spyOn(api, 'pbcioBondSpread').mockImplementation(async params => ({
    symbol: 'SAMPLE.IB', benchmark_symbol: params.benchmark_symbol, generation: 4, summary: {},
    rows: params.benchmark_symbol === 'CGB.CN' ? [{
      date: '2026-01-05', value: 40, unit: 'bp', bond_yield: .021, benchmark_yield: .017,
      remaining_years: 2, lower_term: 1, upper_term: 3, lower_yield: .016, upper_yield: .018,
      source: 'ifind', benchmark_source: 'chinabond', curve_provider: 'ChinaBond',
    }] : [],
    gaps: params.benchmark_symbol === 'CGB.CN' ? [] : [{
      date: '2026-01-05', code: 'benchmark_basis', reason: '估值与基准的编制方不一致。',
    }],
  }))
  await mount(<Assets />, '/research/bonds?tab=bond&bond=SAMPLE.IB&start=2026-01-05&end=2026-01-07')
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  const panel = host.querySelector('section[aria-label="个券参考利差"]')!
  expect(host.textContent).toContain('合成发行人')
  expect(host.textContent).toContain('2.3000%')
  expect(panel.textContent).toContain('1 年 1.6000% 至 3 年 1.8000%')
  expect(api.pbcioBondSpread).toHaveBeenCalledWith({ symbol: 'SAMPLE.IB', benchmark_symbol: 'CGB.CN', start_date: '2026-01-05', end_date: '2026-01-07' })
  expect(api.pbcioObservations).not.toHaveBeenCalledWith('yield_curve', expect.anything())
  expect(getResearchContext()).toMatchObject({ symbol: 'SAMPLE.IB', generation: 4, filters: { analysis_kind: 'bond_spread', benchmark_symbol: 'CGB.CN' } })
  const selector = panel.querySelector('select')!
  await act(async () => {
    selector.value = 'CFETS_CDB.CN'
    selector.dispatchEvent(new Event('change', { bubbles: true }))
    await new Promise(resolve => setTimeout(resolve, 20))
  })
  expect(panel.textContent).toContain('估值与基准的编制方不一致')
  expect(panel.textContent).not.toContain('1.6000%')
  expect(getResearchContext()).toMatchObject({ filters: { benchmark_symbol: 'CFETS_CDB.CN' } })
})

function installBondCurveFixture({ configured = true }: { configured?: boolean } = {}) {
  assistantClient.status = { configured, provider: configured ? 'test' : '', model: configured ? 'test' : '', supports_tools: configured }
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [
      { symbol: 'CFETS_CGB.CN', name: '中国国债（CFETS）', type: 'yield', source: 'chinamoney', currency: 'CNY', market: 'CN', asset_type: 'series' },
      { symbol: 'MTN_AAA.CN', name: 'AAA 中短期票据（中债）', type: 'yield', source: 'chinabond', currency: 'CNY', market: 'CN', asset_type: 'series' },
      { symbol: 'CGB.CN', name: '中国国债（中债）', type: 'yield', source: 'chinabond', currency: 'CNY', market: 'CN', asset_type: 'series' },
    ],
    total: 3,
  })
  vi.mocked(api.pbcioObservations).mockImplementation(async (dataset, params = {}) => {
    if (dataset !== 'yield_curve') return { symbol: String(params.symbol || ''), dataset, rows: [], summary: {}, generation: 9 }
    const rows = [
      { date: '2026-12-03', term_years: 3, value: 0.0178, definition: 'CGB 3Y', source: 'chinabond', curve_provider: '中债估值', frequency: 'daily' },
      { date: '2026-12-04', term_years: 3, value: 0.0181, definition: 'CGB 3Y', source: 'chinabond', curve_provider: '中债估值', frequency: 'daily' },
      { date: '2026-12-04', term_years: 5, value: 0.0192, definition: 'CGB 5Y', source: 'chinabond', curve_provider: '中债估值', frequency: 'daily' },
    ]
    const filtered = params.term_years === undefined ? rows : rows.filter(row => row.term_years === Number(params.term_years))
    return {
      symbol: String(params.symbol || 'CFETS_CGB.CN'), dataset, rows: filtered, source: 'chinabond', generation: 9,
      summary: {
        count: filtered.length, start_date: filtered[0]?.date || '', end_date: filtered.at(-1)?.date || '',
        last: filtered.at(-1)?.value, change: filtered.length > 1 ? Number(filtered.at(-1)?.value) - Number(filtered[0]?.value) : 0,
      },
    }
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{
      name: 'chinabond', display_name: '中债估值', datasets: ['yield_curve'], config_fields: [], config: {},
      enabled: true, configured: true,
      issues: [{ id: 'yield-gap', status: 'open', symbol: 'CFETS_CGB.CN', message: '曲线文件尚未同步' }],
    }],
    routes: { yield_curve: 'chinabond' }, schedules: [], generation: 9,
  })
}

function bondAiButton(title: string) {
  return [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI 问题"] button')]
    .find(button => button.textContent === title)
}

it('renders the bond reference structure in order with an empty action allowlist', async () => {
  installBondCurveFixture()
  await mount(<Assets />, '/research/bonds?term=3&start=2026-12-01&end=2026-12-07')

  const labels = ['研究对象与条件', '当前结论', '主图与证据', '来源与覆盖', '页面 AI', '页面动作']
  const sections = labels.map(label => host.querySelector(`section[aria-label="${label}"]`))
  expect(sections.every(Boolean)).toBe(true)
  const positions = sections.map(section => [...host.querySelectorAll('section')].indexOf(section as HTMLElement))
  expect(positions).toEqual([...positions].sort((left, right) => left - right))

  expect(getResearchContext()).toMatchObject({ page_id: 'asset.bond.research', action_ids: [] })
  const coverage = host.querySelector('section[aria-label="来源与覆盖"]')!
  expect(coverage.textContent).toContain('中债估值')
  expect(coverage.textContent).toContain('2026-12-04')
  expect(coverage.textContent).toContain('日频')
  const curvePrompt = bondAiButton('当前期限收益率如何变化')?.getAttribute('data-prompt') || ''
  expect(curvePrompt).toContain('编制方 中债估值')
  expect(curvePrompt).not.toContain('编制方 chinabond')
  expect(coverage.textContent).toContain('数据版本')
  expect(coverage.textContent).toContain('9')
  expect(coverage.textContent).toContain('曲线文件尚未同步')
  expect(host.querySelector('section[aria-label="页面动作"]')?.textContent).toContain('本页无写入动作')
  expect(host.querySelectorAll('[aria-label="页面 AI 问题"] button')).toHaveLength(2)
})

it('keeps all three bond tabs reachable from the individual-bond page', async () => {
  installBondCurveFixture()
  await mount(<Assets />, '/research/bonds?tab=bond')

  const findTab = (label: string) => [...host.querySelectorAll<HTMLButtonElement>('button')]
    .find(button => button.textContent === label)
  expect(findTab('利率曲线')).toBeTruthy()
  expect(findTab('信用利差')).toBeTruthy()
  expect(findTab('个券查询')).toBeTruthy()

  await act(async () => findTab('利率曲线')!.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(getResearchContext()?.filters?.tab).toBe('curve')

  await act(async () => findTab('信用利差')!.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(getResearchContext()?.filters?.tab).toBe('spread')
})

it('keeps BQ2 prompt on the current credit, benchmark, term and explicit same-basis words', async () => {
  installBondCurveFixture()
  vi.spyOn(api, 'pbcioSpread').mockResolvedValue({
    rows: [{
      date: '2026-02-20', value: 42, credit_yield: 0.024, benchmark_yield: 0.0198,
      curve_provider: '中债估值', source: 'chinabond',
    }],
    summary: { count: 1, start_date: '2026-02-20', end_date: '2026-02-20', last: 42, change: 0 },
    generation: 11,
  })
  await mount(<Assets />, '/research/bonds?tab=spread&credit=MTN_AAA.CN&benchmark=CGB.CN&term=5&base_term=5&start=2026-01-01&end=2026-03-01')

  const prompt = bondAiButton('同口径利差如何变化')?.getAttribute('data-prompt') || ''
  expect(prompt).toContain('同日期')
  expect(prompt).toContain('同编制方')
  expect(prompt).toContain('同期限')
  expect(prompt).toContain('MTN_AAA.CN')
  expect(prompt).toContain('CGB.CN')
  expect(prompt).toContain('5 年')
  expect(prompt).toContain('2026-01-01')
  expect(prompt).toContain('2026-03-01')
  expect(getResearchContext()?.dataset).toBe('credit_spread')
  const spreadCoverage = host.querySelector('section[aria-label="来源与覆盖"]')!
  expect(spreadCoverage.textContent).toContain('频率未返回')
  expect(spreadCoverage.textContent).not.toContain('频率共同观察日')
  expect(spreadCoverage.textContent).toContain('共同观察日')
  expect(host.querySelector('section[aria-label="页面动作"] a[href*="dataset=credit_spread"]')).toBeTruthy()
  expect(host.textContent).not.toContain('债券市场怎么看')
  expect(host.textContent).not.toContain('未来利率会怎样')
})

it('keeps BQ4 prompt on the selected bond, benchmark, term and explicit same-basis words', async () => {
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({
    symbol: 'SAMPLE.IB', dataset, generation: 3, summary: {}, source: 'ifind',
    rows: dataset === 'bond_profiles'
      ? [{ name: '合成中票', issuer: '合成发行人', type: '中期票据', coupon_rate_ratio: 0.023, rating: 'AAA' }]
      : dataset === 'bond_valuation'
        ? [{ date: '2026-01-05', value: 0.021, unit: 'ratio', valuation_kind: 'valuation', valuation_provider: 'ChinaBond', source: 'ifind' }]
        : [],
  }))
  vi.spyOn(api, 'pbcioBondSpread').mockResolvedValue({
    symbol: 'SAMPLE.IB', benchmark_symbol: 'CGB.CN', generation: 4, summary: { count: 1 },
    rows: [{
      date: '2026-01-05', value: 40, bond_yield: 0.021, benchmark_yield: 0.017,
      remaining_years: 2, lower_term: 1, upper_term: 3, lower_yield: 0.016, upper_yield: 0.018,
      source: 'ifind', benchmark_source: 'chinabond', curve_provider: 'ChinaBond',
    }],
    gaps: [],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [
      { name: 'ifind', display_name: '同花顺 iFinD', datasets: ['bond_valuation'], config_fields: [], config: {}, enabled: true, configured: true },
      { name: 'chinabond', display_name: '中债估值', datasets: ['yield_curve'], config_fields: [], config: {}, enabled: true, configured: true },
    ],
    routes: {}, schedules: [], generation: 4,
  })
  await mount(<Assets />, '/research/bonds?tab=bond&bond=SAMPLE.IB&start=2026-01-05&end=2026-01-07')
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))

  const prompt = bondAiButton('个券参考利差依据')?.getAttribute('data-prompt') || ''
  expect(prompt).toContain('同日期')
  expect(prompt).toContain('同编制方')
  expect(prompt).toContain('同期限')
  expect(prompt).toContain('SAMPLE.IB')
  expect(prompt).toContain('CGB.CN')
  expect(prompt).toContain('2 年')
  expect(prompt).toContain('2026-01-05')
  expect(prompt).toContain('2026-01-07')
  expect(getResearchContext()?.dataset).toBe('bond_valuation')
  const bondCoverage = host.querySelector('section[aria-label="来源与覆盖"]')!
  expect(bondCoverage.textContent).toContain('频率未返回')
  expect(bondCoverage.textContent).not.toContain('频率估值观测')
  expect(bondCoverage.textContent).toContain('估值观测')
  expect(host.querySelectorAll('[aria-label="页面 AI 问题"] button')).toHaveLength(2)
})

it('keeps the individual-bond directory context, question and action link on bond_catalog', async () => {
  installBondCurveFixture()
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [{ symbol: 'SAMPLE.IB', name: '合成中票', issuer: '合成发行人', asset_type: 'bond', market: 'CN' }],
    total: 1,
  })
  await mount(<Assets />, '/research/bonds?tab=bond')

  expect(getResearchContext()?.dataset).toBe('bond_catalog')
  const sourcePrompt = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI 问题"] button')]
    .find(button => button.textContent === '当前来源与缺口')?.getAttribute('data-prompt') || ''
  expect(sourcePrompt).toContain('bond_catalog')
  expect(host.querySelector('section[aria-label="页面动作"] a[href*="dataset=bond_catalog"]')).toBeTruthy()
  const coverage = host.querySelector('section[aria-label="来源与覆盖"]')!
  expect(coverage.textContent).toContain('频率未返回')
  expect(coverage.textContent).toContain('目录查询')
  expect(coverage.textContent).not.toContain('频率目录查询')
})

it('shows bond AI previews without a model and keeps them disabled with a configuration entry', async () => {
  installBondCurveFixture({ configured: false })
  await mount(<Assets />, '/research/bonds?term=3&start=2026-12-01&end=2026-12-07')

  const questions = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI 问题"] button')]
  expect(questions).toHaveLength(2)
  expect(questions.every(button => button.disabled)).toBe(true)
  expect(questions.every(button => button.className.includes('w-full') && button.className.includes('whitespace-normal'))).toBe(true)
  expect(host.querySelector('a[href="/settings?tab=ai"]')?.textContent).toBe('去配置模型')
  expect(host.textContent).toContain('配置模型后可运行下方问题')
  expect(host.textContent).toContain('中债估值')
})

it('disables bond AI questions while the published page context is switching tabs', async () => {
  installBondCurveFixture()
  await mount(<Assets />, '/research/bonds?term=3')
  const question = bondAiButton('当前期限收益率如何变化')!
  expect(question.disabled).toBe(false)

  await act(async () => setResearchContext({
    route: '/research/bonds', page: '资产研究 / 债券', domain: '资产研究', asset_type: 'bond',
    symbol: 'OTHER.CN', filters: { tab: 'spread' },
  }))
  expect(question.disabled).toBe(true)
  expect(host.textContent).toContain('正在同步当前页面的 AI 上下文')
})

it('does not request or display cross-compiler spread when the benchmark is incompatible', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [
      { symbol: 'MTN_AAA.CN', name: 'AAA 中票', type: 'yield', source: 'chinabond', currency: 'CNY', market: 'CN', asset_type: 'series' },
      { symbol: 'CFETS_CGB.CN', name: 'CFETS 国债', type: 'yield', source: 'chinamoney', currency: 'CNY', market: 'CN', asset_type: 'series' },
    ],
    total: 2,
  })
  const spread = vi.spyOn(api, 'pbcioSpread').mockResolvedValue({ rows: [{ date: '2026-01-05', value: 99 }] })
  await mount(<Assets />, '/research/bonds?tab=spread&credit=MTN_AAA.CN&benchmark=CFETS_CGB.CN&start=2026-01-01&end=2026-01-07')

  expect(spread).not.toHaveBeenCalled()
  expect(host.textContent).toContain('当前两端口径不兼容')
  expect(host.textContent).toContain('未计算或展示跨编制方利差')
  expect(bondAiButton('同口径利差如何变化')?.disabled).toBe(true)
})

it('retries only the failed bond module while preserving successful curve evidence', async () => {
  let tenorCalls = 0
  vi.mocked(api.pbcioObservations).mockImplementation(async (dataset, params = {}) => {
    if (dataset === 'yield_curve' && Number(params.term_years) === 3 && tenorCalls++ === 0) {
      throw new Error('期限历史暂不可用')
    }
    const rows = [
      { date: '2026-12-04', term_years: 3, value: 0.0181, definition: 'CGB 3Y', source: 'chinabond', frequency: 'daily' },
      { date: '2026-12-04', term_years: 5, value: 0.0192, definition: 'CGB 5Y', source: 'chinabond', frequency: 'daily' },
    ]
    return {
      symbol: String(params.symbol || 'CFETS_CGB.CN'), dataset, rows, source: 'chinabond', generation: 9,
      summary: { count: rows.length, start_date: rows[0].date, end_date: rows.at(-1)!.date, last: rows.at(-1)!.value, change: 0 },
    }
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'chinabond', display_name: '中债估值', datasets: ['yield_curve'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 9,
  })
  await mount(<Assets />, '/research/bonds?term=3&start=2026-12-01&end=2026-12-07')
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))

  expect(host.textContent).toContain('期限历史暂不可用')
  expect(host.querySelector('section[aria-label="主图与证据"]')?.textContent).toContain('收益率')
  const retry = [...host.querySelectorAll('button')].find(button => button.textContent === '重试所选期限历史')!
  expect(retry).toBeTruthy()
  const before = tenorCalls
  await act(async () => retry.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(tenorCalls).toBeGreaterThan(before)
  expect(host.textContent).not.toContain('期限历史暂不可用')
})

it('shows and retries only the source-status module failure while preserving curve evidence', async () => {
  installBondCurveFixture()
  let sourceCalls = 0
  vi.mocked(api.pbcioSources).mockImplementation(async () => {
    if (sourceCalls++ === 0) throw new Error('来源状态暂不可用')
    return {
      sources: [{
        name: 'chinabond', display_name: '中债估值', datasets: ['yield_curve'], config_fields: [], config: {},
        enabled: true, configured: true,
      }],
      routes: { yield_curve: 'chinabond' }, schedules: [], generation: 9,
    }
  })
  await mount(<Assets />, '/research/bonds?term=3&start=2026-12-01&end=2026-12-07')
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))

  const coverage = host.querySelector('section[aria-label="来源与覆盖"]')!
  expect(coverage.textContent).toContain('来源状态暂不可用')
  expect(coverage.textContent).toContain('收益率曲线')
  expect(host.querySelector('section[aria-label="主图与证据"]')?.textContent).toContain('收益率')
  const retry = [...coverage.querySelectorAll('button')].find(button => button.textContent === '重试来源状态')!
  expect(retry).toBeTruthy()
  const questionsBeforeRetry = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI 问题"] button')]
  expect(questionsBeforeRetry).toHaveLength(2)
  expect(questionsBeforeRetry.every(button => button.disabled)).toBe(true)
  expect(questionsBeforeRetry.every(button => button.title === '当前查询失败')).toBe(true)

  await act(async () => retry.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(sourceCalls).toBeGreaterThan(1)
  expect(coverage.textContent).not.toContain('来源状态暂不可用')
  expect(coverage.textContent).toContain('中债估值')
  expect(host.querySelector('section[aria-label="主图与证据"]')?.textContent).toContain('收益率')
  const questionsAfterRetry = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI 问题"] button')]
  expect(questionsAfterRetry).toHaveLength(2)
  expect(questionsAfterRetry.every(button => !button.disabled)).toBe(true)
})

it('aligns the commodity branch with the four-layer structure and keeps bond-only sections out', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DCOILWTICO', dataset: 'series', source: 'eia', generation: 6,
    summary: { count: 2, start_date: '2026-12-01', end_date: '2026-12-08', last: 70, change_ratio: 0.014 },
    rows: [
      { date: '2026-12-01', value: 69, frequency: 'daily', unit: 'USD/bbl', source: 'eia' },
      { date: '2026-12-08', value: 70, frequency: 'daily', unit: 'USD/bbl', source: 'eia' },
    ],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'eia', display_name: '美国能源信息署', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 6,
  })

  await mount(<Assets />, '/research/commodities?symbol=DCOILWTICO&start=2026-12-01&end=2026-12-08')

  expect(host.textContent).toContain('当前可研究序列 4 条')
  expect(host.textContent).toContain('不代表完整商品市场')
  const conclusion = host.querySelector('[aria-label="当前结论"]')!
  const coverage = host.querySelector('[aria-label="来源与覆盖"]')!
  const ai = host.querySelector('[aria-label="页面 AI"]')!
  expect(conclusion.textContent).toContain('WTI 库欣现货价格')
  expect(conclusion.textContent).toContain('非期货结算价')
  expect(conclusion.textContent).toContain('2026-12-08')
  expect(conclusion.textContent).toContain('美国能源信息署')
  expect(coverage.textContent).toContain('商品序列')
  expect(coverage.textContent).toContain('美国能源信息署')
  const questions = [...ai.querySelectorAll<HTMLButtonElement>('button[data-prompt]')]
  expect(questions.map(button => button.textContent)).toEqual(['当前商品如何变化', '共同日期比较', '当前来源与缺口'])
  const prompts = questions.map(button => button.getAttribute('data-prompt')!)
  expect(prompts[0]).toContain('现货报价不得当作定盘价或期货结算价')
  expect(prompts[1]).toContain('不做单位换算后的高低比较')
  expect(prompts[2]).toContain('只用当前页面同源数据，不调用其他资产页面')
  expect(getResearchContext()).toMatchObject({ page_id: 'asset.commodity.research', action_ids: [] })
  for (const label of ['研究对象与条件', '主图与证据', '页面动作']) {
    expect(host.querySelector(`section[aria-label="${label}"]`)).toBeNull()
  }
})

it.each([
  ['DCOILWTICO', 'WTI 库欣现货价格', false],
  ['DCOILBRENTEU', 'Brent 现货价格', false],
  ['XAUUSD.FXCM', '黄金现货买入报价', true],
  ['XAGUSD.FXCM', '白银现货买入报价', true],
])('keeps %s quote identity distinct on the commodity page', async (symbol, identity, spotBuyingQuote) => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol, dataset: 'series', source: 'eia', generation: 1,
    summary: { count: 1, start_date: '2026-12-08', end_date: '2026-12-08', last: 70, change_ratio: 0 },
    rows: [{ date: '2026-12-08', value: 70, frequency: 'daily', unit: 'USD', source: 'eia' }],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'eia', display_name: '美国能源信息署', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })

  await mount(<Assets />, `/research/commodities?symbol=${symbol}&start=2026-12-01&end=2026-12-08`)

  const conclusion = host.querySelector('[aria-label="当前结论"]')!
  expect(conclusion.textContent).toContain(identity)
  expect(conclusion.textContent).toContain('非期货结算价')
  if (spotBuyingQuote) expect(conclusion.textContent).toContain('非 LBMA 定盘价')
  const prompt = host.querySelector<HTMLButtonElement>('[aria-label="页面 AI"] button[data-prompt]')!.getAttribute('data-prompt')!
  expect(prompt).toContain('现货报价不得当作定盘价或期货结算价')
})

it('explains an empty commodity interval with a supplementation path instead of a zero conclusion', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DCOILWTICO', dataset: 'series', source: 'eia', generation: 1,
    summary: {}, reason: '所选区间没有已发布序列数据', rows: [],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'eia', display_name: '美国能源信息署', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })

  await mount(<Assets />, '/research/commodities?symbol=DCOILWTICO&start=2026-12-01&end=2026-12-02')

  const conclusion = host.querySelector('[aria-label="当前结论"]')!
  expect(conclusion.textContent).toContain('所选区间没有已发布序列数据')
  expect(conclusion.textContent).toContain('补数入口')
  expect(conclusion.textContent).not.toContain('0.00%')
})

it('shows an unconfigured commodity source state with a supplementation path', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DCOILWTICO', dataset: 'series', source: 'eia', generation: 2,
    summary: { count: 1, start_date: '2026-12-08', end_date: '2026-12-08', last: 70, change_ratio: 0 },
    rows: [{ date: '2026-12-08', value: 70, frequency: 'daily', unit: 'USD/bbl', source: 'eia' }],
  })
  vi.mocked(api.pbcioSources).mockResolvedValue({ sources: [], routes: {}, schedules: [], generation: 1 })

  await mount(<Assets />, '/research/commodities?symbol=DCOILWTICO&start=2026-12-01&end=2026-12-08')

  const coverage = host.querySelector('[aria-label="来源与覆盖"]')!
  expect(coverage.textContent).toContain('当前序列来源尚未配置')
  expect(coverage.textContent).toContain('补数入口')
})

it('retries only the failed commodity observation module and preserves source coverage', async () => {
  vi.mocked(api.pbcioObservations).mockRejectedValueOnce(new Error('series unavailable'))
  vi.mocked(api.pbcioSources).mockResolvedValue({
    sources: [{ name: 'eia', display_name: '美国能源信息署', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true }],
    routes: {}, schedules: [], generation: 1,
  })

  await mount(<Assets />, '/research/commodities?symbol=DCOILWTICO&start=2026-12-01&end=2026-12-08')

  const coverage = host.querySelector('[aria-label="来源与覆盖"]')!
  expect(coverage.textContent).toContain('序列查询')
  expect(coverage.textContent).toContain('来源未返回')
  const retry = [...coverage.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '重试序列查询')!
  expect([...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')].every(button => button.disabled)).toBe(true)

  vi.mocked(api.pbcioObservations).mockResolvedValue({
    symbol: 'DCOILWTICO', dataset: 'series', source: 'eia', generation: 2,
    summary: { count: 1, start_date: '2026-12-08', end_date: '2026-12-08', last: 70, change_ratio: 0 },
    rows: [{ date: '2026-12-08', value: 70, frequency: 'daily', unit: 'USD/bbl', source: 'eia' }],
  })
  await act(async () => retry.click())
  await vi.waitFor(() => expect(host.querySelector('[aria-label="当前结论"]')?.textContent).toContain('2026-12-08'))
  expect(host.querySelector('[aria-label="来源与覆盖"]')?.textContent).toContain('美国能源信息署')
  const questions = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="页面 AI"] button')]
  expect(questions.find(button => button.textContent === '当前商品如何变化')?.disabled).toBe(false)
  expect(questions.find(button => button.textContent === '当前来源与缺口')?.disabled).toBe(false)
})

it.each([null, 10])('keeps weekly quantity unknown when an observation has no standardized volume (%s)', async quantity => {
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({ levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] }, summary: '', series: {}, dates: [] })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({ symbol: 'AAPL.US', dataset, summary: {}, generation: 1, rows: dataset === 'daily' ? [
    { symbol: 'AAPL.US', date: '2026-12-01', open: 10, high: 11, low: 9, close: 10, volume: quantity },
    { symbol: 'AAPL.US', date: '2026-12-02', open: 10, high: 12, low: 9, close: 11, volume: null },
  ] : [] }))
  await mount(<Stocks />, '/research/stocks?tab=stock&market=US&symbol=AAPL.US')
  const weekly = [...host.querySelectorAll('button')].find(button => button.textContent === '周线')!
  await act(async () => weekly.click())
  const rows = chartRows.mock.lastCall![0]
  expect(rows).toHaveLength(1)
  expect(rows[0]).toMatchObject({ date: '2026-11-30', close: 11 })
  expect(rows[0].volume).toBeUndefined()
})

it('uses the annual financial period and original currency rather than a later share count date', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [{ symbol: 'TSM.US', name: 'TSMC', market: 'US', asset_type: 'stock' }], total: 1 })
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({ symbol: 'TSM.US', dataset, summary: {}, generation: 1, rows: dataset === 'financials' ? [
    { symbol: 'TSM.US', table: 'income', form: '20-F', period_end: '2025-12-31', currency: 'TWD', revenue: 100, net_profit: 25, accession: 'annual', filing_date: '2026-04-01' },
    { symbol: 'TSM.US', table: 'shares', form: '20-F', period_end: '2026-03-31', currency: null, total_shares: 1000, accession: 'annual', filing_date: '2026-04-01' },
  ] : [] }))
  await mount(<Stocks />, '/research/stocks?tab=stock&market=US&symbol=TSM.US&view=financial')
  for (let count = 0; count < 20 && !host.textContent?.includes('净利率'); count++) await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
  expect(api.pbcioFinancialMetrics).toHaveBeenCalledWith('TSM.US', '2025-12-31', 'TWD', 'annual', '')
  expect(host.textContent).toContain('净利率')
  expect([...host.querySelectorAll('button')].filter(button => button.textContent === '利润表')).toHaveLength(1)
  expect(host.querySelector('select')?.value).toBe('US')
  expect(getResearchContext()).toMatchObject({ symbol: 'TSM.US', market: 'US', report_period: '2025-12-31', currency: 'TWD', filters: { accession: 'annual' } })
})

it('uses current manager tenure independently from the NAV history end date and retains fine classifications', async () => {
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({ symbol: '000001.OF', dataset, summary: {}, generation: 1, rows: dataset === 'fund_managers' ? [
    { name: '现任甲', begin_date: '2025-01-01', appointment_state: 'current' },
    { name: '已离任乙', begin_date: '2020-01-01', end_date: '2023-01-01', appointment_state: 'historical' },
    { name: '未来丙', begin_date: '2099-01-01', appointment_state: 'upcoming' },
  ] : dataset === 'fund_classifications' ? [{ category: '债券型-中短债' }] : [] }))
  await mount(<Funds />, '/research/funds?symbol=000001.OF&end=2021-01-01')
  expect(host.textContent).toContain('现任基金经理 现任甲')
  expect(host.textContent).not.toContain('已离任乙')
  expect(host.textContent).not.toContain('未来丙')
  expect(host.textContent).toContain('债券型-中短债')
})

it('submits a real holdings sync action for the selected fund', async () => {
  vi.spyOn(api, 'pbcioSync').mockResolvedValue({})
  await mount(<Funds />, '/research/funds?symbol=000001.OF&view=holdings&start=2026-01-01&end=2026-12-04')
  const button = [...host.querySelectorAll('button')].find(item => item.textContent === '同步当前资料')!
  await act(async () => button.click())
  expect(api.pbcioSync).toHaveBeenCalledWith('eastmoney', 'fund_holdings', { symbol: '000001.OF' }, 0)
  expect(getResearchContext()).toMatchObject({ symbol: '000001.OF', dataset: 'fund_holdings' })
})

it('shows the selected yield tenor provenance rather than another maturity in the same curve', async () => {
  vi.mocked(api.pbcioObservations).mockResolvedValue({ symbol: 'CGB.CN', dataset: 'yield_curve', summary: {}, generation: 1, rows: [
    { date: '2026-12-04', term_years: 3, value: 0.018, definition: 'CGB 3Y', source: 'chinabond' },
    { date: '2026-12-04', term_years: 30, value: 0.022, definition: 'CGB 30Y', source: 'chinabond' },
  ] })
  await mount(<Assets />, '/research/bonds?term=3')
  expect(host.textContent).toContain('口径 CGB 3Y')
  expect(host.textContent).not.toContain('口径 CGB 30Y')
})

it('offers all published curve maturities and keeps the selected short tenor in the query and AI context', async () => {
  const observations = vi.mocked(api.pbcioObservations)
  observations.mockResolvedValue({ symbol: 'UST.US', dataset: 'yield_curve', summary: {}, generation: 4, rows: [
    { date: '2026-12-07', term_years: 1 / 12, value: 0.0428, tenor: '1M', source: 'treasury' },
    { date: '2026-12-07', term_years: 0.125, value: 0.0432, tenor: '1.5M', source: 'treasury' },
    { date: '2026-12-07', term_years: 3, value: 0.0478, tenor: '3Y', source: 'treasury' },
    { date: '2026-12-07', term_years: 20, value: 0.0541, tenor: '20Y', source: 'treasury' },
  ] })
  await mount(<Assets />, '/research/bonds?symbol=UST.US&start=2026-12-01&end=2026-12-07')
  const select = [...host.querySelectorAll('select')]
    .find(select => select.closest('label')?.textContent?.startsWith('期限'))!
  expect([...select.options].map(option => option.textContent)).toEqual(['1 个月', '1.5 个月', '3 年', '20 年'])
  await act(async () => {
    select.value = '0.125'
    select.dispatchEvent(new Event('change', { bubbles: true }))
  })
  expect(observations).toHaveBeenCalledWith('yield_curve', expect.objectContaining({
    symbol: 'UST.US', term_years: 0.125,
  }))
  expect(getResearchContext()).toMatchObject({ symbol: 'UST.US', filters: { term_years: 0.125, source: 'treasury' } })
})

it('prioritizes current managers and keeps former tenures under a closed disclosure', async () => {
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({ symbol: '000001.OF', dataset, summary: {}, generation: 1, rows: dataset === 'fund_managers' ? [
    { name: '已离任乙', begin_date: '2020-01-01', end_date: '2023-01-01', resume: '旧简介', appointment_state: 'historical' },
    { name: '现任甲', begin_date: '2025-01-01', resume: '当前简介', appointment_state: 'current' },
    { name: '待核实丙', begin_date: '2020-01-02', appointment_state: 'unverified' },
  ] : [] }))
  await mount(<Funds />, '/research/funds?symbol=000001.OF&view=managers')
  const history = host.querySelector('details')!
  expect(history.open).toBe(false)
  expect(history.textContent).toContain('已离任乙')
  expect(history.textContent).not.toContain('现任甲')
  expect(host.querySelector('h3')?.textContent).toBe('现任经理与任期')
  const uncertain = [...host.querySelectorAll('details')].find(node => node.textContent?.includes('待核实丙'))
  expect(uncertain?.textContent).toContain('待核实或未生效的任期')
  expect(host.textContent).toContain('现任基金经理 现任甲')
})

it('publishes phase-A page ids and empty action allowlists across the ten research pages', async () => {
  const cases: Array<[string, React.ReactNode, string]> = [
    ['/', <Overview />, 'overview.home'],
    ['/research/stocks?tab=stock&market=US', <Stocks />, 'asset.stock.general'],
    ['/research/indices', <IndexResearch />, 'asset.index.detail'],
    ['/research/bonds', <Assets />, 'asset.bond.research'],
    ['/research/fx', <Assets />, 'asset.fx.research'],
    ['/research/commodities', <Assets />, 'asset.commodity.research'],
    ['/research/funds', <Funds />, 'asset.fund.research'],
    ['/research/tasks', <Tasks />, 'data.tasks'],
    ['/research/sources', <Sources />, 'data.sources'],
    ['/research/coverage', <Coverage />, 'data.coverage'],
  ]

  for (const [index, [path, component, pageId]] of cases.entries()) {
    if (index > 0) {
      await act(async () => root.unmount())
      host.remove()
      setResearchContext(null)
      host = document.createElement('div')
      document.body.append(host)
      root = createRoot(host)
    }
    await mount(component, path)
    await vi.waitFor(() => expect(getResearchContext()?.page_id).toBe(pageId))
    expect(getResearchContext()?.action_ids).toEqual([])
    const visible = visibleText(document.body)
    expect(visible).not.toContain('allowlist')
    expect(visible).not.toContain('action_id')
    expect(visible).not.toContain('legacy')
  }

  await act(async () => root.unmount())
  expect(getResearchContext()).toBeNull()
  host.remove()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

it('restores the parent AI context when a detailed query closes and keeps it through parent refreshes', async () => {
  function Detail({ open }: { open: boolean }) {
    usePageContext({ domain: '策略研究', dataset: 'quant_history', filters: { run_id: 'selected-run', kind: 'trades' } }, open, 2)
    return null
  }
  function Page() {
    const [open, setOpen] = useState(false)
    const [generation, setGeneration] = useState(1)
    return <><ResearchHeader title="任务" path="数据管理 / 更新任务" context={{ domain: '数据管理', dataset: 'jobs', generation }} /><Detail open={open} /><button onClick={() => setOpen(!open)}>展开查询</button><button onClick={() => setGeneration(generation + 1)}>刷新父页</button></>
  }
  await mount(<Page />, '/research/tasks')
  expect(getResearchContext()?.dataset).toBe('jobs')
  const toggle = [...host.querySelectorAll('button')].find(button => button.textContent === '展开查询')!
  const refresh = [...host.querySelectorAll('button')].find(button => button.textContent === '刷新父页')!
  await act(async () => toggle.click())
  expect(getResearchContext()).toMatchObject({ dataset: 'quant_history', filters: { run_id: 'selected-run' } })
  await act(async () => refresh.click())
  expect(getResearchContext()?.dataset).toBe('quant_history')
  await act(async () => toggle.click())
  expect(getResearchContext()).toMatchObject({ dataset: 'jobs', generation: 2 })
})

it('keeps quarterly comparative facts in annual filings out of the annual report period selector', async () => {
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({ symbol: 'AAPL.US', dataset, summary: {}, generation: 1, rows: dataset === 'financials' ? [
    { table: 'income', form: '10-K', period_start: '2025-09-28', period_end: '2026-09-26', currency: 'USD', revenue: 100, accession: 'annual' },
    { table: 'income', form: '10-K', period_start: '2025-09-28', period_end: '2025-12-27', currency: 'USD', revenue: 25, accession: 'annual' },
  ] : [] }))
  await mount(<Stocks />, '/research/stocks?tab=stock&market=US&symbol=AAPL.US&view=financial')
  const selector = [...host.querySelectorAll('label')].find(label => label.textContent?.startsWith('报告截止'))?.querySelector('select')
  expect([...selector!.options].map(option => option.value)).toEqual(['2026-09-26'])
})

it('enables the saved first-Saturday training clock independently from the daily inference clock', async () => {
  const strategy = { id: 'V3', name: 'V3', status: 'HEALTHY', schedule: { enabled: false, hour: 19, minute: 0 }, training_schedule: { enabled: false, hour: 8, minute: 5, day: 1, rule: 'first_saturday' } }
  vi.spyOn(api, 'pbcioQuant').mockResolvedValue({ strategies: [strategy] })
  client.setQueryData(QK.pbcioQuantStrategy('V3'), strategy)
  vi.spyOn(api, 'pbcioQuantRuns').mockResolvedValue({ runs: [] })
  vi.spyOn(api, 'pbcioQuantSchedule').mockResolvedValue({})
  await mount(<Strategies />, '/research/strategies?strategy=V3')
  const enable = [...host.querySelectorAll('button')].find(button => button.textContent === '启用月度候选训练')!
  await act(async () => enable.click())
  expect(api.pbcioQuantSchedule).toHaveBeenCalledWith('V3', { enabled: true, hour: 8, minute: 5, day: 1, rule: 'first_saturday' }, true)
})

it('waits for the selected strategy schedule before enabling it and uses its actual time', async () => {
  const summary = { id: 'V3', name: 'V3', status: 'HEALTHY', runner_configured: true }
  vi.spyOn(api, 'pbcioQuant').mockResolvedValue({ strategies: [summary] })
  vi.spyOn(api, 'pbcioQuantRuns').mockResolvedValue({ runs: [] })
  vi.spyOn(api, 'pbcioQuantSchedule').mockResolvedValue({})
  let resolveDetail!: (strategy: Awaited<ReturnType<typeof api.pbcioQuantStrategy>>) => void
  vi.spyOn(api, 'pbcioQuantStrategy').mockImplementation(() => new Promise(resolve => { resolveDetail = resolve }))
  await mount(<Strategies />, '/research/strategies?strategy=V3')
  const enable = [...host.querySelectorAll('button')].find(button => button.textContent === '启用日常运行')!
  expect(api.pbcioQuantStrategy).toHaveBeenCalledExactlyOnceWith('V3')
  expect(enable.disabled).toBe(true)
  await act(async () => resolveDetail({ ...summary, schedule: { enabled: false, hour: 17, minute: 25 } }))
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(enable.disabled).toBe(false)
  await act(async () => enable.click())
  expect(api.pbcioQuantSchedule).toHaveBeenCalledWith('V3', { enabled: true, hour: 17, minute: 25 }, false)
})

it('shows archived DPM confirmations without offering new actions for a missing runner', async () => {
  vi.spyOn(api, 'pbcioQuant').mockResolvedValue({
    strategies: [{ id: 'DPM', name: 'DPM', status: 'unconfigured', runner_configured: false, last_inference_health: 'HEALTHY' }],
  })
  vi.spyOn(api, 'pbcioQuantRuns').mockResolvedValue({
    runs: [{ id: 'archived-run', strategy_id: 'DPM', mode: 'infer', status: 'succeeded' }],
  })
  const archive = {
    acknowledgements: [{ decision: 'defer', note: '已归档的演练决定' }], latest_user_decision: null,
  }
  client.setQueryData(['pbcio', 'dpmDecisions'], archive)
  vi.spyOn(api, 'pbcioQuantAcknowledgements').mockResolvedValue(archive)
  await mount(<Strategies />, '/research/strategies?strategy=DPM')
  expect(host.textContent).toContain('已归档的演练决定')
  expect(host.textContent).toContain('上次推理结果')
  expect(host.textContent).toContain('待配置')
  expect(host.textContent).toContain('输入可用')
  expect([...host.querySelectorAll('button')].some(button => button.textContent === '确认所选研究信号')).toBe(false)
  expect([...host.querySelectorAll('button')].some(button => button.textContent === '按有效输入生成信号')).toBe(false)
})

it('pages signal previews and keeps missing source dates explicit', async () => {
  vi.spyOn(api, 'pbcioQuant').mockResolvedValue({ strategies: [{ id: 'V3', name: 'V3', status: 'HEALTHY', latest_signals: Array.from({ length: 25 }, (_, index) => ({ symbol: `DEMO${index}`, weight: .025, score: .123456 })) }] })
  vi.spyOn(api, 'pbcioQuantRuns').mockResolvedValue({ runs: [] })
  await mount(<Strategies />, '/research/strategies?strategy=V3')
  const preview = host.querySelector('[aria-label="最近信号预览"]')!
  expect(preview.querySelectorAll('tbody tr')).toHaveLength(12)
  expect(preview.textContent).toContain('DEMO0')
  expect(preview.textContent).toContain('2.50%')
  expect(host.textContent).toContain('源未提供逐条信号日')
  await act(async () => (preview.querySelector('[aria-label="最近信号预览下一页"]') as HTMLButtonElement).click())
  expect(preview.textContent).toContain('DEMO12')
  expect(preview.textContent).not.toMatch(/DEMO0\b/)
})

it('explains original account types while retaining technical metadata separately', async () => {
  vi.spyOn(api, 'pbcioQuantRuns').mockResolvedValue({ runs: [] })
  vi.spyOn(api, 'pbcioQuantAccounts').mockResolvedValue({ formal_enabled: false, accounts: [{ id: 'original', name: '原跟踪账', strategies: ['V6', 'T5'], account_kind: 'legacy_engine_exercise', execution_policy: 'observe_only' }] })
  await mount(<Tracking />, '/research/tracking')
  const table = host.querySelector('table')!
  expect(table.textContent).toContain('共享研究演练账')
  expect(table.textContent).toContain('仅观察，不自动记账')
  expect(table.textContent).toContain('V6、T5')
  expect(table.textContent).not.toContain('legacy_engine_exercise')
  expect(host.querySelector('details')?.textContent).toContain('legacy_engine_exercise')
})

it('renders the cross-strategy status, curve comparison and drawdown risks in one view', async () => {
  const selected: string[] = []
  vi.mocked(api.pbcioQuantDashboard).mockResolvedValue({
    schema_version: 1, generated_at: '2026-12-08T12:00:00Z', formal_enabled: true,
    summary: {
      strategy_count: 6, configured_count: 6, scheduled_count: 6, attention_count: 1,
      latest_input_as_of: '2026-12-08', next_run_at: '2026-12-08T23:05:00+08:00',
    },
    strategies: [
      {
        id: 'V3', name: 'V3', status: 'HEALTHY', input_as_of: '2026-12-08', signal_count: 1800,
        latest_run: { mode: 'infer', status: 'succeeded', finished_at: '2026-12-08T13:00:00Z' },
        schedule: { enabled: true, hour: 23, minute: 5 }, next_daily_at: '2026-12-09T23:05:00+08:00',
        top_signals: [{ symbol: '600000.SH', weight: 0.025 }],
        curve: { available: true, return_pct: 8.2, max_drawdown_pct: -6.4 },
        signal_change: {
          available: true, basis: 'positive_target_weights', current_input_as_of: '2026-12-08',
          previous_input_as_of: '2026-12-04', overlap_pct: 75, turnover_pct: 25,
          retained_count: 3, entrants: [{ symbol: '300750.SZ', current_weight: 0.1 }],
          exits: [{ symbol: '000001.SZ', previous_weight: 0.08 }],
          changes: [
            { symbol: '600000.SH', previous_weight: 0.02, current_weight: 0.03, delta_weight: 0.01 },
            { symbol: '000001.SZ', previous_weight: 0.08, current_weight: 0, delta_weight: -0.08 },
          ],
        },
        run_health: {
          available: true, total: 4, success_count: 3, failed_count: 1, halt_count: 0,
          cancelled_count: 0, success_rate_pct: 75, failure_streak: 1,
          states: [
            { id: 's1', mode: 'infer', status: 'succeeded', health: 'HEALTHY', finished_at: '2026-12-08T12:00:00Z' },
            { id: 's2', mode: 'refresh', status: 'succeeded', health: 'HEALTHY', finished_at: '2026-12-08T11:00:00Z' },
            { id: 'f1', mode: 'infer', status: 'failed', health: '', finished_at: '2026-12-08T10:00:00Z' },
            { id: 's3', mode: 'infer', status: 'succeeded', health: 'HEALTHY', finished_at: '2026-12-08T09:00:00Z' },
          ],
        },
        model_iteration: {
          available: true, active_version: 'a'.repeat(64), candidate_version: 'b'.repeat(64),
          candidate_run_id: 'candidate-run', input_as_of: '2026-12-04', validation_status: 'passed',
          validation_signal_date: '2026-12-04', validation_signal_count: 1800,
          ready_for_activation: true, decision: 'pending_activation',
          replay: { start_date: '2026-12-02', end_date: '2026-12-04', days: 3, trades: 189, simulation_return_pct: 1.23 },
        },
      },
      {
        id: 'V6', name: 'V6', status: 'WATCH', input_as_of: '2026-12-08', signal_count: 1800,
        latest_run: { mode: 'infer', status: 'succeeded', finished_at: '2026-12-08T21:05:00+08:00' },
        schedule: { enabled: true, hour: 23, minute: 5 }, next_daily_at: '2026-12-09T23:05:00+08:00',
        top_signals: [{ symbol: '000001.SZ', weight: 0.023 }],
        curve: { available: true, return_pct: -2.1, max_drawdown_pct: -11.3 },
      },
    ],
    comparison: {
      available: true, comparison_start: '2026-12-01',
      series: [
        { id: 'v3', label: 'V3原跟踪账', strategies: ['V3'], points: [{ date: '2026-12-01', value: 100 }, { date: '2026-12-08', value: 108.2 }] },
        { id: 'v6', label: 'V6/T5共享账', strategies: ['V6', 'T5'], points: [{ date: '2026-12-01', value: 100 }, { date: '2026-12-08', value: 97.9 }] },
      ],
    },
    notes: ['不同来源账本独立保留，不合并资金或收益。'],
  })
  await mount(<StrategyDashboard onSelect={value => selected.push(value)} />, '/research/strategies')
  expect(host.textContent).toContain('六套策略跟踪总览')
  expect(host.textContent).toContain('正式账本已接管')
  expect(host.querySelector('[aria-label="策略净值共同起点对比"]')).not.toBeNull()
  expect(host.querySelector('[aria-label="策略最大回撤对比"]')).not.toBeNull()
  expect(host.textContent).toContain('-11.30%')
  expect(host.textContent).toContain('600000.SH')
  expect(host.textContent).toContain('2026-12-08 21:00:00')
  expect(host.textContent).toContain('信号变化与迭代')
  expect(host.textContent).toContain('75.0%')
  expect(host.textContent).toContain('300750.SZ')
  expect(host.textContent).toContain('000001.SZ')
  expect(host.textContent).toContain('运行可靠性')
  expect(host.textContent).toContain('成功 3/4')
  expect(host.textContent).toContain('模型迭代与候选验证')
  expect(host.textContent).toContain('已验证，待发布')
  expect(host.textContent).toContain('+1.23%')
  const first = host.querySelector('[aria-label="策略跟踪总览"] tbody button') as HTMLButtonElement
  await act(async () => first.click())
  expect(selected).toEqual(['V3'])
})

function sourceFixture() {
  return { sources: [
    { name: 'yahoo', display_name: 'Yahoo', datasets: ['daily'], config_fields: [], config: {}, enabled: true, configured: true, coverage: [] },
    { name: 'sina', display_name: 'Sina', datasets: ['daily'], config_fields: [], config: {}, enabled: true, configured: true, coverage: [] },
  ], routes: { 'daily:US': 'yahoo' }, schedules: [{ id: 'us-daily', name: '美股日线每日更新', enabled: false, interval_minutes: 1440, request: { source: 'yahoo', dataset: 'daily', params: { all_symbols: true, follow_routes: true, market: 'US', asset_type: 'stock' } } }], generation: 1 }
}

it('keeps source preview read only and requires explicit acknowledgement before applying a changed basis', async () => {
  vi.spyOn(api, 'pbcioSources').mockResolvedValue(sourceFixture())
  vi.spyOn(api, 'pbcioRouteEvents').mockResolvedValue({ events: [] })
  vi.spyOn(api, 'pbcioRoutePreview').mockResolvedValue({ key: 'daily:AAPL.US', previous_source: 'yahoo', target_source: 'sina', affected_entities: 1, target_entities_with_history: 1, first_date: '2025-12-01', last_date: '2026-12-04', warnings: ['价基变化'], changes: { price_basis: { before: 'split_adjusted', after: 'raw' } }, requires_acknowledgement: true, can_apply: true, preview_token: 'a'.repeat(64) })
  vi.spyOn(api, 'pbcioRouteApply').mockResolvedValue({ saved: true, event: { id: 'b'.repeat(32) } })
  await mount(<SourceRouting />, '/settings?tab=data-sources&source=sina&symbol=AAPL.US')
  const preview = [...host.querySelectorAll('button')].find(button => button.textContent === '检查可用数据')!
  await act(async () => preview.click())
  for (let count = 0; count < 30 && ![...host.querySelectorAll('button')].some(button => button.textContent === '确认套用'); count++) await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
  expect(api.pbcioRouteApply).not.toHaveBeenCalled()
  const save = [...host.querySelectorAll('button')].find(button => button.textContent === '确认套用')!
  expect(save.disabled).toBe(true)
  const acknowledgement = [...host.querySelectorAll('label')].find(label => label.textContent?.includes('我已了解上述'))!.querySelector('input')!
  await act(async () => acknowledgement.click())
  expect(save.disabled).toBe(false)
  await act(async () => save.click())
  expect(api.pbcioRouteApply).toHaveBeenCalledWith({ dataset: 'daily', source: 'sina', symbol: 'AAPL.US', scope: 'symbol', preview_token: 'a'.repeat(64), acknowledge_changes: true, update_schedule: true })
})

it('links a submitted source trial to its actual receipt and displays completion', async () => {
  vi.spyOn(api, 'pbcioSources').mockResolvedValue(sourceFixture())
  vi.spyOn(api, 'pbcioSync').mockResolvedValue({ job: { id: 'trial-one', status: 'queued', request: { source: 'yahoo', dataset: 'daily', params: {} }, created_at: '', started_at: null, finished_at: null, attempts: 0, result: null, error: null } })
  vi.spyOn(api, 'pbcioJob').mockResolvedValue({ job: { id: 'trial-one', status: 'succeeded', request: { source: 'yahoo', dataset: 'daily', params: {} }, created_at: '', started_at: '', finished_at: '', attempts: 1, result: { rows_received: 2 }, error: null } })
  await mount(<SyncForm fixedSource="yahoo" />, '/research/tasks?dataset=daily')
  const submit = [...host.querySelectorAll('button')].find(button => button.textContent === '提交取数任务')!
  await act(async () => submit.click())
  for (let count = 0; count < 30 && !host.textContent?.includes('本次实际状态'); count++) await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
  expect(host.textContent).toContain('本次实际状态：完成')
  expect([...host.querySelectorAll('a')].some(link => link.getAttribute('href') === '/research/tasks?job=trial-one')).toBe(true)
})

it('reads the configured fund holding source and preserves its weight denominator', async () => {
  vi.mocked(api.pbcioObservations).mockImplementation(async dataset => ({ symbol: '000001.OF', dataset, source: 'tushare', summary: {}, generation: 1, rows: dataset === 'fund_holdings' ? [{ period_end: '2026-09-30', holding_name: '样本', weight_stock_assets_ratio: 0.2 }] : [] }))
  await mount(<Funds />, '/research/funds?symbol=000001.OF&view=holdings')
  expect(api.pbcioObservations).toHaveBeenCalledWith('fund_holdings', { symbol: '000001.OF' })
  expect(host.textContent).toContain('占股票资产')
  expect(host.textContent).toContain('20.00%')
})

it('renders the offline stock sample with explicit synthetic provenance', async () => {
  const rows = Array.from({ length: 22 }, (_, index) => ({
    symbol: '600519.SH',
    date: `2026-11-${String(index + 2).padStart(2, '0')}`,
    close: 1400 + index,
    volume: 1000 + index,
    source: 'pbcio.demo.bundle',
    price_basis: 'synthetic',
    currency: 'CNY',
    market: 'CN',
  }))
  vi.spyOn(api, 'pbcioSampleObservations').mockResolvedValue({
    schema_version: 1,
    data_mode: 'sample',
    provider_id: 'pbcio.demo.bundle',
    provider_kind: 'bundled_sample',
    snapshot_id: 'pbcio-demo-2026-12-01-v1',
    source: 'pbcio.demo.bundle',
    data_origin: 'synthetic',
    read_only: true,
    dataset: 'daily',
    object: { kind: 'stock', id: '600519.SH', market: 'CN', currency: 'CNY' },
    filters: { asset_type: 'stock', symbol: '600519.SH', start_date: '2026-11-02', end_date: '2026-12-01' },
    generation: null,
    coverage: { first_date: '2026-11-02', last_date: '2026-12-01', rows: 22, complete: true },
    rows,
    health: { status: 'ready', checksum_matched: true, network_used: false },
  })
  const publishedDaily = vi.mocked(api.pbcioObservations)

  await mount(<Stocks />, '/research/stocks?tab=stock&market=CN&symbol=600519.SH&data_mode=sample&bundle_id=pbcio-demo-2026-12-01-v1&start=2026-11-02&end=2026-12-01')
  await vi.waitFor(() => expect(host.textContent).toContain('22 行'))
  expect(api.pbcioSampleObservations).toHaveBeenCalledWith('daily', {
    asset_type: 'stock', symbol: '600519.SH', start_date: '2026-11-02', end_date: '2026-12-01',
    bundle_id: 'pbcio-demo-2026-12-01-v1',
  })

  expect(host.textContent).toContain('离线样本研究')
  expect(host.textContent).toContain('sample · synthetic')
  expect(host.textContent).toContain('内置演示数据')
  expect(host.textContent).toContain('2026-12-01')
  expect(host.textContent).toContain('synthetic')
  expect(host.textContent).toContain('无网络 · 无凭据')

  // 任务卡 3.2：证据详情默认收起，首屏不暴露原始 bundle/provider。
  const evidence = [...host.querySelectorAll('details')]
    .find(item => item.querySelector('summary')?.textContent?.includes('样本日线与来源'))
  expect(evidence).toBeTruthy()
  expect(evidence!.hasAttribute('open')).toBe(false)
  expect(visibleText(host)).not.toContain('pbcio.demo.bundle')
  expect(visibleText(host)).not.toContain('pbcio-demo-2026-12-01-v1')

  evidence!.setAttribute('open', '')
  expect(visibleText(host)).toContain('pbcio.demo.bundle')
  expect(visibleText(host)).toContain('pbcio-demo-2026-12-01-v1')

  expect(host.textContent).not.toContain('我的已发布数据')
  expect(publishedDaily).not.toHaveBeenCalled()
  expect(api.pbcioFavorite).not.toHaveBeenCalled()
  expect(getResearchContext()?.filters).toMatchObject({
    data_mode: 'sample',
    bundle_id: 'pbcio-demo-2026-12-01-v1',
    data_origin: 'synthetic',
    network_required: false,
    credential_required: false,
  })
  expect(getResearchContext()?.generation).toBeUndefined()
})

it('keeps index sample diagnostics read-only and honestly degraded', async () => {
  const rows = Array.from({ length: 22 }, (_, index) => ({
    symbol: '000300.SH',
    date: `2026-11-${String(index + 2).padStart(2, '0')}`,
    close: 4000 + index,
    source: 'pbcio.demo.bundle',
    price_basis: 'synthetic',
    currency: 'CNY',
    market: 'CN',
    asset_type: 'index',
  }))
  vi.spyOn(api, 'pbcioSampleObservations').mockResolvedValue({
    schema_version: 1,
    data_mode: 'sample',
    provider_id: 'pbcio.demo.bundle',
    provider_kind: 'bundled_sample',
    snapshot_id: 'pbcio-demo-2026-12-01-v1',
    source: 'pbcio.demo.bundle',
    data_origin: 'synthetic',
    read_only: true,
    dataset: 'daily',
    object: { kind: 'index', id: '000300.SH', market: 'CN', currency: 'CNY' },
    filters: { asset_type: 'index', symbol: '000300.SH', start_date: '2026-11-02', end_date: '2026-12-01' },
    generation: null,
    coverage: { first_date: '2026-11-02', last_date: '2026-12-01', rows: 22, complete: true },
    rows,
    health: { status: 'ready', checksum_matched: true, network_used: false },
  })

  await mount(<Stocks focus="index" />, '/research/indices?market=CN&symbol=000300.SH&data_mode=sample&bundle_id=pbcio-demo-2026-12-01-v1&start=2026-11-02&end=2026-12-01')
  await vi.waitFor(() => expect(host.textContent).toContain('指数样本诊断'))
  expect(api.pbcioSampleObservations).toHaveBeenCalledWith('daily', {
    asset_type: 'index', symbol: '000300.SH', start_date: '2026-11-02', end_date: '2026-12-01',
    bundle_id: 'pbcio-demo-2026-12-01-v1',
  })

  expect(host.textContent).toContain('sample · synthetic')
  expect(host.textContent).toContain('22 行')
  expect(host.textContent).toContain('样本不足')
  expect(host.textContent).not.toContain('恐贪 50')
  expect(api.pbcioIndexAnalysis).not.toHaveBeenCalled()
  expect(api.pbcioIndexRiskMatrix).not.toHaveBeenCalled()
  expect(api.pbcioIndexRelative).not.toHaveBeenCalled()
  expect(api.pbcioFavorite).not.toHaveBeenCalled()
  expect(getResearchContext()?.filters).toMatchObject({
    data_mode: 'sample',
    bundle_id: 'pbcio-demo-2026-12-01-v1',
    data_origin: 'synthetic',
  })
})

it('passes a non-default sample bundle from the URL into the request and query key', async () => {
  const rows = Array.from({ length: 22 }, (_, index) => ({
    symbol: '600519.SH',
    date: `2026-11-${String(index + 2).padStart(2, '0')}`,
    close: 1400 + index,
    volume: 1000 + index,
    source: 'pbcio.other.bundle',
    price_basis: 'synthetic',
    currency: 'CNY',
    market: 'CN',
  }))
  const spy = vi.spyOn(api, 'pbcioSampleObservations').mockResolvedValue({
    schema_version: 1,
    data_mode: 'sample',
    provider_id: 'pbcio.other.bundle',
    provider_kind: 'bundled_sample',
    snapshot_id: 'pbcio-other-bundle-v1',
    source: 'pbcio.other.bundle',
    data_origin: 'synthetic',
    read_only: true,
    dataset: 'daily',
    object: { kind: 'stock', id: '600519.SH', market: 'CN', currency: 'CNY' },
    filters: { asset_type: 'stock', symbol: '600519.SH', start_date: '2026-11-02', end_date: '2026-12-01' },
    generation: null,
    coverage: { first_date: '2026-11-02', last_date: '2026-12-01', rows: 22, complete: true },
    rows,
    health: { status: 'ready', checksum_matched: true, network_used: false },
  })

  await mount(<Stocks />, '/research/stocks?tab=stock&market=CN&symbol=600519.SH&data_mode=sample&bundle_id=pbcio-other-bundle-v1&start=2026-11-02&end=2026-12-01')
  await vi.waitFor(() => expect(spy).toHaveBeenCalled())

  expect(spy).toHaveBeenCalledWith('daily', {
    asset_type: 'stock',
    symbol: '600519.SH',
    start_date: '2026-11-02',
    end_date: '2026-12-01',
    bundle_id: 'pbcio-other-bundle-v1',
  })
  expect(spy).toHaveBeenCalledTimes(1)
})

it('指数根页挂载找指数模块并与页面共用同一候选与研究集', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [
      { symbol: '000300.SH', name: '沪深300', market: 'CN', asset_type: 'index', category: '宽基', currency: 'CNY' },
      { symbol: '000905.SH', name: '中证500', market: 'CN', asset_type: 'index', category: '宽基', currency: 'CNY' },
      { symbol: '399006.SZ', name: '创业板指', market: 'CN', asset_type: 'index', category: '宽基', currency: 'CNY' },
    ],
    total: 3,
  })

  await mount(<IndexResearch />, '/research/indices?market=CN&q=' + encodeURIComponent('宽基'))
  await vi.waitFor(() => expect(host.textContent).toContain('找指数'))

  expect(host.querySelector('[aria-label="找指数"]')).not.toBeNull()
  expect(host.querySelector('[aria-label="检索条件"]')).not.toBeNull()
  expect(host.querySelector('[aria-label="研究集"]')).not.toBeNull()
  expect(host.textContent).toContain('3 个候选')
  expect(host.textContent).toContain('沪深300')
  expect(host.textContent).toContain('已选 0 / 5 个')
  expect(host.textContent).toContain('选满 3 个即可建立研究集')

  // 页面 AI 上下文与页面搜索共用同一 query_id
  const context = getResearchContext()
  expect(String(context?.filters?.query_id || '')).not.toBe('')
  expect(context?.asset_type).toBe('index')
  expect(context?.action_ids).toEqual([])
  expect(String(context?.filters?.candidate_summary)).toContain('候选指数')
})
