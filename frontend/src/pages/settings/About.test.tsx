// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { SettingsAboutPanel } from './About'

vi.mock('@/extensions/registry', () => ({ getFrontendExtensionNavigation: () => [
  { id: 'pbcio.stock-navigation', label: '股票', extensionId: 'pbcio', route: { path: '/research/stocks' } },
] }))
vi.mock('@/lib/useSharedQueries', () => ({ useVersion: () => ({ data: { version: '0.4.3' } }) }))
vi.mock('@/lib/updateCheck', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/lib/updateCheck')>(),
  useUpdateCheck: () => ({ status: 'idle', info: null, check: vi.fn() }),
}))
vi.mock('@/components/OssLicenseDialog', () => ({ OssLicenseDialog: () => null, LicenseComplianceNotice: () => null, TiveloLicenseNotice: () => null }))

it('shows the installed PBCIO build when extension registration IDs differ from page paths', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  vi.spyOn(api, 'pbcioRuntime').mockResolvedValue({ product_version: '0.1.0-rc.7', upstream_version: '0.4.3', build_id: '1234567890abcdefremaining', pid: 1234, data_root_id: 'isolated-test-root', profile: 'workbench' })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><SettingsAboutPanel /></QueryClientProvider></MemoryRouter>))
    for (let count = 0; count < 30 && !host.textContent?.includes('PBCIO 0.1.0-rc.7'); count++) await act(async () => new Promise(resolve => setTimeout(resolve, 10)))
    expect(host.textContent).toContain('PBCIO 0.1.0-rc.7')
    expect(host.textContent).toContain('TSP 上游基线 0.4.3')
    expect([...host.querySelectorAll('a')].find(link => link.textContent === 'PBCIO 项目仓库 ↗')?.getAttribute('href')).toBe('https://github.com/cliubg/pbcio-panel')
    expect([...host.querySelectorAll('a')].find(link => link.textContent === 'TSP 上游仓库')?.getAttribute('href')).toBe('https://github.com/shy3130/tick-stock-panel')
    expect([...host.querySelectorAll('a')].find(link => link.textContent === 'PBCIO 发布记录')?.getAttribute('href')).toBe('https://github.com/cliubg/pbcio-panel/releases')
    expect(host.textContent).toContain('构建 1234567890abcdef · 后台 1234')
    expect(host.textContent).toContain('工作台候选构建')
    expect([...host.querySelectorAll('a')].find(link => link.textContent === '在浏览器打开同一系统 ↗')?.getAttribute('href')).toBe(window.location.origin)
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove(); vi.restoreAllMocks()
  }
})
