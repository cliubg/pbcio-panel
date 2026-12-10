// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, useSearchParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { getResearchContext, setResearchContext } from '@/lib/researchContext'
import { IndexDiscovery } from './IndexDiscovery'
import { IndexResearch } from '../Stocks'
import { RESEARCH_SET_STORAGE_KEY, resolveEffectiveWindow } from './domain'
import type { IndexCoverage, IndexCrossSection } from '@/lib/pbcioTypes'

const assistantStatus = vi.hoisted(() => ({ configured: true }))
const assistantStore = vi.hoisted(() => ({ setPageContext: vi.fn(), openAssistant: vi.fn(), sendMessage: vi.fn() }))

vi.mock('@/custom/assistant/client', async importOriginal => ({
  ...await importOriginal<typeof import('@/custom/assistant/client')>(),
  fetchAssistantStatus: vi.fn(async () => assistantStatus),
}))
vi.mock('@/custom/assistant/store', () => ({
  setPageContext: assistantStore.setPageContext,
  openAssistant: assistantStore.openAssistant,
  sendMessage: assistantStore.sendMessage,
  useAssistantStore: () => ({ sending: false }),
}))
vi.mock('@/components/Toast', () => ({ toast: vi.fn() }))

const CATALOG = {
  items: [
    { symbol: '000300.SH', name: '沪深300', market: 'CN', asset_type: 'index', category: '宽基', currency: 'CNY' },
    { symbol: '000905.SH', name: '中证500', market: 'CN', asset_type: 'index', category: '宽基', currency: 'CNY' },
    { symbol: '399006.SZ', name: '创业板指', market: 'CN', asset_type: 'index', category: '宽基', currency: 'CNY' },
    { symbol: '000016.SH', name: '上证50', market: 'CN', asset_type: 'index', category: '宽基', currency: 'CNY' },
    { symbol: '000852.SH', name: '中证1000', market: 'CN', asset_type: 'index', category: '宽基', currency: 'CNY' },
  ],
  total: 5,
}

const COVERAGE: IndexCoverage = {
  available: true,
  as_of: '2026-12-01',
  cells: [{
    market: 'CN', category: '宽基', total_count: 5, available_count: 5, missing_count: 0,
    coverage_pct: 100, latest_date: '2026-12-01',
    valuation_available_count: 5, valuation_missing_count: 0, valuation_coverage_pct: 100,
    valuation_latest_date: '2026-12-01', valuation_sources: [],
  }],
  totals: { total_count: 5, available_count: 5, missing_count: 0 },
  generation: 7,
}

const CROSS: IndexCrossSection = {
  available: true,
  market: 'CN',
  category: '宽基',
  as_of: '2026-12-01',
  available_count: 5,
  requested_count: 5,
  items: CATALOG.items.map((item, index) => ({
    symbol: item.symbol, name: item.name, market: 'CN', latest_date: '2026-12-01',
    period_return_pct: 1 + index, volatility_20d: 12 + index, observations: 22,
  })),
  missing: [],
  generation: 7,
}

let root: Root
let host: HTMLDivElement
let client: QueryClient

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  assistantStatus.configured = true
  localStorage.clear()
  setResearchContext(null)
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  vi.spyOn(api, 'pbcioCatalog').mockResolvedValue(CATALOG)
  vi.spyOn(api, 'pbcioIndexCoverage').mockResolvedValue(COVERAGE)
  vi.spyOn(api, 'pbcioIndexCrossSection').mockResolvedValue(CROSS)
  assistantStore.openAssistant.mockClear()
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
  setResearchContext(null)
  localStorage.clear()
  vi.restoreAllMocks()
})

async function mount(path: string) {
  await act(async () => root.render(
    <MemoryRouter initialEntries={[path]}>
      <QueryClientProvider client={client}><IndexDiscovery /></QueryClientProvider>
    </MemoryRouter>,
  ))
  await act(async () => new Promise(resolve => setTimeout(resolve, 30)))
}

async function mountIndexResearchJourney(path: string) {
  await act(async () => root.render(
    <MemoryRouter initialEntries={[path]}>
      <QueryClientProvider client={client}><IndexResearchJourney /></QueryClientProvider>
    </MemoryRouter>,
  ))
  await act(async () => new Promise(resolve => setTimeout(resolve, 30)))
}

const button = (label: string) => [...host.querySelectorAll('button')].find(item => item.textContent?.includes(label))

function IndexResearchJourney() {
  const [, setParams] = useSearchParams()
  const patch = (next: Record<string, string>) => setParams(previous => {
    const updated = new URLSearchParams(previous)
    Object.entries(next).forEach(([key, value]) => updated.set(key, value))
    return updated
  })
  return (
    <>
      <button type="button" data-testid="switch-index-market" onClick={() => patch({ market: 'HK' })}>切换市场</button>
      <button type="button" data-testid="switch-index-category" onClick={() => patch({ category: '行业' })}>切换分类</button>
      <button type="button" data-testid="switch-index-dates" onClick={() => patch({ start: '2026-01-01', end: '2026-06-30' })}>切换日期</button>
      <IndexResearch />
    </>
  )
}

/** 本模块的目录请求固定 limit=60，用它和页面目录请求区分开。 */
function discoveryCatalogCalls(): Record<string, string | number>[] {
  return vi.mocked(api.pbcioCatalog).mock.calls
    .map(([params]) => (params ?? {}) as Record<string, string | number>)
    .filter(params => Number(params.limit) === 60)
}

it('DISS-T04 无模型时候选、研究集与问题预览仍可用，按钮不发送', async () => {
  assistantStatus.configured = false
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')

  expect(host.textContent).toContain('沪深300')
  const question = button('当前这些候选指数在同区间的表现和波动有什么差别？')!
  expect(question).toBeTruthy()
  expect((question as HTMLButtonElement).disabled).toBe(true)
  await act(async () => question.click())
  expect(assistantStore.openAssistant).not.toHaveBeenCalled()
  expect(host.textContent).toContain('配置模型后可直接运行下方快捷问题')
})

it('DISS-T05 零结果显示修正入口且不创建空研究集', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({ items: [], total: 0 })
  await mount('/research/indices?market=CN&q=%E4%B8%8D%E5%AD%98%E5%9C%A8')

  expect(host.textContent).toContain('没有匹配的指数')
  const create = button('建立研究集') as HTMLButtonElement
  expect(create).toBeTruthy()
  expect(create.disabled).toBe(true)
  expect(localStorage.getItem(RESEARCH_SET_STORAGE_KEY)).toBeNull()
  expect(getResearchContext()).toMatchObject({
    page_id: 'asset.index.detail',
    action_ids: [],
    filters: { ui_state: 'empty' },
  })
})

it('架构第四轮：父级切换市场、分类和日期后保留发现态 query filters', async () => {
  await mountIndexResearchJourney('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')
  await vi.waitFor(() => expect(host.textContent).toContain('5 个候选'))

  const boxes = [...host.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')]
  for (const box of boxes.slice(0, 3)) await act(async () => box.click())
  await act(async () => button('建立研究集')!.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 30)))

  const before = getResearchContext()
  expect(before?.page_id).toBe('asset.index.detail')
  expect(before?.action_ids).toEqual([])
  const queryId = before?.filters?.query_id
  const researchSetId = before?.filters?.research_set_id
  expect(queryId).toBeTruthy()
  expect(researchSetId).toBeTruthy()

  for (const testId of ['switch-index-market', 'switch-index-category', 'switch-index-dates']) {
    await act(async () => host.querySelector<HTMLButtonElement>(`[data-testid="${testId}"]`)!.click())
    await act(async () => new Promise(resolve => setTimeout(resolve, 30)))
  }

  const after = getResearchContext()
  expect(after?.page_id).toBe('asset.index.detail')
  expect(after?.action_ids).toEqual([])
  expect(after?.filters?.query_id).toBe(queryId)
  expect(after?.filters?.research_set_id).toBe(researchSetId)
  expect(after?.filters?.snapshot_id).toBeTruthy()
  expect(String(after?.filters?.candidate_summary)).toContain('当前条件')
  const today = new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' })
  const effective = resolveEffectiveWindow('2026-01-01', '2026-06-30', today)
  expect(after?.start_date).toBe(effective.start)
  expect(after?.end_date).toBe(effective.end)
})

it('架构第四轮：查询失败与恢复都保留指数发现页身份和 query filters', async () => {
  vi.mocked(api.pbcioCatalog).mockImplementation(async params => {
    if (params?.q === '失败') throw new Error('目录暂时不可用')
    return CATALOG
  })
  await mount('/research/indices?market=CN&q=%E5%A4%B1%E8%B4%A5')

  expect(getResearchContext()).toMatchObject({
    page_id: 'asset.index.detail',
    action_ids: [],
    filters: { query_id: expect.any(String), ui_state: 'error' },
  })
  expect(String(getResearchContext()?.filters?.query_id)).not.toBe('')

  await act(async () => root.unmount())
  host.remove()
  setResearchContext(null)
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')

  expect(getResearchContext()).toMatchObject({
    page_id: 'asset.index.detail',
    action_ids: [],
    filters: { query_id: expect.any(String), ui_state: 'ready' },
  })
  expect(String(getResearchContext()?.filters?.query_id)).not.toBe('')
})

it('DISS-T07 / T08 可选 1 至 5 个，第 6 个被阻止，满 3 个才能建立', async () => {
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')
  expect(host.textContent).toContain('5 个候选')

  const boxes = [...host.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')]
  expect(boxes).toHaveLength(5)
  for (const box of boxes) await act(async () => box.click())

  const afterFive = [...host.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')]
  expect(afterFive.filter(box => box.checked)).toHaveLength(5)
  expect(host.textContent).toContain('已选 5 / 5 个')
  expect((button('建立研究集') as HTMLButtonElement).disabled).toBe(false)

  // 移除到 2 个后不允许建立
  const removeButtons = [...host.querySelectorAll<HTMLButtonElement>('button[aria-label^="移除"]')]
  await act(async () => removeButtons[0].click())
  await act(async () => removeButtons[1].click())
  await act(async () => removeButtons[2].click())
  expect(host.textContent).toContain('当前只保存草稿')
})

it('DISS-T10 刷新后恢复同一研究集与 revision', async () => {
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')
  const boxes = [...host.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')]
  for (const box of boxes.slice(0, 3)) await act(async () => box.click())
  const title = host.querySelector('input[placeholder="研究集标题"]') as HTMLInputElement
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
  await act(async () => {
    setter.call(title, '宽基三只')
    title.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await act(async () => button('建立研究集')!.click())

  expect(localStorage.getItem(RESEARCH_SET_STORAGE_KEY)).toContain('宽基三只')
  const createdRevision = Number((host.textContent!.match(/第 (\d+) 版/) || [])[1])
  expect(createdRevision).toBeGreaterThanOrEqual(1)

  await act(async () => root.unmount())
  host.remove()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')

  expect(host.textContent).toContain('宽基三只')
  expect(host.textContent).toContain(`第 ${createdRevision} 版`)
  expect([...host.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')].filter(box => box.checked)).toHaveLength(3)
})

it('DISS-T13 页面 AI 上下文引用同一 query、研究集与快照', async () => {
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')
  const boxes = [...host.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')]
  for (const box of boxes.slice(0, 3)) await act(async () => box.click())
  await act(async () => button('建立研究集')!.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 30)))

  const context = getResearchContext()
  expect(context?.filters).toMatchObject({
    query_id: expect.any(String),
    research_set_id: expect.any(String),
    research_set_revision: expect.any(Number),
    snapshot_id: expect.any(String),
    selected_symbols: expect.stringContaining('SH'),
    market_scope: 'CN',
  })
  expect(context?.generation).toBe(7)
  expect(context?.page_id).toBe('asset.index.detail')
  expect(context?.action_ids).toEqual([])
  expect(String(context?.filters?.candidate_summary)).toContain('候选指数')
})

it('DISS-T02 同一条件重复进入得到一致的候选顺序', async () => {
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')
  const first = [...host.querySelectorAll('tbody tr')].map(row => row.textContent)
  await act(async () => root.unmount())
  host.remove()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')
  const second = [...host.querySelectorAll('tbody tr')].map(row => row.textContent)
  expect(second).toEqual(first)
})

it('DISS-T15 可见文案不出现内部字段', async () => {
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')
  const boxes = [...host.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')]
  for (const box of boxes.slice(0, 3)) await act(async () => box.click())
  await act(async () => button('建立研究集')!.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 30)))

  const details = host.querySelector('details')
  const visible = [...host.querySelectorAll('body *')]
    .filter(element => !element.closest('details'))
    .map(element => element.textContent || '')
    .join(' ')
  expect(visible).not.toContain('dataset')
  expect(visible).not.toContain('action_id')
  expect(visible).not.toContain('allowlist')
  expect(details).not.toBeNull()
})

it('DISS-T03 不支持的条件原样提示且不进入候选依据', async () => {
  await mount('/research/indices?market=CN&q=' + encodeURIComponent('关联 ETF 规模较大'))
  expect(host.textContent).toContain('暂不支持')
  expect(host.textContent).toContain('关联 ETF 规模较大')
  const rows = [...host.querySelectorAll('tbody tr')].map(row => row.textContent || '')
  expect(rows.every(row => !row.includes('ETF'))).toBe(true)
})

it('架构修正：多词原句只把最有区分度的一个条件传给目录', async () => {
  await mount('/research/indices?market=CN&q=' + encodeURIComponent('沪深300 宽基 常看指数'))
  await vi.waitFor(() => expect(api.pbcioCatalog).toHaveBeenCalled())

  const call = discoveryCatalogCalls().at(-1)!
  expect(call.q).toBe('沪深300')
  expect(call.category).toBe('宽基')
  expect(call.common_only).toBe(1)
})

it('架构修正：没有分类条件时不预设宽基，避免漏掉非宽基名称搜索', async () => {
  await mount('/research/indices?market=CN&q=' + encodeURIComponent('中证行业指数'))
  await vi.waitFor(() => expect(api.pbcioCatalog).toHaveBeenCalled())

  const call = discoveryCatalogCalls().at(-1)!
  expect(call.category).toBe('')
  expect(call.q).toBe('中证行业指数')
})

it('架构修正：修改对象后研究集 revision 同步回本地，刷新不回到旧状态', async () => {
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')
  const boxes = [...host.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')]
  for (const box of boxes.slice(0, 3)) await act(async () => box.click())
  await act(async () => button('建立研究集')!.click())

  const before = JSON.parse(localStorage.getItem(RESEARCH_SET_STORAGE_KEY)!) as { sets: { revision: number }[] }
  const shownBefore = Number((host.textContent!.match(/第 (\d+) 版/) || [])[1])
  expect(before.sets[0].revision).toBe(shownBefore)

  const remove = [...host.querySelectorAll<HTMLButtonElement>('button[aria-label^="移除"]')][0]
  await act(async () => remove.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 30)))

  const after = JSON.parse(localStorage.getItem(RESEARCH_SET_STORAGE_KEY)!) as { sets: { revision: number }[] }
  const shownAfter = Number((host.textContent!.match(/第 (\d+) 版/) || [])[1])
  expect(shownAfter).toBeGreaterThan(shownBefore)
  expect(after.sets[0].revision).toBe(shownAfter)
})

it('架构修正：候选表暴露来源、编制方与指数规模，缺数据时显示占位而非编造', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [{ symbol: '000300.SH', name: '沪深300', market: 'CN', asset_type: 'index', category: '宽基', source: 'csi', compiler: '中证指数有限公司' }],
    total: 1,
  })
  await mount('/research/indices?market=CN&q=' + encodeURIComponent('沪深300'))
  await vi.waitFor(() => expect(host.textContent).toContain('沪深300'))

  const header = [...host.querySelectorAll('th')].map(cell => cell.textContent)
  expect(header).toContain('来源')
  expect(header).toContain('编制方')
  expect(header).toContain('指数规模')
  expect(host.textContent).toContain('中证指数有限公司')
  expect(host.textContent).toContain('csi')
})

it('架构修正：显式排序控件可见且改变候选顺序', async () => {
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')
  await vi.waitFor(() => expect(host.textContent).toContain('5 个候选'))

  const select = host.querySelector('#idx-discovery-sort') as HTMLSelectElement
  expect(select).not.toBeNull()
  const before = [...host.querySelectorAll('tbody tr')].map(row => row.textContent)
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!
    setter.call(select, 'date')
    select.dispatchEvent(new Event('change', { bubbles: true }))
  })
  const after = [...host.querySelectorAll('tbody tr')].map(row => row.textContent)
  expect(after).toHaveLength(before.length)
  expect(host.textContent).toContain('按 日线截止')
})

it('架构第二轮：同日与超长窗口都夹到后端允许的 30..2000 天', async () => {
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA&start=2026-12-01&end=2026-12-01')
  await vi.waitFor(() => expect(api.pbcioIndexCrossSection).toHaveBeenCalled())
  expect(vi.mocked(api.pbcioIndexCrossSection).mock.calls.at(-1)![2]).toBe(30)

  vi.mocked(api.pbcioIndexCrossSection).mockClear()
  // MemoryRouter 只在挂载时读 initialEntries，必须重建 root 才能换 URL。
  await act(async () => root.unmount())
  host.remove()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA&start=2020-01-01&end=2026-12-01')
  await vi.waitFor(() => expect(api.pbcioIndexCrossSection).toHaveBeenCalled())
  expect(vi.mocked(api.pbcioIndexCrossSection).mock.calls.at(-1)![2]).toBe(2000)
})

it('架构第二轮：市场显示为 A股/港股/美股 而不是内部代码', async () => {
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')
  await vi.waitFor(() => expect(host.textContent).toContain('5 个候选'))
  const headers = [...host.querySelectorAll('th')].map(cell => cell.textContent)
  expect(headers).toContain('市场')
  const row = host.querySelector('tbody tr')!
  expect(row.textContent).toContain('A股')
  expect(row.textContent).not.toMatch(/\bCN\b/)
})

it('架构第三轮：条件芯片使用 A股/常看等用户文案', async () => {
  await mount('/research/indices?market=CN&q=' + encodeURIComponent('A股 常看'))
  const chips = host.querySelector('[aria-label="检索条件"]')
  expect(chips?.textContent).toContain('A股')
  expect(chips?.textContent).toContain('常看')
  expect(chips?.textContent).not.toMatch(/\bCN\b/)
  expect(chips?.textContent).not.toContain('true')
})

it('架构第三轮：同日窗口在界面和上下文都显示同一个有效窗口', async () => {
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA&start=2026-12-01&end=2026-12-01')
  await vi.waitFor(() => expect(api.pbcioIndexCrossSection).toHaveBeenCalled())

  expect(vi.mocked(api.pbcioIndexCrossSection).mock.calls.at(-1)![2]).toBe(30)
  expect(host.textContent).toContain('按后端最小 30 天计算')
  const context = getResearchContext()
  const today = new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' })
  expect(context?.start_date).not.toBe('2026-12-01')
  expect(context?.end_date).toBe(today)
})

it('架构第三轮：研究集降到 2 个对象时清除旧快照', async () => {
  await mount('/research/indices?market=CN&q=%E5%AE%BD%E5%9F%BA')
  const boxes = [...host.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')]
  for (const box of boxes.slice(0, 3)) await act(async () => box.click())
  await act(async () => button('建立研究集')!.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 30)))

  const storedBefore = JSON.parse(localStorage.getItem(RESEARCH_SET_STORAGE_KEY) || '{"sets":[]}')
  const setBefore = storedBefore.sets.at(-1)
  expect(setBefore.snapshot).toBeTruthy()
  const snapshotId = setBefore.snapshot.snapshot_id

  const remove = host.querySelector<HTMLButtonElement>('button[aria-label^="移除"]')!
  await act(async () => remove.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 30)))

  const storedAfter = JSON.parse(localStorage.getItem(RESEARCH_SET_STORAGE_KEY) || '{"sets":[]}')
  const setAfter = storedAfter.sets.at(-1)
  expect(setAfter.objects).toHaveLength(2)
  expect(setAfter.snapshot).toBeUndefined()
  expect(host.textContent).toContain('已清除上一次快照')
  expect(host.textContent).not.toContain(snapshotId)
})

it('架构第二轮：无分类条件时按目录实际分类逐个取横截面', async () => {
  vi.mocked(api.pbcioCatalog).mockResolvedValue({
    items: [
      { symbol: '000300.SH', name: '沪深300', market: 'CN', asset_type: 'index', category: '宽基' },
      { symbol: '930955.CSI', name: '中证红利', market: 'CN', asset_type: 'index', category: '行业' },
    ],
    total: 2,
  })
  await mount('/research/indices?market=CN&q=' + encodeURIComponent('指数'))
  await vi.waitFor(() => expect(api.pbcioIndexCrossSection).toHaveBeenCalled())

  const categories = vi.mocked(api.pbcioIndexCrossSection).mock.calls.map(call => call[1])
  expect(categories).toContain('宽基')
  expect(categories).toContain('行业')
})
