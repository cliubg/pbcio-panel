// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { AssistantDrawer } from './AssistantDrawer'
import type { AssistantSession, ToolCallStatus } from '../store'

const assistantState = vi.hoisted(() => ({
  suggests: vi.fn(async (): Promise<Array<{ id: string; label: string; prompt: string; group?: string }>> => []),
  status: { configured: true, supports_tools: true, provider: 'test', model: 'test' },
  sendMessage: vi.fn(),
  receipt: null as null | Record<string, unknown>,
  researchContext: null as null | Record<string, unknown>,
  pageContext: {} as Record<string, unknown>,
  sessions: [] as AssistantSession[],
  activeId: '',
}))

vi.mock('@/lib/useSharedQueries', () => ({ usePreferences: () => ({ data: {} }) }))
vi.mock('@/lib/researchContext', () => ({ useResearchContext: () => assistantState.researchContext }))
vi.mock('../client', () => ({
  fetchAssistantStatus: async () => assistantState.status,
  fetchAssistantSuggests: assistantState.suggests,
}))
vi.mock('../store', () => ({
  closeAssistant: vi.fn(), deleteSession: vi.fn(), newSession: vi.fn(), retryLast: vi.fn(),
  selectSession: vi.fn(), sendMessage: assistantState.sendMessage, stopSending: vi.fn(),
  useAssistantStore: () => ({
    open: true, sending: false, sessions: assistantState.sessions, activeId: assistantState.activeId, pageContext: assistantState.pageContext,
    lastActionReceipt: assistantState.receipt,
  }),
}))

const widthKey = 'assistant.width.v1'
let host: HTMLDivElement
let root: Root

function resize(width: number) {
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: width })
  window.dispatchEvent(new Event('resize'))
}

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  assistantState.suggests.mockClear()
  assistantState.suggests.mockResolvedValue([])
  assistantState.status = { configured: true, supports_tools: true, provider: 'test', model: 'test' }
  assistantState.sendMessage.mockClear()
  assistantState.receipt = null
  assistantState.researchContext = null
  assistantState.pageContext = {}
  assistantState.sessions = []
  assistantState.activeId = ''
  host = document.createElement('div')
  host.id = 'root'
  document.body.append(host)
  root = createRoot(host)
})
afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  localStorage.removeItem(widthKey)
  document.documentElement.classList.remove('dark')
})

it('fits a phone viewport and restores the desktop width after widening', async () => {
  localStorage.setItem(widthKey, '840')
  resize(390)
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))
  const panel = host.querySelector<HTMLElement>('[aria-label="AI 助手"]')!
  expect(panel.style.width).toBe('390px')
  await act(async () => resize(1440))
  expect(panel.style.width).toBe('840px')
  expect(localStorage.getItem(widthKey)).toBe('840')
})

it('requests suggestions for the current page context', async () => {
  assistantState.researchContext = {
    page: '资产研究 / 股票 / AAPL.US',
    domain: '资产研究',
    asset_type: 'stock',
    symbol: 'AAPL.US',
    page_id: 'asset.stock.detail',
    action_ids: ['research_favorite', 'research_reminder'],
  }
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))
  expect(assistantState.suggests).toHaveBeenCalledWith(expect.objectContaining({
    page: '资产研究 / 股票 / AAPL.US',
    symbol: 'AAPL.US',
    page_id: 'asset.stock.detail',
    action_ids: ['research_favorite', 'research_reminder'],
  }))
})

it('falls back to the route-level page context when a page has no rich selection', async () => {
  assistantState.pageContext = { page: '回测' }
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))
  expect(assistantState.suggests).toHaveBeenCalledWith({ page: '回测' })
})

it('keeps contextual suggestions and reading scope visible before a model is configured', async () => {
  assistantState.status = { configured: false, supports_tools: false, provider: '', model: '' }
  assistantState.pageContext = {
    page: '策略研究 / 回测',
    domain: '策略研究',
    start_date: '2026-01-01',
    end_date: '2026-12-08',
    dataset: 'quant_history',
  }
  assistantState.suggests.mockResolvedValue([{
    id: 'strategy-history', label: '检查策略历史', prompt: '检查当前策略历史', group: '当前页面',
  }])

  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))

  expect(host.textContent).toContain('AI 未配置')
  expect(host.textContent).toContain('读取范围')
  expect(host.textContent).toContain('策略研究 / 回测')
  expect(host.textContent).toContain('2026-01-01 至 2026-12-08')
  expect(host.textContent).toContain('检查策略历史')
  expect(host.textContent).toContain('配置模型后可直接运行下方快捷问题')
  const suggestion = [...host.querySelectorAll('button')].find(button => button.textContent === '检查策略历史')!
  expect(suggestion.disabled).toBe(true)
  await act(async () => suggestion.click())
  expect(assistantState.sendMessage).not.toHaveBeenCalled()
})

it('clears previous suggestions immediately when page context changes', async () => {
  assistantState.researchContext = { page: '旧页面' }
  assistantState.suggests.mockResolvedValueOnce([{
    id: 'old-page', label: '旧页建议', prompt: '旧页问题', group: '当前页面',
  }])
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))
  expect(host.textContent).toContain('旧页建议')

  let resolveNext!: (items: Array<{ id: string; label: string; prompt: string; group: string }>) => void
  assistantState.suggests.mockImplementationOnce(() => new Promise(resolve => { resolveNext = resolve }))
  assistantState.researchContext = { page: '新页面' }
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))

  expect(host.textContent).not.toContain('旧页建议')
  await act(async () => resolveNext([{
    id: 'new-page', label: '新页建议', prompt: '新页问题', group: '当前页面',
  }]))
  expect(host.textContent).toContain('新页建议')
})

it('does not retain previous suggestions when the next request fails', async () => {
  assistantState.researchContext = { page: '旧页面' }
  assistantState.suggests.mockResolvedValueOnce([{
    id: 'old-page', label: '旧页建议', prompt: '旧页问题', group: '当前页面',
  }])
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))
  expect(host.textContent).toContain('旧页建议')

  assistantState.suggests.mockRejectedValueOnce(new Error('建议请求失败'))
  assistantState.researchContext = { page: '新页面' }
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))
  await act(async () => Promise.resolve())

  expect(host.textContent).not.toContain('旧页建议')
})

it('renders action receipt metadata and the business readback target', async () => {
  assistantState.receipt = {
    callId: 'action-001',
    name: 'research_favorite',
    actionId: 'research_favorite',
    actionLabel: '修改跨市场关注',
    label: '修改跨市场关注',
    resourceId: '000300.SH',
    idempotency: 'resource_set',
    previewRequired: false,
    readbackTool: 'research_status',
    readbackArgs: { symbol: '000300.SH' },
    receiptTarget: '/research/indices?market=CN&symbol=000300.SH',
    status: 'ok',
    decisionKind: 'duplicate',
    decisionMessage: '该决定已提交过，本次未重复执行。',
  }
  resize(390)
  document.documentElement.classList.add('dark')
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))

  const receipt = host.querySelector('[aria-label="最近动作回执"]')
  expect(receipt?.textContent).toContain('修改跨市场关注')
  expect(receipt?.textContent).not.toContain('research_favorite')
  expect(receipt?.textContent).toContain('000300.SH')
  expect(receipt?.textContent).toContain('resource_set')
  expect(receipt?.textContent).toContain('research_status')
  expect(receipt?.textContent).toContain('重复确认')
  const link = receipt?.querySelector('a')!
  expect(link.getAttribute('href')).toBe('/research/indices?market=CN&symbol=000300.SH')
  link.focus()
  expect(document.activeElement).toBe(link)
  await act(async () => resize(1280))
  expect(host.querySelector('[aria-label="最近动作回执"]')?.textContent).not.toContain('research_favorite')
  document.documentElement.classList.remove('dark')
})

it.each([
  ['ok', '动作完成', '已更新关注'],
  ['failed', '处理失败', '失败: 关注写入失败'],
  ['expired', '确认已过期', '失败: 确认超时(120 秒未确认), 未执行。'],
] as const)('renders the %s receipt without confirmation waiting copy', async (status, statusLabel, summary) => {
  assistantState.receipt = {
    callId: `action-${status}`,
    name: 'research_favorite',
    actionLabel: '修改跨市场关注',
    label: '修改跨市场关注',
    resourceId: 'AAPL.US',
    idempotency: 'resource_set',
    previewRequired: true,
    readbackTool: 'research_status',
    readbackArgs: { symbol: 'AAPL.US' },
    receiptTarget: '/research/stocks?tab=stock&symbol=AAPL.US',
    status,
    decisionKind: status === 'expired' ? 'expired' : 'approved',
    decisionMessage: summary,
  }

  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))

  const receipt = host.querySelector('[aria-label="最近动作回执"]')
  expect(receipt?.textContent).toContain(statusLabel)
  expect(receipt?.textContent).toContain(summary)
  expect(receipt?.textContent).not.toContain('已确认，等待工具执行')
})

function footprintSession(status: ToolCallStatus, summary: string): AssistantSession {
  return {
    id: 'session-footprint',
    title: '动作回执',
    createdAt: 1,
    messages: [{
      id: 'footprint-status',
      role: 'footprint',
      ts: 1,
      calls: [{
        callId: 'action-status',
        name: 'research_favorite',
        args: { symbol: 'AAPL.US' },
        status,
        summary,
        elapsedMs: 120000,
        actionLabel: '修改跨市场关注',
        resourceId: 'AAPL.US',
        previewRequired: true,
        idempotency: 'resource_set',
        readbackTool: 'research_status',
        readbackArgs: { symbol: 'AAPL.US' },
        receiptTarget: '/research/stocks?tab=stock&symbol=AAPL.US',
      }],
    }],
  }
}

it.each([390, 1280])('shows expired status in collapsed and expanded footprint at %ipx', async width => {
  assistantState.sessions = [footprintSession('expired', '失败: 确认超时(120 秒未确认), 未执行。')]
  assistantState.activeId = 'session-footprint'
  resize(width)
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))

  const toggle = [...host.querySelectorAll<HTMLButtonElement>('button')]
    .find(button => button.textContent?.includes('已调用 1 个工具'))!
  expect(toggle.textContent).toContain('确认已过期')
  expect(toggle.querySelector('[data-tool-status="expired"]')).not.toBeNull()
  expect(host.querySelector('[aria-label="工具调用详情"]')).toBeNull()

  await act(async () => toggle.click())
  const details = host.querySelector('[aria-label="工具调用详情"]')
  expect(details?.textContent).toContain('确认已过期')
  expect(details?.querySelector('[data-tool-status="expired"]')).not.toBeNull()
})

it.each([
  ['expired', '确认已过期'],
  ['denied', '已取消'],
  ['failed', '处理失败'],
  ['duplicate', '重复确认'],
  ['conflict', '决定冲突'],
] as const)('keeps %s footprint status copy distinct from other terminal states', async (status, expectedLabel) => {
  assistantState.sessions = [footprintSession(status, '状态终态')]
  assistantState.activeId = 'session-footprint'
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))

  const statuses = [...host.querySelectorAll<HTMLElement>('[data-tool-status]')]
  expect(statuses).toHaveLength(1)
  expect(statuses[0].dataset.toolStatus).toBe(status)
  expect(statuses[0].textContent).toContain(expectedLabel)

  const toggle = [...host.querySelectorAll<HTMLButtonElement>('button')]
    .find(button => button.textContent?.includes('已调用 1 个工具'))!
  await act(async () => toggle.click())
  const detailStatus = host.querySelector<HTMLElement>('[aria-label="工具调用详情"] [data-tool-status]')
  expect(detailStatus?.dataset.toolStatus).toBe(status)
  expect(detailStatus?.textContent).toContain(expectedLabel)
})
