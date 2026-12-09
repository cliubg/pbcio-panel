// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { AssistantDrawer } from './AssistantDrawer'

const assistantState = vi.hoisted(() => ({
  suggests: vi.fn(async () => []),
  researchContext: null as null | Record<string, unknown>,
  pageContext: {} as Record<string, unknown>,
}))

vi.mock('@/lib/useSharedQueries', () => ({ usePreferences: () => ({ data: {} }) }))
vi.mock('@/lib/researchContext', () => ({ useResearchContext: () => assistantState.researchContext }))
vi.mock('../client', () => ({
  fetchAssistantStatus: async () => ({ configured: true, supports_tools: true, provider: 'test', model: 'test' }),
  fetchAssistantSuggests: assistantState.suggests,
}))
vi.mock('../store', () => ({
  closeAssistant: vi.fn(), deleteSession: vi.fn(), newSession: vi.fn(), retryLast: vi.fn(),
  selectSession: vi.fn(), sendMessage: vi.fn(), stopSending: vi.fn(),
  useAssistantStore: () => ({ open: true, sending: false, sessions: [], activeId: '', pageContext: assistantState.pageContext }),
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
  assistantState.researchContext = null
  assistantState.pageContext = {}
  host = document.createElement('div')
  host.id = 'root'
  document.body.append(host)
  root = createRoot(host)
})
afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  localStorage.removeItem(widthKey)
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
  }
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))
  expect(assistantState.suggests).toHaveBeenCalledWith(expect.objectContaining({
    page: '资产研究 / 股票 / AAPL.US',
    symbol: 'AAPL.US',
  }))
})

it('falls back to the route-level page context when a page has no rich selection', async () => {
  assistantState.pageContext = { page: '回测' }
  await act(async () => root.render(<MemoryRouter><AssistantDrawer /></MemoryRouter>))
  expect(assistantState.suggests).toHaveBeenCalledWith({ page: '回测' })
})
