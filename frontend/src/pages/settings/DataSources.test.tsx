// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { SettingsDataSourcesPanel } from './DataSources'

vi.mock('./Keys', () => ({ TickFlowKeySection: () => <div>原有连接设置</div>, TierHelpPopover: () => null, useInvalidateTierRelated: () => vi.fn() }))
vi.mock('@/lib/useSharedQueries', () => ({ usePreferences: () => ({ data: { daily_data_provider: 'tickflow', adj_factor_provider: 'same_as_daily' } }), useCapabilities: () => ({ data: { capabilities: {}, label: 'free' } }) }))
vi.mock('@/extensions/ExtensionSlot', () => ({ ExtensionSlot: ({ name, context }: { name: string; context: { source?: { display_name: string } } }) => name === 'settings.data-sources.detail' ? <div>连接设置：{context.source?.display_name}</div> : null }))

afterEach(() => vi.restoreAllMocks())

it('shows original and contributed sources as the same cards and opens details without another tab page', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  vi.spyOn(api, 'dataSources').mockResolvedValue({
    builtin: [{ name: 'tickflow', display_name: 'TickFlow', datasets: ['daily'] }], plugins: [], custom: [], errors: [], config_dir: '/synthetic/data_sources',
    managed: [{ name: 'pbcio.research:tushare', source_name: 'tushare', catalog_id: 'pbcio.research', extension_id: 'pbcio.research',
      display_name: 'Tushare', datasets: ['fund_nav'], dataset_labels: { fund_nav: '基金净值' }, config_fields: [], config: {}, enabled: true, configured: true }],
  })
  vi.spyOn(api, 'capabilityMatrix').mockResolvedValue({ capabilities: [], tickflow_tier: 'free' } as unknown as Awaited<ReturnType<typeof api.capabilityMatrix>>)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><SettingsDataSourcesPanel /></QueryClientProvider></MemoryRouter>))
    await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
    expect(host.textContent).toContain('TickFlow')
    expect(host.textContent).toContain('Tushare')
    expect(host.textContent).toContain('基金净值')
    expect(host.textContent).not.toContain('在用 A 股行情能力')
    expect(host.textContent).not.toContain('数据链路与更新')
    const source = host.querySelector<HTMLElement>('[aria-label="配置 Tushare"]')!
    expect(source).not.toBeNull()
    await act(async () => source.click())
    await act(async () => new Promise(resolve => setTimeout(resolve, 180)))
    expect(host.textContent).toContain('连接设置：Tushare')
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('checks for automatic receipts only while a source with an enabled plan is selected', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const sources = vi.spyOn(api, 'dataSources').mockResolvedValue({
    builtin: [{ name: 'tickflow', display_name: 'TickFlow', datasets: ['daily'] }], plugins: [], custom: [], errors: [], config_dir: '/synthetic/data_sources',
    managed: [{ name: 'pbcio.research:eia', source_name: 'eia', catalog_id: 'pbcio.research', extension_id: 'pbcio.research',
      display_name: '美国能源信息署', datasets: ['series'], config_fields: [], config: {}, enabled: true, configured: true,
      update_plans: [{ id: 'eia-wti', enabled: true, request: { source: 'eia', dataset: 'series', params: { symbol: 'DCOILWTICO' } } }],
    }],
  })
  vi.spyOn(api, 'capabilityMatrix').mockResolvedValue({ capabilities: [], tickflow_tier: 'free' } as unknown as Awaited<ReturnType<typeof api.capabilityMatrix>>)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
  vi.useFakeTimers()
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><SettingsDataSourcesPanel /></QueryClientProvider></MemoryRouter>))
    await tick(16_000)
    expect(sources).toHaveBeenCalledTimes(1)
    await act(async () => host.querySelector<HTMLElement>('[aria-label="配置 美国能源信息署"]')!.click())
    await tick(16_000)
    expect(sources).toHaveBeenCalledTimes(2)
    await act(async () => host.querySelector<HTMLElement>('[aria-label="配置 TickFlow"]')!.click())
    await tick(16_000)
    expect(sources).toHaveBeenCalledTimes(2)
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
    vi.useRealTimers()
  }
})
