// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { getResearchContext, setResearchContext } from '@/lib/researchContext'
import type { MarketEnvironmentResponse } from '@/lib/pbcioTypes'
import { MarketEnvironmentPanel } from './MarketEnvironmentPanel'

const assistantClient = vi.hoisted(() => ({
  status: { configured: true, provider: 'test', model: 'test', supports_tools: true },
}))
const assistantStore = vi.hoisted(() => ({
  setPageContext: vi.fn(),
  openAssistant: vi.fn(),
  sendMessage: vi.fn(),
}))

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

function response(overrides: Partial<MarketEnvironmentResponse> = {}): MarketEnvironmentResponse {
  return {
    schema_version: 1,
    scope_mode: 'standalone',
    environment_id: 'idxme-test',
    snapshot_id: null,
    research_set_revision: null,
    generation: 72,
    requested_as_of: '2026-12-08',
    status: 'partial',
    requested_combinations: [
      { benchmark_symbol: '000300.SH', bond_market: 'CN' },
      { benchmark_symbol: 'SPX.US', bond_market: 'CN' },
    ],
    items: [
      {
        benchmark_symbol: '000300.SH',
        benchmark_name: '沪深300',
        benchmark_market: 'CN',
        role: 'research_object',
        bond_leg: { market: 'CN', label: 'CN10Y', symbol: 'CGB.CN' },
        status: 'ready',
        erp: {
          available: true,
          status: 'ready',
          current_spread_pct: 3.24,
          historical_percentile: 68.5,
          zscore: 0.72,
          pe_input: 13.8,
          earnings_yield_pct: 7.25,
          bond_yield_input: 2.01,
          valuation_date: '2026-11-30',
          bond_observation_date: '2026-12-08',
          sample_count: 180,
          history_start: '2025-01-02',
          history: [
            { valuation_date: '2026-11-30', bond_observation_date: '2026-12-05', spread_pct: 2.8, pe: 14.2, bond_yield_pct: 2.1 },
            { valuation_date: '2026-11-30', bond_observation_date: '2026-12-08', spread_pct: 3.24, pe: 13.8, bond_yield_pct: 2.01 },
          ],
          sources: ['tsp', 'chinabond'],
        },
        fear_greed: {
          available: true,
          status: 'ready',
          score: 62.4,
          label: '贪婪',
          market_observation_date: '2026-12-08',
          bond_observation_date: '2026-12-08',
          previous_bond_observation_date: '2026-11-10',
          observations: 420,
          history_start: '2025-01-02',
          history_change_20d: 4.2,
          components: [
            { key: 'momentum', label: '价格动量', available: true, value: 5.3, unit: '%', score: 71 },
            { key: 'volatility', label: '波动率', available: true, value: 16.2, unit: '%', score: 58 },
            { key: 'strength', label: '价格强度', available: true, value: -8.1, unit: '%', score: 64 },
            { key: 'rsi', label: 'RSI(14)', available: true, value: 61.2, unit: '', score: 61.2 },
            { key: 'safe_haven', label: '避险需求', available: true, value: 2.1, unit: '%', score: 58 },
          ],
          history: [
            { date: '2026-12-05', score: 58.2, label: '中性', components: {} },
            { date: '2026-12-08', score: 62.4, label: '贪婪', components: {} },
          ],
          regime_distribution: [],
          omitted_inputs: [],
          sources: ['tsp', 'chinabond'],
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
      },
      {
        benchmark_symbol: 'SPX.US',
        benchmark_name: '标普500',
        benchmark_market: 'US',
        role: 'research_object',
        bond_leg: { market: 'CN', label: 'CN10Y', symbol: 'CGB.CN' },
        status: 'partial',
        erp: {
          available: true,
          status: 'partial',
          current_spread_pct: 1.18,
          historical_percentile: null,
          zscore: null,
          pe_input: 25.1,
          earnings_yield_pct: 3.98,
          bond_yield_input: 2.01,
          valuation_date: '2026-11-30',
          bond_observation_date: '2026-12-08',
          sample_count: 8,
          history_start: '2026-08-01',
          history: [],
          sources: ['sp500', 'chinabond'],
          reason: '历史样本少于 12 个，当前股债收益差可读但历史分位和 zscore 不可用',
        },
        fear_greed: {
          available: true,
          status: 'partial',
          score: 55.1,
          label: '中性',
          market_observation_date: '2026-12-08',
          bond_observation_date: null,
          previous_bond_observation_date: null,
          observations: 420,
          history_start: '2025-01-02',
          history_change_20d: null,
          components: [
            { key: 'momentum', label: '价格动量', available: true, value: 3.2, unit: '%', score: 65 },
            { key: 'volatility', label: '波动率', available: true, value: 17.1, unit: '%', score: 54 },
            { key: 'strength', label: '价格强度', available: true, value: -4.4, unit: '%', score: 58 },
            { key: 'rsi', label: 'RSI(14)', available: true, value: 52, unit: '', score: 52 },
            { key: 'safe_haven', label: '避险需求', available: false, note: '缺少可对应的债券观察' },
          ],
          history: [
            { date: '2026-12-05', score: 54, label: '中性', components: {} },
            { date: '2026-12-08', score: 55.1, label: '中性', components: {} },
          ],
          regime_distribution: [],
          omitted_inputs: ['safe_haven'],
          sources: ['sp500'],
        },
        inputs: {
          daily: { available: true, source: 'sp500', sources: ['sp500'], first_date: '2025-01-02', latest_date: '2026-12-08', row_count: 420 },
          valuation: { available: true, source: 'sp500', sources: ['sp500'], first_date: '2025-01-31', latest_date: '2026-11-30', row_count: 8 },
          bond: { available: false, source: 'chinabond', sources: [], reason: '缺少与当前日期对应的中债观察' },
        },
        evidence: [
          { evidence_id: 'ev-spx-daily', generation: 72, dataset: 'daily', symbol: 'SPX.US', source: 'sp500', as_of: '2026-12-08', fields: ['date', 'close'] },
          { evidence_id: 'ev-spx-valuation', generation: 72, dataset: 'index_valuation', symbol: 'SPX.US', source: 'sp500', as_of: '2026-11-30', fields: ['date', 'pe'] },
          { evidence_id: 'ev-spx-bond', generation: 72, dataset: 'yield_curve', symbol: 'CGB.CN', source: '', as_of: null, fields: [] },
        ],
        gaps: [
          { panel: 'fear_greed', dataset: 'yield_curve', reason: '避险需求缺少当前与 20 个交易日前可对应的债券观察', last_available_date: null },
        ],
      },
    ],
    warnings: ['1/2 个宽基与债券腿组合存在数据缺口'],
    ...overrides,
  }
}

function visibleText(element: Element): string {
  const clone = element.cloneNode(true) as Element
  for (const details of clone.querySelectorAll('details:not([open])')) {
    const summary = details.querySelector(':scope > summary')
    details.replaceChildren(...(summary ? [summary.cloneNode(true)] : []))
  }
  return clone.textContent ?? ''
}

async function mount(component: React.ReactNode) {
  await act(async () => root.render(
    <MemoryRouter>
      <QueryClientProvider client={client}>{component}</QueryClientProvider>
    </MemoryRouter>,
  ))
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
}

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  assistantClient.status = { configured: true, provider: 'test', model: 'test', supports_tools: true }
  assistantStore.setPageContext.mockClear()
  assistantStore.openAssistant.mockClear()
  assistantStore.sendMessage.mockClear()
  setResearchContext(null)
  vi.spyOn(api, 'pbcioIndexMarketEnvironment').mockResolvedValue(response())
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
  setResearchContext(null)
  vi.restoreAllMocks()
})

it('ME02-T01 requests the default broad set on one bond leg and renders both panels', async () => {
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  expect(api.pbcioIndexMarketEnvironment).toHaveBeenCalledWith(
    ['000300.SH', '000016.SH', '000510.SH', '000905.SH', '000852.SH', '000688.SH', 'SPX.US'],
    ['CN'],
    '2026-12-08',
  )
  expect(host.querySelector('[aria-label="股债收益差"]')).not.toBeNull()
  expect(host.querySelector('[aria-label="PBCIO 简化恐贪指数"]')).not.toBeNull()
  expect(host.textContent).toContain('沪深300')
  expect(host.textContent).toContain('标普500')
})

it('ME02-T02 switches the bond leg without letting the old response replace the new request', async () => {
  vi.mocked(api.pbcioIndexMarketEnvironment)
    .mockResolvedValueOnce(response())
    .mockResolvedValueOnce(response({
      environment_id: 'idxme-us',
      status: 'ready',
      requested_combinations: [{ benchmark_symbol: 'SPX.US', bond_market: 'US' }],
      items: [{
        ...response().items[1],
        bond_leg: { market: 'US', label: 'US10Y', symbol: 'DGS10' },
        status: 'ready',
        erp: { ...response().items[1].erp, status: 'ready', historical_percentile: 42, zscore: -0.4, reason: undefined },
        fear_greed: { ...response().items[1].fear_greed, status: 'ready', bond_observation_date: '2026-12-08', previous_bond_observation_date: '2026-11-10', omitted_inputs: [], components: response().items[1].fear_greed.components.map(component => component.key === 'safe_haven' ? { ...component, available: true, value: 1.4, score: 51, note: undefined } : component), sources: ['sp500', 'us_treasury'] },
        gaps: [],
      }],
      warnings: [],
    }))
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)
  expect(host.textContent).toContain('沪深300')

  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('button')].find(button => button.textContent === '美债 10Y')!.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))

  expect(api.pbcioIndexMarketEnvironment).toHaveBeenLastCalledWith(
    ['000300.SH', '000016.SH', '000510.SH', '000905.SH', '000852.SH', '000688.SH', 'SPX.US'],
    ['US'],
    '2026-12-08',
  )
  expect(host.textContent).not.toContain('沪深300')
  expect(host.textContent).toContain('美债 10Y')
  expect(host.textContent).toContain('标普500')
})

it('ME02-T03 keeps each broad benchmark separate instead of averaging results', async () => {
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  expect(host.textContent).toContain('+3.24%')
  expect(host.textContent).toContain('+1.18%')
  expect(host.textContent).toContain('62.4')
  expect(host.textContent).toContain('55.1')
  const visible = visibleText(host)
  expect(visible).not.toContain('平均差额')
  expect(visible).not.toContain('平均分数')
  expect(visible).not.toContain('全市场差额')
  expect(visible).not.toContain('全市场分数')
})

it('ME02-T04 separates valuation, bond and market dates and preserves missing-date reasons', async () => {
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  expect(host.textContent).toContain('估值观察日')
  expect(host.textContent).toContain('2026-11-30')
  expect(host.textContent).toContain('债券观察日')
  expect(host.textContent).toContain('2026-12-08')
  expect(host.textContent).toContain('行情观察日')
  expect(host.textContent).toContain('债券观察日 —')
  expect(host.textContent).toContain('缺少可对应的债券观察')
})

it('ME02-T05 keeps fear and greed visible when the ERP panel is missing', async () => {
  const missingErp = response()
  missingErp.items[0].erp = {
    ...missingErp.items[0].erp,
    available: false,
    status: 'missing',
    current_spread_pct: null,
    historical_percentile: null,
    zscore: null,
    pe_input: null,
    earnings_yield_pct: null,
    bond_yield_input: null,
    valuation_date: null,
    bond_observation_date: null,
    sample_count: 0,
    history: [],
    sources: [],
    reason: '缺少指数市盈率',
  }
  missingErp.items[0].status = 'partial'
  missingErp.items[0].gaps = [{ panel: 'erp', dataset: 'index_valuation', reason: '缺少指数市盈率', last_available_date: null }]
  vi.mocked(api.pbcioIndexMarketEnvironment).mockResolvedValue(missingErp)

  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  expect(host.textContent).toContain('股债收益差缺失')
  expect(host.textContent).toContain('缺少指数市盈率')
  expect(host.textContent).toContain('62.4')
  expect(host.textContent).toContain('贪婪')
})

it('ME02-T06 marks only safe-haven missing when the bond leg is unavailable', async () => {
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  expect(host.textContent).toContain('部分可用')
  expect(host.textContent).toContain('避险需求')
  expect(host.textContent).toContain('缺少可对应的债券观察')
  expect(host.textContent).toContain('价格动量')
  expect(host.textContent).toContain('RSI(14)')
})

it('ME02-T07 does not invent a fear and greed score for short history', async () => {
  const shortHistory = response()
  shortHistory.items[0].fear_greed = {
    ...shortHistory.items[0].fear_greed,
    available: false,
    status: 'missing',
    score: null,
    label: null,
    market_observation_date: null,
    bond_observation_date: null,
    observations: 42,
    components: [],
    history: [],
    omitted_inputs: ['momentum', 'volatility', 'strength', 'rsi', 'safe_haven'],
    sources: [],
    reason: '至少需要 130 个交易日才能计算恐贪指数',
  }
  shortHistory.items[0].status = 'partial'
  shortHistory.items[0].gaps = [{ panel: 'fear_greed', dataset: 'daily', reason: '至少需要 130 个交易日才能计算恐贪指数', last_available_date: '2026-12-08' }]
  vi.mocked(api.pbcioIndexMarketEnvironment).mockResolvedValue(shortHistory)

  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  expect(host.textContent).toContain('简化恐贪缺失')
  expect(host.textContent).toContain('至少需要 130 个交易日')
  expect(host.textContent).not.toContain('当前分数 62.4')
})

it('ME02-T08 keeps other broad benchmarks while showing the current gap locally', async () => {
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  expect(host.textContent).toContain('1/2 个宽基与债券腿组合存在数据缺口')
  expect(host.textContent).toContain('沪深300')
  expect(host.textContent).toContain('标普500')
  expect(host.querySelector('[aria-label="当前缺口"]')?.textContent).toContain('避险需求缺少当前与 20 个交易日前可对应的债券观察')
})

it('ME02-T09 keeps source and evidence collapsed until opened', async () => {
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  const evidence = host.querySelector<HTMLDetailsElement>('[aria-label="来源、输入状态与证据"]')!
  expect(evidence.open).toBe(false)
  expect(visibleText(host)).not.toContain('index_valuation')
  expect(visibleText(host)).not.toContain('generation')

  evidence.open = true
  await act(async () => evidence.dispatchEvent(new Event('toggle')))
  expect(evidence.textContent).toContain('Tushare')
  expect(evidence.textContent).toContain('2026-11-30')
  expect(evidence.textContent).toContain('ev-valuation')
  expect(evidence.textContent).toContain('generation 72')
})

it('ME02-T10 disables model questions without a model and sends no chat request', async () => {
  assistantClient.status = { configured: false, provider: '', model: '', supports_tools: false }

  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  const questions = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="模型问题"] button')]
  expect(questions).toHaveLength(5)
  expect(questions.every(button => button.disabled)).toBe(true)
  for (const button of questions) await act(async () => button.click())
  expect(assistantStore.openAssistant).not.toHaveBeenCalled()
  expect(assistantStore.sendMessage).not.toHaveBeenCalled()
})

it('ME02-T11 publishes one bounded context from the same response', async () => {
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  expect(getResearchContext()).toMatchObject({
    page: '资产研究 / 指数研究 / 宽基市场环境',
    domain: '资产研究',
    asset_type: 'index',
    dataset: 'market_environment',
    generation: 72,
    action_ids: [],
    filters: {
      market_environment_id: 'idxme-test',
      market_environment_bond_market: 'CN',
      market_environment_benchmarks: '000300.SH,SPX.US',
      ui_state: 'partial',
    },
  })
  expect(getResearchContext()?.filters?.market_environment_summary).toContain('沪深300')
  expect(getResearchContext()?.filters?.market_environment_summary).toContain('3.24')
})

it('ME02-T12 makes all five environment actions clickable without another request', async () => {
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)
  const callsBefore = vi.mocked(api.pbcioIndexMarketEnvironment).mock.calls.length
  const actions = [...host.querySelectorAll<HTMLButtonElement>('[aria-label="环境动作"] button')]
  expect(actions.map(button => button.textContent)).toEqual([
    '查看股债收益差明细',
    '查看恐贪历史',
    '查看来源与证据',
    '查看当前缺口',
    '继续比较对象卡',
  ])

  for (const button of actions) await act(async () => button.click())

  expect(vi.mocked(api.pbcioIndexMarketEnvironment).mock.calls.length).toBe(callsBefore)
  expect(host.querySelector('[aria-label="来源、输入状态与证据"]')?.hasAttribute('open')).toBe(true)
  expect(host.querySelector('[aria-label="当前缺口"]')?.hasAttribute('open')).toBe(true)
})

it('ME02-T13 keeps internal fields and raw errors out of the visible layer', async () => {
  vi.mocked(api.pbcioIndexMarketEnvironment).mockRejectedValue(new Error('capability not available: market_environment'))
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  const visible = visibleText(host)
  expect(visible).toContain('宽基市场环境暂时无法读取')
  expect(visible).toContain('请重试')
  expect(visible).not.toContain('capability not available')
  expect(visible).not.toMatch(/dataset|generation|snapshot_id|research_set_revision|action_id|allowlist|GET|fail closed|Provider/i)
  expect(host.querySelector('[aria-label="市场环境错误技术详情"]')?.textContent).toContain('capability not available')
})

it('ME02-T14 reuses system cards, buttons, labels and theme tokens', async () => {
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  const section = host.querySelector('[aria-label="宽基市场环境"]')!
  expect(section.className).toContain('rounded-card')
  expect(section.className).toContain('bg-surface')
  expect(section.className).toContain('border-border')
  expect(section.className).not.toMatch(/purple|fuchsia/)
  expect(host.querySelector('button[class*="pbcio-button"]')).not.toBeNull()
})

it('maps repeated benchmark and bond query parameters without sending empty values', async () => {
  vi.mocked(api.pbcioIndexMarketEnvironment).mockRestore()
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify(response()), { headers: { 'Content-Type': 'application/json' } }))
  vi.stubGlobal('fetch', fetcher)

  await api.pbcioIndexMarketEnvironment(['000300.SH', 'SPX.US'], ['CN'], '2026-12-08')

  expect(fetcher).toHaveBeenCalledWith(
    '/api/custom/pbcio/index-market-environment?benchmark=000300.SH&benchmark=SPX.US&bond_market=CN&as_of=2026-12-08',
    expect.any(Object),
  )
})

it('keeps the environment section responsive, wrappable and keyboard operable', async () => {
  const originalWidth = window.innerWidth
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: 390 })
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  const section = host.querySelector('[aria-label="宽基市场环境"]')!
  expect(section.querySelector('.grid')?.className).toContain('xl:grid-cols-[1.12fr_.88fr]')
  expect(section.className).not.toContain('w-screen')
  expect(host.querySelector('[aria-label="切换债券腿"]')?.className).toContain('flex-wrap')
  expect(host.querySelector('[aria-label="环境动作"]')?.className).toContain('flex-wrap')
  expect(host.querySelector('[aria-label="模型问题"]')?.className).toContain('flex-wrap')
  expect(host.querySelectorAll('button:not([disabled])').length).toBeGreaterThan(5)
  expect(host.querySelector('select[aria-label="选择查看的宽基"]')).not.toBeNull()
  expect(host.querySelectorAll('table').length).toBeGreaterThan(0)
  expect(host.querySelector('table')?.closest('.overflow-x-auto')).not.toBeNull()

  Object.defineProperty(window, 'innerWidth', { configurable: true, value: originalWidth })
})

it('ME02-T15 excludes joint scatter, trading signals, positioning and P-04 scope', async () => {
  await mount(<MarketEnvironmentPanel asOf="2026-12-08" />)

  const visible = visibleText(host)
  expect(visible).toContain('不输出买入、卖出、仓位或择时建议')
  expect(visible).not.toMatch(/联合散点|象限判断|交易信号|仓位建议|P-04/)
})
