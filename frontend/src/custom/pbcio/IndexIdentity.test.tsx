// @vitest-environment jsdom
// IDX-ALIAS-01 前端矩阵：旧 URL 归一、页面/比较集/AI 上下文只出现官方代码。
// 研究集（ResearchSet）在当前 main 尚不存在，其读取合并随 IDX-DISS-01 落地后按同一契约补测。
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { Stocks, canStartNormalizedComparison, canonicalEntrySymbol, normalizeCompareSymbols } from './Stocks'
import { getResearchContext } from '@/lib/researchContext'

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

async function render() {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  root = createRoot(node)
  await act(async () =>
    root!.render(
      <MemoryRouter initialEntries={[`/research/stocks?tab=index&symbol=${ALIAS}&view=price&start=2026-01-01&end=2026-02-01`]}>
        <Probe />
        <QueryClientProvider client={qc}>
          <Stocks />
        </QueryClientProvider>
      </MemoryRouter>,
    ),
  )
}

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  Object.values(mocks).forEach((fn) => fn.mockReset())
  mocks.catalog.mockResolvedValue(CATALOG_RESULT)
  mocks.observations.mockResolvedValue({ rows: [], summary: {}, generation: 1 })
  mocks.technical.mockResolvedValue({ levels: {}, summary: '', series: {}, dates: [] })
  mocks.compare.mockResolvedValue({ series: [], reason: '没有共同的有效交易日' })
  mocks.coverage.mockResolvedValue({ generation: 1 })
  mocks.favorite.mockResolvedValue({})
  // 无模型场景：助手状态返回未配置，归一化必须照常生效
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

it('replaces the legacy symbol query param in place and keeps the other params', async () => {
  await render()
  const params = new URLSearchParams(search)
  expect(params.get('symbol')).toBe(OFFICIAL)
  expect(params.get('tab')).toBe('index')
  expect(params.get('view')).toBe('price')
  expect(params.get('start')).toBe('2026-01-01')
  expect(params.get('end')).toBe('2026-02-01')
  expect(search).not.toContain(ALIAS)
  // canonical 入参不再触发替换 → 无重定向循环
  expect(canonicalEntrySymbol(OFFICIAL)).toBe(OFFICIAL)
})

it('keeps the visible page, comparison set and AI context on the official symbol only', async () => {
  await render()
  expect(node.textContent).not.toContain(ALIAS)
  expect(node.textContent).toContain(OFFICIAL)

  const context = getResearchContext()
  expect(context?.symbol).toBe(OFFICIAL)
  expect(normalizeCompareSymbols(context?.symbols ?? [])).not.toContain(ALIAS)

  await act(async () => button('加入比较')!.click())
  expect(node.textContent).toContain(OFFICIAL)
  expect(node.textContent).not.toContain(ALIAS)
})

it('applies normalization while no model is configured', async () => {
  await render()
  expect(button('配置模型后分析')).toBeTruthy()
  expect(new URLSearchParams(search).get('symbol')).toBe(OFFICIAL)
  expect(getResearchContext()?.symbol).toBe(OFFICIAL)
})

it('deduplicates compare selections that contain both historical codes', () => {
  expect(normalizeCompareSymbols([ALIAS, OFFICIAL])).toEqual([OFFICIAL])
  expect(normalizeCompareSymbols([OFFICIAL, ALIAS])).toEqual([OFFICIAL])
  expect(normalizeCompareSymbols([ALIAS, '000905.SH', OFFICIAL])).toEqual([OFFICIAL, '000905.SH'])
  expect(canonicalEntrySymbol(ALIAS)).toBe(OFFICIAL)
  expect(canonicalEntrySymbol('000905.SH')).toBe('000905.SH')
})

it('keeps the comparison button disabled when the selection dedupes to one object', async () => {
  // 边界：原始选择含别名+官方（长度 2），归一后只剩一个对象 → 不得发起双对象比较
  expect(normalizeCompareSymbols([ALIAS, OFFICIAL])).toEqual([OFFICIAL])
  expect(canStartNormalizedComparison([ALIAS, OFFICIAL])).toBe(false)
  expect(canStartNormalizedComparison([OFFICIAL, '000905.SH'])).toBe(true)

  await render()
  await act(async () => button('加入比较')!.click())
  const compareButton = button('比较共同区间')!
  expect(compareButton).toBeTruthy()
  expect((compareButton as HTMLButtonElement).disabled).toBe(true)
  expect(mocks.compare).not.toHaveBeenCalled()
  expect(node.textContent).not.toContain(ALIAS)
})
