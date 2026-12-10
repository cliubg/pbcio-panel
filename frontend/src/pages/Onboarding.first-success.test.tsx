// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { FinishStep, Onboarding } from './Onboarding'
import { api, pbcioFirstSuccessUrl } from '@/lib/api'

vi.mock('framer-motion', () => {
  const passthrough = ({ initial: _i, animate: _a, exit: _e, transition: _t, whileHover: _w, whileTap: _wt, layout: _l, ...rest }: any) => rest
  const Div = ({ children, ...props }: any) => <div {...passthrough(props)}>{children}</div>
  return { AnimatePresence: ({ children }: any) => children, motion: { div: Div }, useReducedMotion: () => false }
})

vi.mock('@/lib/navigation', () => ({
  getNavigationEntries: () => [{ id: '/research/stocks' }],
}))

vi.mock('@/lib/useSharedQueries', () => ({
  useSettings: () => ({ data: { mode: 'none' }, isLoading: false }),
  usePreferences: () => ({ data: {}, isLoading: false }),
}))

let host: HTMLDivElement
let root: Root

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  vi.spyOn(api, 'completeOnboarding').mockResolvedValue({ ok: true, onboarding_completed: true })
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  vi.restoreAllMocks()
})


let currentPath = '/'
function PathProbe() {
  currentPath = useLocation().pathname
  return null
}
const locationPath = () => currentPath

it('offers an offline sample path from the onboarding finish step', async () => {
  const onSample = vi.fn()
  const onNext = vi.fn()
  await act(async () => root.render(
    <MemoryRouter>
      <FinishStep isPBCIO onNext={onNext} onSample={onSample} onBack={() => {}} pending={false} />
    </MemoryRouter>,
  ))

  const sampleButton = [...host.querySelectorAll('button')].find(button => button.textContent?.includes('先看离线样本研究'))
  expect(sampleButton).toBeTruthy()
  await act(async () => sampleButton!.click())
  expect(onSample).toHaveBeenCalledTimes(1)
  expect(onNext).not.toHaveBeenCalled()
  expect(pbcioFirstSuccessUrl()).toContain('data_mode=sample')
})

// 回归：finish 现在接收目标路径，onSkip 若直接传 finish 会把点击事件当成路径。
it('completes onboarding when the welcome step is skipped', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/onboarding']}>
        <PathProbe />
        <Onboarding />
      </MemoryRouter>
    </QueryClientProvider>,
  ))

  const next = (label: string) => {
    const button = [...host.querySelectorAll('button')].find(b => b.textContent?.includes(label))
    expect(button, `button ${label} not found`).toBeTruthy()
    return button!
  }

  await act(async () => next('我已了解，继续').click())
  await act(async () => next('稍后再说').click())

  expect(api.completeOnboarding).toHaveBeenCalledTimes(1)
  expect(locationPath(), '/onboarding').toBe('/')
})
