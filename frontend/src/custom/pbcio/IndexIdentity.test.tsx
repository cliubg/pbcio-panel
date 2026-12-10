// @vitest-environment jsdom
// IDX-ALIAS-01 successor 前端矩阵：前端不持有任何别名映射。
// 1) Stocks.tsx 源码无硬编码 alias 常量；2) 旧 URL 由后端 observations 的
// canonical 回读驱动 replace；3) 后端无 canonical 回应时不猜测映射；
// 4) 比较请求原样交后端归一，比较集与 AI 上下文以返回的官方 symbol 为准。
// 研究集（ResearchSet）在当前 main 尚不存在，随 IDX-DISS-01 落地后补测。
import { readFileSync } from 'node:fs'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { Stocks } from './Stocks'
import { getResearchContext } from '@/lib/researchContext'

// jsdom 无 canvas：比较图用桩组件渲染，避免 lightweight-charts 未实现错误
vi.mock('@/components/charts/FinancialPlot', () => ({
  FinancialPlot: () => <div data-testid="comparison-plot" />,
}))

const mocks = vi.hoisted(() => ({
  catalog: vi.fn(),
  observations: vi.fn(),
  technical: vi.fn(),
  compare: vi.fn(),
  coverage: vi.fn(),
  favorite: vi.fn(),
}))
vi.mock('@/lib/api', () => ({
  api: {
    pbcioCatalog: mocks.catalog,
    pbcioObservations: mocks.observations,
    pbcioTechnical: mocks.technical,
    pbcioCompare: mocks.compare,
    pbcioCoverage: mocks.coverage,
    pbcioFavorite: mocks.favorite,
  },
}))

const OFFICIAL = '000300.SH'
const ALIAS = '399300.SZ'
const OFFICIAL_ITEM = {
  symbol: OFFICIAL, name: '沪深300', market: 'CN', asset_type: 'index', category: '宽基',
  currency: 'CNY', source: 'sample', latest_date: '2025-12-05',
}
const CATALOG_RESULT = {
  items: [OFFICIAL_ITEM], total: 1, categories: ['宽基'], exchanges: [], investment_types: [],
  issuer_classification: { total: 0, profiles_available: 0, classification_available: 0, sec_reits: 0, name_reit_labels: 0 },
  canonical_gaps: [],
}

/** 后端是否对别名请求回读出官方 symbol（successor 的唯一归一信号）。 */
let echoCanonical = true

let search = ''
function Probe() {
  const location = useLocation()
  search = location.search
  return null
}

let root: Root | undefined
let qc: QueryClient
const node = document.createElement('div')
document.body.appendChild(node)

const button = (text: string) => [...node.querySelectorAll('button')].find((el) => el.textContent?.trim() === text)

async function render(url = `/research/stocks?tab=index&symbol=${ALIAS}&view=price&start=2026-01-01&end=2026-02-01`) {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  root = createRoot(node)
  await act(async () =>
    root!.render(
      <MemoryRouter initialEntries={[url]}>
        <Probe />
        <QueryClientProvider client={qc}>
          <Stocks />
        </QueryClientProvider>
      </MemoryRouter>,
    ),
  )
}

async function click(text: string) {
  const target = button(text)
  expect(target).toBeTruthy()
  await act(async () => target!.click())
}

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  Object.values(mocks).forEach((fn) => fn.mockReset())
  echoCanonical = true
  mocks.catalog.mockResolvedValue(CATALOG_RESULT)
  mocks.observations.mockImplementation((_dataset: string, params: { symbol?: string } = {}) =>
    Promise.resolve({
      symbol: echoCanonical && params.symbol === ALIAS ? OFFICIAL : params.symbol,
      rows: [], summary: {}, generation: 1,
    }))
  mocks.technical.mockResolvedValue({ levels: {}, summary: '', series: {}, dates: [] })
  mocks.compare.mockResolvedValue({
    series: [{ symbol: OFFICIAL, points: [{ date: '2025-11-03', value: 100 }, { date: '2025-11-04', value: 101 }] }],
  })
  mocks.coverage.mockResolvedValue({ generation: 1 })
  mocks.favorite.mockResolvedValue({})
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
    new Response(JSON.stringify({ configured: false }), { status: 200, headers: { 'content-type': 'application/json' } }),
  ))
  search = ''
})

afterEach(() => {
  act(() => root?.unmount())
  root = undefined
  qc?.clear()
  node.innerHTML = ''
  vi.unstubAllGlobals()
})

it('keeps no hardcoded alias mapping in the Stocks source', () => {
  const source = readFileSync('src/custom/pbcio/Stocks.tsx', 'utf8')
  expect(source).not.toContain('399300.SZ')
  expect(source).not.toContain('canonicalEntrySymbol')
  expect(source).not.toContain('normalizeCompareSymbols')
  expect(source).not.toContain('LEGACY_INDEX_SYMBOL_ALIASES')
})

it('replaces the legacy URL only after the backend returns the canonical symbol', async () => {
  await render()
  await vi.waitFor(() => expect(new URLSearchParams(search).get('symbol')).toBe(OFFICIAL))
  const params = new URLSearchParams(search)
  expect(params.get('tab')).toBe('index')
  expect(params.get('view')).toBe('price')
  expect(params.get('start')).toBe('2026-01-01')
  expect(params.get('end')).toBe('2026-02-01')
  expect(search).not.toContain(ALIAS)
  expect(node.textContent).not.toContain(ALIAS)
  expect(node.textContent).toContain(OFFICIAL)
  expect(getResearchContext()?.symbol).toBe(OFFICIAL)
})

it('keeps the URL untouched when the backend does not return a canonical symbol', async () => {
  echoCanonical = false
  await render()
  await act(async () => Promise.resolve())
  expect(new URLSearchParams(search).get('symbol')).toBe(ALIAS)
  expect(button('配置模型后分析')).toBeTruthy()
})

it('lets the backend dedupe the compare request and rewrites the set from its official symbols', async () => {
  echoCanonical = false
  await render()

  // 别名先进比较集（后端尚未给出 canonical 回应 → 不猜测）
  await click('加入比较')
  expect((button('比较共同区间') as HTMLButtonElement).disabled).toBe(true)

  // 展开目录（jsdom 无宽度 → 移动端折叠态），再选择官方对象（目录由后端返回官方行）
  await click('展开标的目录')
  let officialRow: HTMLButtonElement | undefined
  await vi.waitFor(() => {
    officialRow = [...node.querySelectorAll<HTMLButtonElement>('button')]
      .find(el => el.textContent?.includes(OFFICIAL) && String(el.className).includes('pbcio-catalog-item'))
    expect(officialRow).toBeTruthy()
  })
  await act(async () => officialRow!.click())
  await click('加入比较')

  // 原始比较集同时含两个代码，长度 2 放行；请求原样交给后端归一
  expect((button('比较共同区间') as HTMLButtonElement).disabled).toBe(false)
  await click('比较共同区间')
  await vi.waitFor(() => expect(mocks.compare).toHaveBeenCalledTimes(1))
  expect(mocks.compare.mock.calls[0][0]).toEqual([ALIAS, OFFICIAL])

  // 成功后比较集与 AI 上下文只保留后端返回的官方对象，且不重复
  await vi.waitFor(() => expect(node.textContent).not.toContain(ALIAS))
  expect(node.textContent).toContain(OFFICIAL)
  expect(getResearchContext()?.symbols).toEqual([OFFICIAL])
})
