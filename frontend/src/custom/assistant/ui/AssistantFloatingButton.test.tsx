// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { AssistantFloatingButton } from './AssistantFloatingButton'

vi.mock('../store', () => ({ useAssistantStore: () => ({ open: false, sending: false, fabVisible: true }), toggleAssistant: vi.fn() }))
vi.mock('@/lib/pageZoom', () => ({ getPageScale: () => 1 }))
let root: Root
let host: HTMLDivElement
const key = 'assistant.fab.pos.v1'
function resize(width: number, height: number) {
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: width })
  Object.defineProperty(window, 'innerHeight', { configurable: true, value: height })
  window.dispatchEvent(new Event('resize'))
}
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  localStorage.removeItem(key)
  resize(1200, 800)
  host = document.createElement('div'); host.id = 'root'; document.body.append(host); root = createRoot(host)
})
afterEach(async () => { await act(async () => root.unmount()); host.remove(); localStorage.removeItem(key); vi.restoreAllMocks() })

it('keeps an unpositioned assistant docked at the corner after narrowing and widening', async () => {
  await act(async () => root.render(<AssistantFloatingButton />))
  await act(async () => resize(390, 844))
  await act(async () => resize(1920, 1080))
  const button = host.querySelector('button')!
  expect(button.style.left).toBe('1852px')
  expect(button.style.top).toBe('1012px')
})

it('restores the user position after a temporary narrow viewport without overwriting it', async () => {
  localStorage.setItem(key, JSON.stringify({ x: 1000, y: 500 }))
  await act(async () => root.render(<AssistantFloatingButton />))
  await act(async () => resize(390, 844))
  await act(async () => resize(1920, 1080))
  const button = host.querySelector('button')!
  expect(button.style.left).toBe('1000px')
  expect(JSON.parse(localStorage.getItem(key)!).x).toBe(1000)
})
