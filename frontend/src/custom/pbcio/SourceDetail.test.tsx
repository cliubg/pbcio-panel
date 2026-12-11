// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api, type ManagedDataSourceItem } from '@/lib/api'
import type { ResearchJob } from '@/lib/pbcioTypes'
import { QK } from '@/lib/queryKeys'
import { getResearchContext, setResearchContext } from '@/lib/researchContext'
import { NativeResearchSourceDetail, SourceDetail } from './SourceDetail'
import { Sources } from './SourceManagement'
import { Settings } from '@/pages/Settings'

const sourceDetailParent = vi.hoisted(() => ({
  source: null as ManagedDataSourceItem | null,
  probe: null as { dataset: string; status: 'received'; rows: number; testedAt: string } | null,
  render: null as (() => unknown) | null,
  panelProps: null as Record<string, unknown> | null,
}))

vi.mock('@/pages/settings/DataSources', async importOriginal => {
  const actual = await importOriginal<typeof import('@/pages/settings/DataSources')>()
  return {
    ...actual,
    SettingsDataSourcesPanel: (props: Record<string, unknown>) => {
      sourceDetailParent.panelProps = props
      return typeof sourceDetailParent.render === 'function'
        ? sourceDetailParent.render()
        : null
    },
  }
})
vi.mock('@/components/Toast', () => ({ toast: vi.fn() }))
vi.mock('@/components/charts/FinancialPlot', () => ({ FinancialPlot: () => null }))
vi.mock('@/custom/assistant/store', () => ({ setPageContext: vi.fn(), openAssistant: vi.fn(), sendMessage: vi.fn(), useAssistantStore: () => ({ sending: false }) }))

afterEach(() => {
  vi.restoreAllMocks()
  setResearchContext(null)
  sourceDetailParent.source = null
  sourceDetailParent.probe = null
  sourceDetailParent.render = null
  sourceDetailParent.panelProps = null
})

beforeEach(() => {
  vi.spyOn(api, 'pbcioSources').mockResolvedValue({
    sources: [], routes: {}, schedules: [], generation: 1,
  })
  vi.spyOn(api, 'dataStatus').mockResolvedValue({
    last_pipeline_run: null,
    next_pipeline_run: null,
  } as unknown as Awaited<ReturnType<typeof api.dataStatus>>)
})

it('gives the assistant the scoped receipt from the original TongdaXin source card', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const plugin = { name: 'tdxquant', display_name: '通达信', datasets: ['depth5'], runtime: 'python',
    available: true, status: 'ok', description: '', install_hint: '', api_key_masked: 'TDX-fixture-••••' }
  const nativeProbe = { dataset: 'depth5', status: 'received' as const,
    rows: 1, testedAt: '2026-12-07T03:56:00Z' }
  const client = new QueryClient()
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<MemoryRouter initialEntries={['/settings?tab=data-sources&source=tdxquant']}>
      <QueryClientProvider client={client}><NativeResearchSourceDetail plugin={plugin} nativeProbe={nativeProbe} refresh={vi.fn()} /></QueryClientProvider>
    </MemoryRouter>))
    expect(getResearchContext()).toMatchObject({
      route: '/settings', page_id: 'settings.workspace', action_ids: [], dataset: 'sources',
      filters: { source: 'tdxquant', test_dataset: 'depth5', test_status: 'received', test_sample_rows: 1,
        tested_at: '2026-12-07T03:56:00Z' },
    })
    expect(JSON.stringify(getResearchContext())).not.toContain('TDX-fixture')
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('keeps settings.workspace on a high-priority multi-dataset source detail', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:multi', source_name: 'multi', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '多数据集来源', datasets: ['daily', 'fund_nav', 'index_valuation'],
    dataset_labels: { daily: '日线', fund_nav: '基金净值', index_valuation: '指数估值' },
    config_fields: [], config: {}, enabled: true, configured: true,
  }
  const nativeProbe = { dataset: 'daily', status: 'received' as const, rows: 3, testedAt: '2026-12-11T01:00:00Z' }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(
      <MemoryRouter initialEntries={['/settings?tab=data-sources&source=multi']}>
        <QueryClientProvider client={client}>
          <SourceDetail source={source} refresh={vi.fn()} nativeProbe={nativeProbe} />
        </QueryClientProvider>
      </MemoryRouter>,
    ))
    expect(getResearchContext()).toMatchObject({
      route: '/settings',
      page_id: 'settings.workspace',
      action_ids: [],
      dataset: 'sources',
      filters: {
        source: 'multi',
        test_dataset: 'daily',
        test_status: 'received',
        test_sample_rows: 3,
        tested_at: '2026-12-11T01:00:00Z',
      },
    })
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove(); setResearchContext(null)
  }
})

it('keeps data.sources on a high-priority multi-dataset source detail', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:multi', source_name: 'multi', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '多数据集来源', datasets: ['daily', 'fund_nav', 'index_valuation'],
    dataset_labels: { daily: '日线', fund_nav: '基金净值', index_valuation: '指数估值' },
    config_fields: [], config: {}, enabled: true, configured: true,
  }
  const nativeProbe = { dataset: 'index_valuation', status: 'received' as const, rows: 7, testedAt: '2026-12-11T02:00:00Z' }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(
      <MemoryRouter initialEntries={['/research/sources?source=multi']}>
        <QueryClientProvider client={client}>
          <SourceDetail source={source} refresh={vi.fn()} nativeProbe={nativeProbe} />
        </QueryClientProvider>
      </MemoryRouter>,
    ))
    expect(getResearchContext()).toMatchObject({
      route: '/research/sources',
      page_id: 'data.sources',
      action_ids: [],
      dataset: 'sources',
      filters: {
        source: 'multi',
        test_dataset: 'index_valuation',
        test_status: 'received',
        test_sample_rows: 7,
        tested_at: '2026-12-11T02:00:00Z',
      },
    })
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove(); setResearchContext(null)
  }
})

it('keeps single-dataset source detail filters under the full Settings parent', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:single', source_name: 'single', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '单数据集来源', datasets: ['daily'], dataset_labels: { daily: '日线' },
    config_fields: [], config: {}, enabled: true, configured: true,
  }
  sourceDetailParent.source = source
  sourceDetailParent.probe = { dataset: 'daily', status: 'received', rows: 2, testedAt: '2026-12-11T03:00:00Z' }
  sourceDetailParent.render = () => <SourceDetail source={source} refresh={() => {}} nativeProbe={sourceDetailParent.probe ?? undefined} />
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(
      <MemoryRouter initialEntries={['/settings?tab=data-sources&source=single']}>
        <QueryClientProvider client={client}><Settings /></QueryClientProvider>
      </MemoryRouter>,
    ))
    await act(async () => new Promise(resolve => setTimeout(resolve, 30)))
    expect(getResearchContext()).toMatchObject({
      route: '/settings',
      page_id: 'settings.workspace',
      action_ids: [],
      dataset: 'sources',
      filters: {
        source: 'single',
        test_dataset: 'daily',
        test_status: 'received',
        test_sample_rows: 2,
        tested_at: '2026-12-11T03:00:00Z',
      },
    })
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove(); setResearchContext(null)
    sourceDetailParent.source = null
    sourceDetailParent.probe = null
    sourceDetailParent.render = null
  }
})

it('keeps three-dataset source detail filters under the full Sources parent', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:triple', source_name: 'triple', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '三数据集来源', datasets: ['daily', 'fund_nav', 'index_valuation'],
    dataset_labels: { daily: '日线', fund_nav: '基金净值', index_valuation: '指数估值' },
    config_fields: [], config: {}, enabled: true, configured: true,
  }
  sourceDetailParent.source = source
  sourceDetailParent.probe = { dataset: 'fund_nav', status: 'received', rows: 5, testedAt: '2026-12-11T04:00:00Z' }
  sourceDetailParent.render = () => <SourceDetail source={source} refresh={() => {}} nativeProbe={sourceDetailParent.probe ?? undefined} />
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(
      <MemoryRouter initialEntries={['/research/sources?source=triple']}>
        <QueryClientProvider client={client}><Sources /></QueryClientProvider>
      </MemoryRouter>,
    ))
    await act(async () => new Promise(resolve => setTimeout(resolve, 30)))
    expect(getResearchContext()).toMatchObject({
      route: '/research/sources',
      page_id: 'data.sources',
      action_ids: [],
      dataset: 'sources',
      filters: {
        source: 'triple',
        test_dataset: 'fund_nav',
        test_status: 'received',
        test_sample_rows: 5,
        tested_at: '2026-12-11T04:00:00Z',
      },
    })
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove(); setResearchContext(null)
    sourceDetailParent.source = null
    sourceDetailParent.probe = null
    sourceDetailParent.render = null
  }
})

it('returns to the index coverage context after valuation source setup', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:csi', source_name: 'csi', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '中证指数', datasets: ['index_valuation'], dataset_labels: { index_valuation: '指数市盈率' },
    config_fields: [], config: {}, enabled: true, configured: true,
  }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(
      <MemoryRouter initialEntries={['/settings?tab=data-sources&source_view=routing&dataset=index_valuation&source=csi&market=CN&category=行业']}>
        <QueryClientProvider client={client}><SourceDetail source={source} refresh={vi.fn()} /></QueryClientProvider>
      </MemoryRouter>,
    ))
    const links = [...host.querySelectorAll<HTMLAnchorElement>('a')]
      .filter(link => link.textContent?.includes('返回指数覆盖地图'))
    expect(links.length).toBeGreaterThanOrEqual(2)
    expect(links[0].getAttribute('href')).toBe('/research/indices?market=CN&category=%E8%A1%8C%E4%B8%9A')
    expect(host.textContent).toContain('同步完成后返回，覆盖地图会重新读取最新发布结果')
    expect(host.textContent).toContain('指数市盈率')
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('returns to the current index after any index input source setup', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:chinabond', source_name: 'chinabond', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '中债收益率曲线', datasets: ['yield_curve'], dataset_labels: { yield_curve: '国债收益率' },
    config_fields: [], config: {}, enabled: true, configured: true,
  }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(
      <MemoryRouter initialEntries={['/settings?tab=data-sources&source_view=routing&dataset=yield_curve&return_to=index-analysis&symbol=000001.SH']}>
        <QueryClientProvider client={client}><SourceDetail source={source} refresh={vi.fn()} /></QueryClientProvider>
      </MemoryRouter>,
    ))
    const links = [...host.querySelectorAll<HTMLAnchorElement>('a')]
      .filter(link => link.textContent?.includes('返回当前指数'))
    expect(links.length).toBeGreaterThanOrEqual(2)
    expect(links[0].getAttribute('href')).toBe('/research/indices?market=CN&symbol=000001.SH')
    expect(host.textContent).toContain('当前指数分析会重新读取最新发布结果')
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('uses the original Fuyao card for derivatives research and requires a contract code', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const plugin = { name: 'fuyao', display_name: 'Fuyao', datasets: ['daily'], runtime: 'python',
    available: true, status: 'ok', description: '', install_hint: '', api_key_env: 'FUYAO_API_KEY' }
  vi.spyOn(api, 'dataSources').mockResolvedValue({ builtin: [], plugins: [plugin], custom: [], errors: [],
    config_dir: '/fixture', managed: [{
      name: 'pbcio.research:fuyao', source_name: 'fuyao', native_plugin: 'fuyao', catalog_id: 'pbcio.research', extension_id: 'pbcio.research',
      display_name: 'Fuyao 股指期货', datasets: ['futures_daily'], config_fields: [], config: {}, enabled: true, configured: true,
    }] })
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } })
  await client.fetchQuery({ queryKey: QK.dataSources, queryFn: api.dataSources })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><NativeResearchSourceDetail plugin={plugin} refresh={vi.fn()} /></QueryClientProvider></MemoryRouter>))
    expect(host.textContent).toContain('Fuyao 股指期货')
    expect(host.querySelector('input[type="password"]')).toBeNull()
    expect(host.textContent).toContain('实际合约代码')
    const sync = [...host.querySelectorAll('button')].find(button => button.textContent === '立即同步')!
    expect(sync.disabled).toBe(true)
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('keeps both iFinD access methods in the same card and only shows fields for the selected method', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:ifind', source_name: 'ifind', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '同花顺 iFinD', datasets: ['daily', 'fund_nav'], config: {}, enabled: true, configured: true,
    config_fields: [
      { name: 'http_api', label: '使用 HTTP 数据接口', default: false },
      { name: 'refresh_token', label: 'HTTP Refresh Token', secret: true },
      { name: 'mcp_config_path', label: 'MCP 配置文件' },
    ],
  }
  const save = vi.spyOn(api, 'pbcioSaveSource').mockResolvedValue({ enabled: true })
  const client = new QueryClient()
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><SourceDetail source={source} refresh={vi.fn()} /></QueryClientProvider></MemoryRouter>))
    expect(host.querySelector('[aria-label="MCP 配置文件"]')).toBeTruthy()
    expect(host.querySelector('[aria-label="HTTP Refresh Token"]')).toBeNull()
    await act(async () => host.querySelector<HTMLInputElement>('[aria-label="使用 HTTP 数据接口"]')!.click())
    expect(host.querySelector('[aria-label="MCP 配置文件"]')).toBeNull()
    expect(host.querySelector<HTMLInputElement>('[aria-label="HTTP Refresh Token"]')?.type).toBe('password')
    expect(host.textContent).toContain('保存后会暂停这张卡片上需要 MCP 的更新计划')
    const submit = [...host.querySelectorAll('button')].find(button => button.textContent === '保存配置')!
    await act(async () => submit.click())
    expect(save).toHaveBeenCalledWith('ifind', expect.objectContaining({ http_api: true }))
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('stops a source directly from its detail and blocks synchronization without saving unsaved fields', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:wind', source_name: 'wind', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '万得 Wind API', datasets: ['daily'], config: {}, enabled: true, configured: true,
    config_fields: [{ name: 'api_key', label: 'Wind API Key', secret: true }],
    update_plans: [{ id: 'daily', enabled: true, request: { dataset: 'daily', source: 'wind', params: { symbol: '000300.SH' } } }],
  }
  const save = vi.spyOn(api, 'pbcioSaveSource').mockResolvedValue({ enabled: false })
  const client = new QueryClient()
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  const button = (label: string) => [...host.querySelectorAll('button')].find(item => item.textContent === label)!
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><SourceDetail source={source} refresh={vi.fn()} /></QueryClientProvider></MemoryRouter>))
    await act(async () => button('停用').click())
    await vi.waitFor(() => expect(button('立即同步').disabled).toBe(true))
    expect(save).toHaveBeenCalledExactlyOnceWith('wind', {}, false)
    expect(button('套用').disabled).toBe(true)
    expect(host.textContent).toContain('已停用')
    expect(button('启用')).toBeTruthy()
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('shows the incremental cutoff from plan coverage on an automatic update plan', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:wind', source_name: 'wind', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '万得 Wind API', datasets: ['daily'], config: {}, enabled: true, configured: true,
    config_fields: [],
    update_plans: [{ id: 'daily-plan', enabled: true, request: { dataset: 'daily', source: 'wind', params: {} } }],
  }
  vi.spyOn(api, 'pbcioSources').mockResolvedValue({
    sources: [], routes: {}, schedules: [], generation: 1,
    plan_coverage: { 'daily-plan': { scope: 'source_dataset', last_date: '2026-12-11', updated_at: '2026-12-11T15:35:00+08:00' } },
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><SourceDetail source={source} refresh={vi.fn()} /></QueryClientProvider></MemoryRouter>))
    await act(async () => new Promise(resolve => setTimeout(resolve, 30)))
    expect(host.textContent).toContain('增量截止日 2026-12-11')
    expect(host.textContent).toContain('更新 2026-12-11T15:35:00+08:00')
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('defaults to named oil series and submits the selected series without typing a code', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:eia', source_name: 'eia', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '美国能源信息署', datasets: ['catalog', 'series'], config_fields: [], config: {}, enabled: true, configured: true,
    dataset_labels: { series: '日度指标' },
    connection_test: { dataset: 'series', status: 'succeeded', message: '测试通过', rows_received: 3 },
    dataset_choices: { series: [{ symbol: 'DCOILWTICO', label: 'WTI 库欣现货' }, { symbol: 'DCOILBRENTEU', label: 'Brent 欧洲现货' }] },
  }
  const sync = vi.spyOn(api, 'pbcioSync').mockResolvedValue({})
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><SourceDetail source={source} refresh={vi.fn()} /></QueryClientProvider></MemoryRouter>))
    expect(host.querySelector('[role="status"]')?.textContent).toContain('测试范围 日度指标 · 收到 3 条样本')
    expect(host.querySelector<HTMLSelectElement>('[aria-label="同步内容"]')?.value).toBe('series')
    const choice = host.querySelector<HTMLSelectElement>('[aria-label="选择指标"]')!
    expect(choice.selectedOptions[0].text).toBe('WTI 库欣现货')
    await act(async () => {
      choice.value = 'DCOILBRENTEU'
      choice.dispatchEvent(new Event('change', { bubbles: true }))
    })
    const submit = [...host.querySelectorAll('button')].find(button => button.textContent === '立即同步')!
    await act(async () => submit.click())
    expect(sync).toHaveBeenCalledExactlyOnceWith('eia', 'series', { symbol: 'DCOILBRENTEU' }, 1)
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('refreshes the data source receipt after a submitted job finishes', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:eia', source_name: 'eia', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '美国能源信息署', datasets: ['series'], dataset_labels: { series: '经济与市场指标' },
    config_fields: [], config: {}, enabled: true, configured: true,
    dataset_choices: { series: [{ symbol: 'DCOILWTICO', label: 'WTI 库欣现货' }, { symbol: 'DCOILBRENTEU', label: 'Brent 欧洲现货' }] },
  }
  const request = { source: 'eia', dataset: 'series', params: { symbol: 'DCOILWTICO' } }
  const queued: ResearchJob = {
    id: 'eia-job', status: 'queued', request, attempts: 0,
    created_at: '2026-12-06T18:00:00Z', started_at: null, finished_at: null, error: null, result: null,
  }
  const finished = '2026-12-06T18:00:04Z'
  let published = false
  vi.spyOn(api, 'pbcioSync').mockResolvedValue({ job: queued })
  vi.spyOn(api, 'pbcioJob').mockResolvedValueOnce({ job: queued }).mockImplementation(async () => {
    published = true
    return { job: { ...queued, status: 'succeeded', finished_at: finished, result: { rows_received: 247 } } }
  })
  vi.spyOn(api, 'dataSources').mockImplementation(async () => ({
    builtin: [], plugins: [], custom: [], errors: [], config_dir: '/example', managed: [{
      ...source, health: published ? { series: {
        status: 'succeeded', rows_received: 247, checked_at: finished, requested_symbol: 'DCOILWTICO', job_id: 'eia-job',
        requested_start_date: '2025-12-06', requested_end_date: '2026-12-05',
      } } : undefined,
    }],
  }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  function DataSourceCard() {
    const settings = useQuery({ queryKey: QK.dataSources, queryFn: api.dataSources })
    const selected = settings.data?.managed?.[0]
    return selected ? <SourceDetail source={selected} refresh={() => void client.invalidateQueries({ queryKey: QK.dataSources })} /> : null
  }
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  const submit = () => [...host.querySelectorAll('button')].find(button => button.textContent === '立即同步')
  const rec = () => host.querySelector('tbody tr')?.textContent
  const flush = (ms = 10) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
  vi.useFakeTimers()
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><DataSourceCard /></QueryClientProvider></MemoryRouter>))
    await flush()
    expect(rec()).toContain('尚未同步')
    await act(async () => submit()!.click())
    await flush()
    expect(host.querySelector('[role="status"]')?.textContent).toContain('等待同步')
    await flush(1600)
    expect(host.querySelector('[role="status"]')?.textContent).toContain('接收 247 条')
    await flush()
    expect(rec()).toContain('完成247')
    expect(host.querySelector('tbody time')?.getAttribute('datetime')).toBe(finished)
    const choice = host.querySelector<HTMLSelectElement>('[aria-label="选择指标"]')!
    await act(async () => {
      choice.value = 'DCOILBRENTEU'
      choice.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(rec()).toContain('WTI 库欣现货')
    expect(rec()).toContain('2025-12-06 至 2026-12-05')
    expect(rec()).not.toContain('Brent 欧洲现货')
    expect(host.querySelector('tbody a')?.getAttribute('href')).toBe('/research/tasks?job=eia-job')
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
    vi.useRealTimers()
  }
})

it('honors a specified contract and history window instead of the saved whole-market rolling scope', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = { name: 'pbcio.research:tushare', source_name: 'tushare', extension_id: 'pbcio.research', catalog_id: 'pbcio.research', display_name: 'Tushare',
    datasets: ['futures_daily'], config_fields: [], config: {}, enabled: true, configured: true,
    update_plans: [{ id: 'futures', name: '股指期货行情', request: { source: 'tushare', dataset: 'futures_daily', params: {
      all_symbols: true, follow_routes: true, actual_equity_contracts: true, latest_business_days: 3, start_date: '2026-12-04', end_date: '2026-12-04',
    } } }] }
  const sync = vi.spyOn(api, 'pbcioSync').mockResolvedValue({})
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<MemoryRouter initialEntries={['/settings?symbol=IF2612.CFX']}><QueryClientProvider client={client}><SourceDetail source={source} refresh={vi.fn()} /></QueryClientProvider></MemoryRouter>))
    const history = [...host.querySelectorAll('label')].find(label => label.textContent?.includes('补齐指定历史区间'))!.querySelector('input')!
    await act(async () => history.click())
    const submit = [...host.querySelectorAll('button')].find(button => button.textContent === '立即同步')!
    await act(async () => submit.click())
    expect(sync).toHaveBeenCalledExactlyOnceWith('tushare', 'futures_daily', { symbol: 'IF2612.CFX', start_date: '2026-12-04', end_date: '2026-12-04' }, 1)
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('configures, tests and synchronizes a selected source without exposing JSON in the main workflow', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const request = { source: 'tushare', dataset: 'fund_nav', params: { symbol: '000001.OF', start_date: '2026-12-03', end_date: '2026-12-04' } }
  const plan = { id: 'fund-nav', name: '场外基金净值更新', request, priority: 0, enabled: false, interval_minutes: 1440 }
  const source: ManagedDataSourceItem = { name: 'pbcio.research:tushare', source_name: 'tushare', extension_id: 'pbcio.research', catalog_id: 'pbcio.research', display_name: 'Tushare',
    datasets: ['fund_nav'], dataset_labels: { fund_nav: '基金净值' }, config_fields: [{ name: 'token', label: 'API Token', secret: true }, { name: 'timeout', label: '超时', default: 20 }],
    config: { token: '********', timeout: 20 }, enabled: true, configured: true, update_plans: [plan] }
  const save = vi.spyOn(api, 'pbcioSaveSource').mockResolvedValue({ saved: true })
  const test = vi.spyOn(api, 'pbcioTestSource').mockResolvedValue({ status: 'succeeded', message: '测试通过，已获取测试数据', published: false })
  const job = { id: 'synthetic-job', status: 'succeeded', request, priority: 0, attempts: 1, created_at: '2026-12-06T00:00:00+00:00', started_at: null, finished_at: null, error: null, result: { rows_received: 2 } }
  const sync = vi.spyOn(api, 'pbcioSync').mockResolvedValue({ job })
  vi.spyOn(api, 'pbcioJob').mockResolvedValue({ job })
  const untouched = { ...plan, id: 'other-source', request: { ...request, source: 'other' } }
  vi.spyOn(api, 'pbcioSources').mockResolvedValue({ sources: [], schedules: [plan, untouched], routes: {}, generation: 1 })
  const schedules = vi.spyOn(api, 'pbcioSchedules').mockResolvedValue({})
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  const click = async (label: string) => {
    const button = [...host.querySelectorAll('button')].find(item => item.textContent === label)!
    expect(button).toBeTruthy()
    await act(async () => button.click())
    await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  }
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><SourceDetail source={source} refresh={vi.fn()} /></QueryClientProvider></MemoryRouter>))
    expect(host.querySelector('[aria-label="超时"]')?.closest('details')).not.toBeNull()
    expect(host.textContent).not.toContain('附加同步参数')
    expect(host.textContent).not.toContain('在用 A 股行情能力')
    expect(host.querySelector('[aria-label="同步内容"]')?.textContent).toContain('场外基金净值更新')
    await click('保存配置')
    expect(save).toHaveBeenCalledExactlyOnceWith('tushare', { token: '********', timeout: 20 })
    await click('测试连接')
    expect(test).toHaveBeenCalledExactlyOnceWith('tushare')
    expect(host.textContent).toContain('测试通过')
    await click('立即同步')
    expect(sync).toHaveBeenCalledExactlyOnceWith('tushare', 'fund_nav', request.params, 0)
    expect(host.textContent).toContain('接收 2 条')
    const auto = [...host.querySelectorAll('label')].find(label => label.textContent?.includes('每天'))!.querySelector('input')!
    await act(async () => auto.click())
    await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
    expect(schedules).toHaveBeenCalledWith([{ ...plan, enabled: true }, untouched])
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('reads a specified fund share instead of the market update and shows disclosure coverage counts', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const request = { source: 'csrc_eid', dataset: 'fund_nav', params: { rolling_days: 1 } }
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:csrc_eid', source_name: 'csrc_eid', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '证监会基金电子披露', datasets: ['fund_nav'], config_fields: [], config: {}, enabled: true, configured: true,
    update_plans: [{ id: 'nav', enabled: false, request }],
  }
  const receipt: ResearchJob = {
    id: 'nav-job', request, status: 'partial', attempts: 1, created_at: '2026-12-06T00:00:00Z',
    started_at: null, finished_at: null, error: null, result: { rows_received: 2, metadata: {
      raw_record_count: 6, missing_unit_nav_rows: 3, unregistered_fund_shares: 1,
      resolved_fund_level_conflicts: 2, missing_disclosed_share_nav: 1,
      fund_level_companion_nav_rows: 1, money_market_without_unit_nav_rows: 1,
      unresolved_unit_nav_rows: 1, money_market_disclosure_check: 'unavailable',
    } },
  }
  const sync = vi.spyOn(api, 'pbcioSync').mockResolvedValue({ job: receipt })
  vi.spyOn(api, 'pbcioJob').mockResolvedValue({ job: receipt })
  const client = new QueryClient()
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<MemoryRouter initialEntries={['/settings?symbol=110022.OF']}><QueryClientProvider client={client}><SourceDetail source={source} refresh={vi.fn()} /></QueryClientProvider></MemoryRouter>))
    expect(host.textContent).toContain('基金份额代码')
    expect(host.querySelector('input[type="password"]')).toBeNull()
    const button = [...host.querySelectorAll('button')].find(item => item.textContent === '立即同步')!
    await act(async () => button.click())
    await act(async () => new Promise(resolve => setTimeout(resolve, 30)))
    expect(sync).toHaveBeenCalledExactlyOnceWith('csrc_eid', 'fund_nav', { symbol: '110022.OF' }, 1)
    expect(host.textContent).toMatch(/原始披露\s*6/)
    expect(host.textContent).toMatch(/未披露单位净值\s*3/)
    expect(host.textContent).toMatch(/同公告已有份额净值的基金层记录\s*1/)
    expect(host.textContent).toMatch(/货币基金披露记录\s*1/)
    expect(host.textContent).toMatch(/单位净值待核记录\s*1/)
    expect(host.textContent).toContain('货币基金披露筛选暂不可用')
    expect(host.textContent).toMatch(/目录未匹配\s*1/)
    expect(host.textContent).toMatch(/已按份额核对\s*2/)
    expect(host.textContent).toMatch(/份额净值缺失\s*1/)
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
  }
})

it('carries the selected bond and valuation dates into the existing source card', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:ifind', source_name: 'ifind', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '同花顺 iFinD', datasets: ['bond_profiles', 'bond_valuation'],
    dataset_labels: { bond_profiles: '债券资料', bond_valuation: '债券估值' },
    config: {}, config_fields: [], enabled: true, configured: true,
  }
  const sync = vi.spyOn(api, 'pbcioSync').mockResolvedValue({})
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  const link = '/research/sources?source=ifind&dataset=bond_valuation&symbol=SAMPLE.IB&start_date=2026-01-05&end_date=2026-01-07'
  try {
    await act(async () => root.render(<MemoryRouter initialEntries={[link]}><QueryClientProvider client={client}>
      <SourceDetail source={source} refresh={vi.fn()} />
    </QueryClientProvider></MemoryRouter>))
    expect(host.querySelector<HTMLInputElement>('[aria-label="指定代码"]')?.value).toBe('SAMPLE.IB')
    expect(host.querySelector<HTMLInputElement>('[aria-label="估值开始日期"]')?.value).toBe('2026-01-05')
    expect(host.querySelector<HTMLInputElement>('[aria-label="估值结束日期"]')?.value).toBe('2026-01-07')
    const submit = [...host.querySelectorAll('button')].find(button => button.textContent === '立即同步')!
    await act(async () => submit.click())
    expect(sync).toHaveBeenCalledExactlyOnceWith('ifind', 'bond_valuation',
      { symbol: 'SAMPLE.IB', start_date: '2026-01-05', end_date: '2026-01-07' }, 1)
  } finally {
    await act(async () => root.unmount())
    client.clear()
    host.remove()
  }
})

it('selects all published ChinaBond curves and shows the returned history instead of the requested dates', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:chinabond', source_name: 'chinabond', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '中债', datasets: ['catalog', 'yield_curve'], config: {}, config_fields: [], enabled: true, configured: true,
    dataset_choices: { yield_curve: [{ symbol: '', label: '全部三条公开曲线' }, { symbol: 'CGB.CN', label: '中债国债收益率曲线' }] },
    update_plans: [{ id: 'dated', enabled: true, request: { source: 'chinabond', dataset: 'yield_curve',
      params: { symbol: 'CGB.CN', curve: 'CGB.CN', start_date: '2026-12-01', end_date: '2026-12-07' } } }],
  }
  const job: ResearchJob = {
    id: 'bond-history', status: 'succeeded', error: null, attempts: 1,
    request: { source: 'chinabond', dataset: 'yield_curve', params: {} },
    created_at: '2026-12-07', started_at: '2026-12-07', finished_at: '2026-12-07',
    result: { rows_received: 92, metadata: {
      coverage_scope: 'publisher_observations', observed_start: '2026-12-02', observed_end: '2026-12-07', observed_days: 4,
    } },
  }
  const sync = vi.spyOn(api, 'pbcioSync').mockResolvedValue({ job })
  vi.spyOn(api, 'pbcioJob').mockResolvedValue({ job })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}>
      <SourceDetail source={source} refresh={vi.fn()} />
    </QueryClientProvider></MemoryRouter>))
    const select = host.querySelector<HTMLSelectElement>('[aria-label="选择指标"]')!
    await act(async () => {
      select.value = ''
      select.dispatchEvent(new Event('change', { bubbles: true }))
      host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click()
    })
    const submit = [...host.querySelectorAll('button')].find(button => button.textContent === '立即同步')!
    await act(async () => submit.click())
    expect(sync).toHaveBeenCalledExactlyOnceWith('chinabond', 'yield_curve', { start_date: '2026-12-01', end_date: '2026-12-07' }, 1)
    await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
    expect(host.textContent).toContain('源方观察日 2026-12-02 至 2026-12-07，共 4 日')
  } finally {
    await act(async () => root.unmount())
    client.clear()
    host.remove()
  }
})

it('shows permission, upstream, and not-synced source health separately', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const source: ManagedDataSourceItem = {
    name: 'pbcio.research:audit', source_name: 'audit', extension_id: 'pbcio.research', catalog_id: 'pbcio.research',
    display_name: '健康状态样本', datasets: ['daily', 'fund_nav'],
    dataset_labels: { daily: '日线', fund_nav: '基金净值' },
    config_fields: [], config: {}, enabled: true, configured: true,
    health: {
      daily: { status: 'failed', display_status: 'permission_failed', error: '权益未开通' },
      fund_nav: { status: 'not_synced', display_status: 'not_synced' },
    },
  }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(
      <MemoryRouter><QueryClientProvider client={client}>
        <SourceDetail source={source} refresh={vi.fn()} />
      </QueryClientProvider></MemoryRouter>,
    ))
    expect(host.textContent).toContain('权限失败')
    expect(host.textContent).toContain('权益未开通')
    expect(host.textContent).toContain('未同步')
    expect(host.textContent).not.toContain('上游失败')
  } finally {
    await act(async () => root.unmount())
    client.clear()
    host.remove()
  }
})

it('surfaces the pipeline projection error banner on the research sources entry', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  vi.spyOn(api, 'pbcioSources').mockResolvedValue({
    sources: [], routes: {}, schedules: [], generation: 1,
    native_pipeline_health: {
      daily: {
        status: 'succeeded', job_id: 'pipeline-7', target_date: '2026-12-11',
        rows_received: 42, latest_date: '2026-12-11', error_category: null,
        checked_at: '2026-12-11T15:35:00+08:00', projection_source: 'pipeline_job_receipt',
      },
      _projection_error: {
        status: 'projection_error', error_category: 'unconfirmed_failed_job',
        error: '最近终态失败任务 job-9 无法确认是否为管道作业',
        job_id: 'job-9', checked_at: '2026-12-11T16:00:00+08:00',
      },
    },
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(
      <MemoryRouter initialEntries={['/research/sources']}>
        <QueryClientProvider client={client}><Sources /></QueryClientProvider>
      </MemoryRouter>,
    ))
    await act(async () => new Promise(resolve => setTimeout(resolve, 30)))
    const banner = host.querySelector<HTMLElement>('[aria-label="投影失败"]')
    expect(banner).not.toBeNull()
    expect(banner!.textContent).toContain('投影失败')
    expect(banner!.textContent).toContain('最近一次失败任务无法确认是否为管道作业')
    expect(banner!.textContent).toContain('2026-12-11T16:00:00+08:00')
    // P3: 原码收进技术详情, 不出现在横幅正文
    const details = banner!.querySelector('details')
    expect(details).not.toBeNull()
    expect(details!.textContent).toContain('unconfirmed_failed_job')
    expect(banner!.textContent).not.toContain('投影失败：unconfirmed_failed_job')
    // P1: 本文件 mock 掉了 SettingsDataSourcesPanel, 真实管道段不挂载, DOM 计数
    // 在此恒为 1(空真), 不作证据; 改为断言 SourceManager 向内嵌面板真实传递了
    // 跳过管道段的指令。设置入口的真实 DOM 计数与 hideNativePipeline 不渲染的
    // 直接证据见 DataSources.test。
    expect(sourceDetailParent.panelProps?.hideNativePipeline).toBe(true)
    // P2/P3: 底注统一为人话, 不含内部术语
    expect(host.textContent).toContain('数据来自最近一次管道运行回执')
    expect(host.textContent).not.toContain('pipeline job receipt')
    expect(host.textContent).not.toContain('单向投影')
    // 数据集行仍按回执事实显示, 三键行值不再回退英文枚举
    expect(host.textContent).toContain('历史日线')
    expect(host.textContent).toContain('指数日线')
    expect(host.textContent).toContain('个股维表')
    expect(host.textContent).toContain('技术指标')
    expect(host.textContent).not.toContain('index_daily')
    expect(host.textContent).toContain('pipeline-7')
  } finally {
    await act(async () => root.unmount())
    client.clear()
    host.remove()
  }
})
