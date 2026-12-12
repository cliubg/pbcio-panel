// @vitest-environment jsdom
// 任务卡 UI-OBS-01：样本页三观察（目录空态并存 / 指标卡空白）的独立测试。
// Research.test.tsx 为共享热点不占用，本文件只挂载 Stocks 的样本与目录路径。
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { setResearchContext } from '@/lib/researchContext'
import { Stocks } from './Stocks'

vi.mock('@/components/charts/FinancialPlot', () => ({ FinancialPlot: () => <div>图表占位</div> }))
vi.mock('@/components/stock-analysis/AnalysisKChart', () => ({ AnalysisKChart: () => null }))
vi.mock('@/components/data/FinancialSyncPanel', () => ({ FinancialSyncPanel: () => null }))
vi.mock('@/components/StockPanel', () => ({ StockPanel: () => null }))
vi.mock('@/pages/Dashboard', () => ({ Dashboard: () => null }))
vi.mock('@/components/Toast', () => ({ toast: vi.fn() }))
vi.mock('@/custom/assistant/client', async importOriginal => ({
  ...await importOriginal<typeof import('@/custom/assistant/client')>(),
  fetchAssistantStatus: vi.fn(async () => ({ configured: true, provider: 'test', model: 'test', supports_tools: true })),
}))
vi.mock('@/custom/assistant/store', () => ({
  setPageContext: vi.fn(),
  openAssistant: vi.fn(),
  sendMessage: vi.fn(),
  useAssistantStore: () => ({ sending: false }),
}))

const SAMPLE_URL = '/research/stocks?tab=stock&market=CN&symbol=600519.SH&data_mode=sample&bundle_id=pbcio-demo-2026-12-01-v1&start=2026-11-02&end=2026-12-01&view=price'

// 首尾 1000 → 1034.6：区间收益固定为 +3.46%；中段回撤保证最大回撤非零。
const sampleRows = Array.from({ length: 22 }, (_, index) => {
  const closes = Array.from({ length: 22 }, (_, i) => (i === 2 ? 990 : 1000 + (i * 34.6) / 21))
  return {
    symbol: '600519.SH',
    date: `2026-11-${String(index + 2).padStart(2, '0')}`,
    close: closes[index],
    volume: 1000 + index,
    source: 'pbcio.demo.bundle',
    price_basis: 'synthetic',
    currency: 'CNY',
    market: 'CN',
  }
})

function sampleResponse() {
  return {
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
    rows: sampleRows,
    health: { status: 'ready', checksum_matched: true, network_used: false },
  }
}

let root: Root
let host: HTMLDivElement
let client: QueryClient
let clientWidth: ReturnType<typeof vi.spyOn>

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  // jsdom 无布局，CatalogLayout 以 clientWidth>=864 判定宽屏；给出宽屏值让目录栏可见。
  clientWidth = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1200)
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  vi.spyOn(api, 'pbcioSampleObservations').mockResolvedValue(sampleResponse() as Awaited<ReturnType<typeof api.pbcioSampleObservations>>)
  vi.spyOn(api, 'pbcioCatalog').mockResolvedValue({ items: [], total: 0, categories: [] })
  vi.spyOn(api, 'pbcioObservations').mockResolvedValue({ symbol: '', dataset: '', rows: [], summary: {}, generation: 1 })
  vi.spyOn(api, 'pbcioCoverage').mockResolvedValue({ datasets: [], generation: 1 })
  vi.spyOn(api, 'pbcioTechnical').mockResolvedValue({ levels: { sr: [], pivot: [], extreme: [], boll: [], keltner_s: [], keltner_m: [], keltner_l: [], atr_stop: [], gap: [], fib: [], round: [] }, summary: '', series: {}, dates: [] })
  vi.spyOn(api, 'pbcioSources').mockResolvedValue({ sources: [], routes: {}, schedules: [], generation: 1 })
  vi.spyOn(api, 'pbcioFavorites').mockResolvedValue({ symbols: [] })
  vi.spyOn(api, 'pbcioFavorite').mockResolvedValue({})
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
  setResearchContext(null)
  vi.restoreAllMocks()
  clientWidth.mockRestore()
})

async function mount(component: React.ReactNode, path: string) {
  await act(async () => root.render(<MemoryRouter initialEntries={[path]}><QueryClientProvider client={client}>{component}</QueryClientProvider></MemoryRouter>))
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
}

function metricValue(label: string): Element | null | undefined {
  const labelElement = [...host.querySelectorAll('div')].find(element => element.children.length === 0 && element.textContent === label)
  return labelElement?.nextElementSibling
}

async function expectMetricCardsVisible() {
  await vi.waitFor(() => expect(host.textContent).toContain('22 行'))
  await vi.waitFor(() => expect(metricValue('区间收益')?.textContent).toContain('%'))
  for (const label of ['区间收益', '年化波动', '最大回撤']) {
    const value = metricValue(label)
    expect(value, label).toBeTruthy()
    expect(value!.textContent, label).toMatch(/\d/)
    // 根因守卫：text-base 撞色名会生成 color 规则把文字染成背景色（见 tailwind.config.ts 注释），
    // jsdom 不做绘制，故断言类名而非像素。
    expect(value!.className, label).not.toMatch(/(^|\s)text-base(\s|$)/)
    expect(value!.className, label).toContain('text-[16px]')
  }
  expect(metricValue('区间收益')?.textContent).toBe('+3.46%')
}

it('样本页左栏改为样本语境说明，不再显示目录空态误导文案（UI-OBS-01 ②）', async () => {
  await mount(<Stocks />, SAMPLE_URL)
  await vi.waitFor(() => expect(host.textContent).toContain('22 行'))

  const aside = host.querySelector('aside[aria-label="标的目录"]')
  expect(aside).toBeTruthy()
  expect(aside!.textContent).toContain('样本模式 · 内置演示标的不进目录')
  expect(aside!.textContent).toContain('样本数据不进入标的目录')
  expect(host.textContent).not.toContain('当前筛选没有匹配标的')
  expect(host.textContent).not.toContain('目录 0 项')
  expect(host.textContent).not.toContain('上一页')
})

it('样本页三卡数值连续进入与重采样均可见，且不带 text-base 撞色类（UI-OBS-01 ③）', async () => {
  await mount(<Stocks />, SAMPLE_URL)
  await expectMetricCardsVisible()

  // 重采样：改 start 换查询键后重新进入，三卡数值仍可见。
  await act(async () => root.unmount())
  host.remove()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await mount(<Stocks />, SAMPLE_URL.replace('start=2026-11-02', 'start=2026-11-03'))
  await expectMetricCardsVisible()
})

it('非样本模式目录空态行为不回退（UI-OBS-01 验收 2 回归）', async () => {
  await mount(<Stocks />, '/research/stocks?tab=stock&market=CN')
  await vi.waitFor(() => expect(host.textContent).toContain('当前筛选没有匹配标的'))

  expect(host.textContent).toContain('目录 0 项')
  expect(host.textContent).toContain('上一页')
  expect(host.textContent).not.toContain('样本模式 · 内置演示标的不进目录')
  expect(host.textContent).not.toContain('样本数据不进入标的目录')
})
