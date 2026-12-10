// @vitest-environment jsdom
// IDX-ALIAS-01 successor 前端矩阵（fail closed 版）：
// 1) Stocks.tsx 源码无硬编码别名常量；
// 2) 旧 URL 只在后端 observations 回读出 canonical symbol 后 replace；
// 3) 后端未回读 canonical 前，别名不得进入比较集或页面 AI 上下文；
// 4) 比较请求原样交后端归一，成功后以后端返回的官方 symbol 为准；
// 5) compare 空结果清空比较集，失败时只保留后端已确认对象；
// 6) 新旧指数路由在 loading/error/empty/非同码状态下均从首次渲染起 fail closed。
// 研究集（ResearchSet）在当前 main 尚不存在，随 IDX-DISS-01 落地后补测。
import { readFileSync } from 'node:fs'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { IndexResearch, Stocks } from './Stocks'
import { getResearchContext } from '@/lib/researchContext'

// jsdom 无 canvas：比较图用桩组件渲染，避免 lightweight-charts 未实现错误
vi.mock('@/components/charts/FinancialPlot', () => ({
  FinancialPlot: () => <div data-testid="comparison-plot" />,
}))
vi.mock('./IndexAnalysisPanel', () => ({
  IndexAnalysisPanel: () => <div data-testid="index-analysis" />,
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
const OTHER = '000905.SH'
const ALIAS = '399300.SZ'
const OFFICIAL_ITEM = {
  symbol: OFFICIAL, name: '沪深300', market: 'CN', asset_type: 'index', category: '宽基',
  currency: 'CNY', source: 'sample', latest_date: '2025-12-05',
}
const OTHER_ITEM = {
  symbol: OTHER, name: '中证500', market: 'CN', asset_type: 'index', category: '宽基',
  currency: 'CNY', source: 'sample', latest_date: '2025-12-05',
}
const CATALOG_RESULT = {
  items: [OFFICIAL_ITEM, OTHER_ITEM], total: 2, categories: ['宽基'], exchanges: [], investment_types: [],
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
const context = () => getResearchContext()

async function render(
  url = `/research/stocks?tab=index&symbol=${ALIAS}&view=price&start=2026-01-01&end=2026-02-01`,
  focus?: 'index',
  component: 'stocks' | 'index' = 'stocks',
) {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  root = createRoot(node)
  const page = component === 'index' ? <IndexResearch /> : <Stocks focus={focus} />
  await act(async () =>
    root!.render(
      <MemoryRouter initialEntries={[url]}>
        <Probe />
        <QueryClientProvider client={qc}>
          {page}
        </QueryClientProvider>
      </MemoryRouter>,
    ),
  )
  // Flush the initial render and effect pass before tests inspect query/context state.
  await act(async () => {})
}

async function waitForCanonicalPage() {
  await vi.waitFor(() =>
    expect(new URLSearchParams(search).get('symbol')).toBe(OFFICIAL)
  )
  await vi.waitFor(() => expect(context()?.symbol).toBe(OFFICIAL))
  await vi.waitFor(() => expect(button('加入比较')).toBeTruthy())
}

async function click(text: string) {
  let target: HTMLButtonElement | undefined
  await vi.waitFor(() => {
    target = button(text)
    expect(target).toBeTruthy()
  })
  await act(async () => target!.click())
}

async function selectFromCatalog(symbol: string) {
  await click('展开标的目录')
  let row: HTMLButtonElement | undefined
  await vi.waitFor(() => {
    row = [...node.querySelectorAll<HTMLButtonElement>('button')]
      .find(el => el.textContent?.includes(symbol) && String(el.className).includes('pbcio-catalog-item'))
    expect(row).toBeTruthy()
  })
  await act(async () => row!.click())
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
    series: [
      { symbol: OFFICIAL, points: [{ date: '2025-11-03', value: 100 }, { date: '2025-11-04', value: 101 }] },
      { symbol: OTHER, points: [{ date: '2025-11-03', value: 100 }, { date: '2025-11-04', value: 99 }] },
    ],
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
  await render(`/research/indices?tab=index&market=CN&symbol=${ALIAS}&view=price&start=2026-01-01&end=2026-02-01`, undefined, 'index')
  await waitForCanonicalPage()
  const params = new URLSearchParams(search)
  expect(params.get('tab')).toBe('index')
  expect(params.get('view')).toBe('price')
  expect(params.get('start')).toBe('2026-01-01')
  expect(params.get('end')).toBe('2026-02-01')
  expect(search).not.toContain(ALIAS)
  expect(node.textContent).not.toContain(ALIAS)
  expect(context()?.symbol).toBe(OFFICIAL)
  expect(node.querySelector('[data-testid="index-analysis"]')).toBeTruthy()
  expect(button('加入关注')).toBeTruthy()
  await click('加入关注')
  expect(mocks.favorite).toHaveBeenCalledWith(OFFICIAL, true)
})

it('blocks the alias on the real legacy route from the first render', async () => {
  echoCanonical = false
  await render()
  expect(new URLSearchParams(search).get('symbol')).toBe(ALIAS)
  expect(node.textContent).not.toContain(ALIAS)
  expect(node.querySelector('[data-testid="index-analysis"]')).toBeNull()
  expect(button('加入关注')).toBeUndefined()
  expect(mocks.favorite).not.toHaveBeenCalled()
  expect((button('加入比较') as HTMLButtonElement | undefined)?.disabled ?? true).toBe(true)
  expect(context()?.symbol).toBeUndefined()
  expect(context()?.symbols ?? []).not.toContain(ALIAS)
  expect(button('配置模型后分析')).toBeTruthy()
})

it('blocks the alias on the real new index route from the first render', async () => {
  echoCanonical = false
  await render(`/research/indices?market=CN&symbol=${ALIAS}&view=price&start=2026-01-01&end=2026-02-01`, undefined, 'index')
  expect(new URLSearchParams(search).get('symbol')).toBe(ALIAS)
  expect(node.textContent).not.toContain(ALIAS)
  expect(node.querySelector('[data-testid="index-analysis"]')).toBeNull()
  expect(button('加入关注')).toBeUndefined()
  expect(mocks.favorite).not.toHaveBeenCalled()
  expect((button('加入比较') as HTMLButtonElement | undefined)?.disabled ?? true).toBe(true)
  expect(context()?.symbol).toBeUndefined()
})

it('fails closed while the catalog is still loading', async () => {
  mocks.catalog.mockImplementation(() => new Promise(() => {}))
  await render()
  expect(node.textContent).not.toContain(ALIAS)
  expect(node.textContent).toContain('正在确认研究对象')
  expect(button('加入关注')).toBeUndefined()
  expect(mocks.favorite).not.toHaveBeenCalled()
})

it('fails closed when the catalog request errors', async () => {
  mocks.catalog.mockRejectedValue(new Error('目录服务不可用'))
  await render()
  expect(node.textContent).not.toContain(ALIAS)
  await vi.waitFor(() => expect(node.textContent).toContain('暂时无法确认研究对象'))
  expect(button('加入关注')).toBeUndefined()
  expect(mocks.favorite).not.toHaveBeenCalled()
})

it('fails closed when the catalog returns an empty result', async () => {
  mocks.catalog.mockResolvedValue({ ...CATALOG_RESULT, items: [], total: 0 })
  await render()
  expect(node.textContent).not.toContain(ALIAS)
  await vi.waitFor(() => expect(node.textContent).toContain('目录没有返回可确认的研究对象'))
  expect(button('加入关注')).toBeUndefined()
  expect(mocks.favorite).not.toHaveBeenCalled()
})

it('accepts selections and publishes AI context only after the backend confirms the official symbol', async () => {
  await render()
  await waitForCanonicalPage()
  expect((button('加入比较') as HTMLButtonElement).disabled).toBe(false)

  await click('加入比较')
  expect(context()?.symbols).toEqual([OFFICIAL])
  expect(node.textContent).not.toContain(ALIAS)
})

it('sends the raw selection and adopts the official symbols returned by the backend', async () => {
  await render()
  await waitForCanonicalPage()
  await click('加入比较')
  await selectFromCatalog(OTHER)
  // 等后端目录按新代码确认身份（fail closed：确认前按钮禁用）
  await vi.waitFor(() => expect((button('加入比较') as HTMLButtonElement).disabled).toBe(false))
  await click('加入比较')
  await vi.waitFor(() => expect((button('比较共同区间') as HTMLButtonElement).disabled).toBe(false))

  await click('比较共同区间')
  await vi.waitFor(() => expect(mocks.compare).toHaveBeenCalledTimes(1))
  expect(mocks.compare.mock.calls[0][0]).toEqual([OFFICIAL, OTHER])
  await vi.waitFor(() => expect(context()?.symbols).toEqual([OFFICIAL, OTHER]))
  expect(node.textContent).not.toContain(ALIAS)
  // 当前详情对象已切换为目录选中的官方代码，绝不是别名
  expect(context()?.symbol).toBe(OTHER)
  expect(context()?.symbol).not.toBe(ALIAS)
})

it('clears the compare set when the backend returns an empty result', async () => {
  mocks.compare.mockResolvedValue({ series: [], reason: '没有共同的有效交易日' })
  await render()
  await waitForCanonicalPage()
  await click('加入比较')
  await selectFromCatalog(OTHER)
  // 等后端目录按新代码确认身份（fail closed：确认前按钮禁用）
  await vi.waitFor(() => expect((button('加入比较') as HTMLButtonElement).disabled).toBe(false))
  await click('加入比较')
  expect(context()?.symbols).toEqual([OFFICIAL, OTHER])

  await click('比较共同区间')
  await vi.waitFor(() => expect(mocks.compare).toHaveBeenCalledTimes(1))
  // 空结果也以后端为准清空，不留下未归一状态
  await vi.waitFor(() => expect(context()?.symbols).toEqual([]))
  expect(node.textContent).not.toContain(ALIAS)
})

it('keeps only backend-confirmed objects when the compare request fails', async () => {
  mocks.compare.mockRejectedValue(new Error('比较服务暂时不可用'))
  await render()
  await waitForCanonicalPage()
  await click('加入比较')
  await selectFromCatalog(OTHER)
  // 等后端目录按新代码确认身份（fail closed：确认前按钮禁用）
  await vi.waitFor(() => expect((button('加入比较') as HTMLButtonElement).disabled).toBe(false))
  await click('加入比较')

  await click('比较共同区间')
  await vi.waitFor(() => expect(mocks.compare).toHaveBeenCalledTimes(1))
  // 两个对象都经过后端确认 → 保留；任何未归一条目会被过滤（别名结构上进不来）
  await vi.waitFor(() => expect(context()?.symbols).toEqual([OFFICIAL, OTHER]))
  expect(context()?.symbols).not.toContain(ALIAS)
  expect(node.textContent).not.toContain(ALIAS)
})
