// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { getResearchContext, setResearchContext } from '@/lib/researchContext'
import { Settings } from './Settings'

vi.mock('./settings/About', () => ({ SettingsAboutPanel: () => <div>关于设置面板</div> }))
vi.mock('./settings/System', () => ({ SettingsSystemPanel: () => <div>系统设置面板</div> }))

let host: HTMLDivElement
let root: Root

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  setResearchContext(null)
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(async () => {
  await act(async () => root.unmount())
  setResearchContext(null)
  host.remove()
})

it('publishes settings.workspace and keeps it while switching settings tabs', async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  await act(async () => root.render(
    <MemoryRouter initialEntries={['/settings?tab=about']}>
      <QueryClientProvider client={client}><Settings /></QueryClientProvider>
    </MemoryRouter>,
  ))
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))

  expect(getResearchContext()).toMatchObject({
    page_id: 'settings.workspace',
    action_ids: [],
    filters: { tab: 'about' },
  })
  expect(document.body.textContent || '').not.toContain('allowlist')
  expect(document.body.textContent || '').not.toContain('action_id')
  expect(document.body.textContent || '').not.toContain('legacy')

  const systemTab = [...host.querySelectorAll('button')].find(button => button.textContent?.includes('系统设置'))!
  expect(systemTab).toBeTruthy()
  await act(async () => systemTab.click())
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))

  expect(getResearchContext()).toMatchObject({
    page_id: 'settings.workspace',
    action_ids: [],
    filters: { tab: 'system' },
  })
  expect(document.body.textContent || '').toContain('系统设置面板')
})
