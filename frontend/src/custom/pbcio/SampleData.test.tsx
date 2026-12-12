// @vitest-environment jsdom
// 样例数据入口页：离线样本说明、数据集清单与错误态的独立测试。
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import type { SampleCatalog } from '@/lib/pbcioTypes'
import { setResearchContext } from '@/lib/researchContext'
import { FlaskConical } from 'lucide-react'
import { PBCIO_GROUPS } from '@/lib/pbcioNavigation'
import extension from './extension'
import { SampleData } from './SampleData'

vi.mock('@/components/charts/FinancialPlot', () => ({ FinancialPlot: () => <div>图表占位</div> }))
vi.mock('@/components/Toast', () => ({ toast: vi.fn() }))
vi.mock('@/custom/assistant/client', async importOriginal => ({
  ...await importOriginal<typeof import('@/custom/assistant/client')>(),
  fetchAssistantStatus: vi.fn(async () => ({ configured: true, provider: 'test', model: 'test', supports_tools: true })),
}))
vi.mock('@/custom/assistant/store', () => ({
  setPageContext: vi.fn(),
  openAssistant: vi.fn(),
  sendMessage: vi.fn(),
  useAssistantStore: () => ({ sending: false }),
}))

function catalogFixture(): SampleCatalog {
  return {
    schema_version: 1,
    active_bundle_id: 'pbcio-demo-2026-12-01-v1',
    provider_id: 'pbcio.demo.bundle',
    provider_kind: 'bundled_sample',
    data_origin: 'synthetic',
    as_of: '2026-12-01',
    read_only: true,
    network_required: false,
    credential_required: false,
    tasks: [
      { task_id: 'stock', label: '股票研究', object: { kind: 'stock', id: '600519.SH' }, datasets: ['catalog', 'daily', 'company_profiles', 'financials', 'filings'] },
      { task_id: 'index', label: '指数研究', object: { kind: 'index', id: '000300.SH' }, datasets: ['catalog', 'daily', 'index_valuation', 'index_constituents'] },
    ],
    health: { status: 'ready' },
  }
}

let root: Root
let host: HTMLDivElement
let client: QueryClient

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
  setResearchContext(null)
  vi.restoreAllMocks()
})

async function mount() {
  await act(async () => root.render(<MemoryRouter initialEntries={['/research/samples']}><QueryClientProvider client={client}><SampleData /></QueryClientProvider></MemoryRouter>))
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
}

it('展示离线样本说明、样例包指标与数据集清单', async () => {
  vi.spyOn(api, 'pbcioSamples').mockResolvedValue(catalogFixture())
  await mount()
  await vi.waitFor(() => expect(host.textContent).toContain('离线样本、无需密钥'))
  expect(host.textContent).toContain('无需配置任何数据源密钥')
  expect(host.textContent).toContain('pbcio-demo-2026-12-01-v1')
  expect(host.textContent).toContain('synthetic')
  expect(host.textContent).toContain('已就绪')
  expect(host.textContent).toContain('股票研究')
  expect(host.textContent).toContain('600519.SH')
  expect(host.textContent).toContain('company_profiles')
  expect(host.textContent).toContain('指数研究')
  expect(host.textContent).toContain('index_constituents')
  const sampleLinks = [...host.querySelectorAll('a')].filter(anchor => (anchor.getAttribute('href') || '').includes('data_mode=sample'))
  expect(sampleLinks.length).toBe(2)
})

it('注册样例数据路由与导航，且归入数据管理分组（导航可达）', () => {
  expect(extension.routes?.find(route => route.id === 'samples')?.path).toBe('/research/samples')
  const nav = extension.navigation?.find(item => item.routeId === 'samples')
  expect(nav?.label).toBe('样例数据')
  expect(nav?.icon).toBe(FlaskConical)
  const group = PBCIO_GROUPS.find(item => item.id === 'group:pbcio-data')
  expect(group?.pages).toContain('/research/samples')
})

it('接口失败时展示错误态，不渲染指标与清单', async () => {
  vi.spyOn(api, 'pbcioSamples').mockRejectedValue(new Error('样例目录不可用'))
  await mount()
  await vi.waitFor(() => expect(host.querySelector('[role="alert"]')?.textContent).toContain('样例目录不可用'))
  expect(host.textContent).not.toContain('样例数据集清单')
  expect(host.textContent).toContain('离线样本、无需密钥')
})
