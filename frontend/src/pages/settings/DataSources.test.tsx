// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, useSearchParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api, type ExtDataConfig } from '@/lib/api'
import { SettingsDataSourcesPanel } from './DataSources'

vi.mock('./Keys', () => ({ TickFlowKeySection: () => <div>原有连接设置</div>, TierHelpPopover: () => null, useInvalidateTierRelated: () => vi.fn() }))
vi.mock('@/lib/useSharedQueries', () => ({ usePreferences: () => ({ data: { daily_data_provider: 'tickflow', adj_factor_provider: 'same_as_daily' } }), useCapabilities: () => ({ data: { capabilities: {}, label: 'free' } }) }))
vi.mock('@/extensions/ExtensionSlot', () => ({ ExtensionSlot: ({ name, context }: { name: string; context: { source?: { display_name: string } } }) => name === 'settings.data-sources.detail' ? <div>连接设置：{context.source?.display_name}</div> : null }))

afterEach(() => vi.restoreAllMocks())

beforeEach(() => {
  vi.spyOn(api, 'pbcioSources').mockResolvedValue({
    sources: [], routes: {}, schedules: [], generation: 1,
    native_pipeline_health: {
      daily: {
        status: 'succeeded', job_id: 'pipeline-7', target_date: '2026-12-11',
        rows_received: 42, latest_date: '2026-12-11', error_category: null,
        checked_at: '2026-12-11T15:35:00+08:00', projection_source: 'pipeline_job_receipt',
      },
    },
  })
  vi.spyOn(api, 'dataStatus').mockResolvedValue({
    last_pipeline_run: '2026-12-10T15:35:00+08:00',
    next_pipeline_run: '2026-12-11T15:35:00+08:00',
  } as unknown as Awaited<ReturnType<typeof api.dataStatus>>)
})

it('shows original and contributed sources as the same cards and opens details without another tab page', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  vi.spyOn(api, 'dataSources').mockResolvedValue({
    builtin: [{ name: 'tickflow', display_name: 'TickFlow', datasets: ['daily'] }],
    plugins: [{ name: 'fuyao', display_name: 'Fuyao', datasets: ['daily'], runtime: 'python',
      available: true, status: 'ok', description: '', install_hint: '', api_key_env: 'FUYAO_API_KEY' }],
    custom: [], errors: [], config_dir: '/synthetic/data_sources',
    managed: [{ name: 'pbcio.research:tushare', source_name: 'tushare', catalog_id: 'pbcio.research', extension_id: 'pbcio.research',
      display_name: 'Tushare', datasets: ['fund_nav'], dataset_labels: { fund_nav: '基金净值' }, config_fields: [], config: {}, enabled: true, configured: true },
    { name: 'pbcio.research:fuyao', source_name: 'fuyao', native_plugin: 'fuyao', catalog_id: 'pbcio.research', extension_id: 'pbcio.research',
      display_name: 'Fuyao 股指期货', datasets: ['futures_daily'], config_fields: [], config: {}, enabled: true, configured: true }],
  })
  vi.spyOn(api, 'capabilityMatrix').mockResolvedValue({ capabilities: [], tickflow_tier: 'free' } as unknown as Awaited<ReturnType<typeof api.capabilityMatrix>>)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  function SourceRoute() {
    const [params] = useSearchParams()
    return <output id="source-route">{params.get('source_view')} {params.get('source')}</output>
  }
  try {
    await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><SettingsDataSourcesPanel /><SourceRoute /></QueryClientProvider></MemoryRouter>))
    await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
    expect(host.textContent).toContain('TickFlow')
    expect(host.textContent).toContain('Tushare')
    expect(host.textContent).toContain('基金净值')
    expect(host.querySelectorAll('[aria-label="配置 Fuyao"]')).toHaveLength(1)
    expect(host.querySelector('[aria-label="配置 Fuyao 股指期货"]')).toBeNull()
    expect(host.textContent).not.toContain('在用 A 股行情能力')
    expect(host.textContent).not.toContain('数据链路与更新')
    const source = host.querySelector<HTMLElement>('[aria-label="配置 Tushare"]')!
    expect(source).not.toBeNull()
    await act(async () => source.click())
    await act(async () => new Promise(resolve => setTimeout(resolve, 180)))
    expect(host.textContent).toContain('连接设置：Tushare')
    await act(async () => source.querySelector<HTMLButtonElement>('[aria-label="套用 Tushare"]')!.click())
    expect(host.querySelector('#source-route')?.textContent).toBe('routing pbcio.research:tushare')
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

it('uses the native pull controls for plans that share the selected source credential', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const extension = (id: string, label: string, key: string): ExtDataConfig => ({
    id, label, mode: 'snapshot', fields: [], created_at: '', updated_at: '',
    pull: {
      url: 'https://example.invalid/data', method: 'GET', enabled: true, schedule_minutes: 1440, response_path: 'data',
      auth: { type: 'header', header: 'X-api-key', key_ref: key },
    },
  })
  let configs = [extension('ext_gn_ths', '扩展概念', 'fuyao_api_key'), extension('ext_hy_ths', '扩展行业', 'fuyao_api_key'),
    extension('unrelated', '另一来源的计划', 'other_api_key')]
  vi.spyOn(api, 'dataSources').mockResolvedValue({
    builtin: [], custom: [], errors: [], config_dir: '/synthetic/data_sources',
    plugins: [{ name: 'fuyao', display_name: 'Fuyao', datasets: ['financial'], runtime: 'python',
      available: true, status: 'ok', description: '', install_hint: '', api_key_env: 'FUYAO_API_KEY' }],
  })
  vi.spyOn(api, 'capabilityMatrix').mockResolvedValue({ capabilities: [] })
  vi.spyOn(api, 'extDataList').mockImplementation(async () => ({ items: configs }))
  const save = vi.spyOn(api, 'extDataPullEnabled').mockImplementation(async (id, enabled) => {
    configs = configs.map(config => config.id === id ? { ...config, pull: { ...config.pull!, enabled } } : config)
    return { status: 'ok', pull: configs.find(config => config.id === id)!.pull! }
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  const syncSwitch = () => host.querySelector<HTMLButtonElement>('[aria-label="定时拉取 扩展概念"]')
  const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(30) })
  vi.useFakeTimers()
  try {
    await act(async () => root.render(<MemoryRouter initialEntries={['/settings?source=fuyao']}>
      <QueryClientProvider client={client}><SettingsDataSourcesPanel /></QueryClientProvider>
    </MemoryRouter>))
    await flush()
    await flush()
    expect(host.textContent).toContain('扩展概念')
    expect(host.textContent).toContain('扩展行业')
    expect(host.textContent).not.toContain('另一来源的计划')
    expect(syncSwitch()?.getAttribute('aria-checked')).toBe('true')
    configs = configs.map(config => config.id === 'ext_gn_ths' ? { ...config, pull: { ...config.pull!,
      last_run: '2026-12-04T02:00:00Z', last_status: 'success', last_message: '25 rows @ 2026-12-04',
    } } : config)
    await act(async () => { await vi.advanceTimersByTimeAsync(15000) })
    await flush()
    expect(host.textContent).toContain('写入 25 行 · 归档日期 2026-12-04')
    await act(async () => syncSwitch()!.click())
    await flush()
    await flush()
    expect(save).toHaveBeenCalledExactlyOnceWith('ext_gn_ths', false)
    expect(syncSwitch()?.getAttribute('aria-checked')).toBe('false')
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
    vi.useRealTimers()
  }
})

it('tests each native TongdaXin capability from the original source detail on demand', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  vi.spyOn(api, 'dataSources').mockResolvedValue({
    builtin: [], custom: [], errors: [], config_dir: '/synthetic/data_sources',
    plugins: [{ name: 'tdxquant', display_name: 'TdxQuant', origin: 'builtin',
      datasets: ['minute', 'depth5', 'full_minute'], runtime: 'python', available: true,
      can_test: true, status: 'ok', description: '', install_hint: '', api_key_env: 'TDXQUANT_API_KEY' }],
  })
  vi.spyOn(api, 'capabilityMatrix').mockResolvedValue({ capabilities: [] })
  const test = vi.spyOn(api, 'testDataSource').mockImplementation(async (provider, dataset) => ({
    provider, dataset, rows: dataset === 'depth5' ? 1 : 0, columns: [], preview: [],
    ...(dataset === 'full_minute' ? { error: '通达信服务端暂未接受当前取数请求' } : {}),
  }))
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div'); document.body.append(host)
  const root = createRoot(host)
  const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(40) })
  vi.useFakeTimers()
  try {
    await act(async () => root.render(<MemoryRouter initialEntries={['/settings?source=tdxquant']}>
      <QueryClientProvider client={client}><SettingsDataSourcesPanel /></QueryClientProvider>
    </MemoryRouter>))
    await flush()
    await flush()
    expect(test).not.toHaveBeenCalled()
    const dataset = host.querySelector<HTMLSelectElement>('[aria-label="试拉数据类型"]')!
    const fetch = host.querySelector<HTMLButtonElement>('[aria-label="试拉 TdxQuant"]')!
    expect(dataset).not.toBeNull()
    expect(fetch).not.toBeNull()
    const choose = async (name: string) => act(async () => {
      dataset.value = name
      dataset.dispatchEvent(new Event('change', { bubbles: true }))
    })
    await choose('depth5')
    await act(async () => fetch.click())
    await flush()
    expect(test).toHaveBeenLastCalledWith('tdxquant', 'depth5', ['000001.SZ'])
    expect(host.textContent).toContain('收到 1 条样本')
    await choose('full_minute')
    await act(async () => fetch.click())
    await flush()
    expect(test).toHaveBeenLastCalledWith('tdxquant', 'full_minute', ['000001.SZ'])
    expect(host.textContent).toContain('通达信服务端暂未接受当前取数请求')
    expect(host.textContent).not.toContain('收到 1 条样本')
  } finally {
    await act(async () => root.unmount())
    client.clear(); host.remove()
    vi.useRealTimers()
  }
})

it('shows native pipeline receipts and next schedule in the source module', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  vi.spyOn(api, 'dataSources').mockResolvedValue({
    builtin: [], plugins: [], custom: [], errors: [], config_dir: '/synthetic/data_sources', managed: [],
  })
  vi.spyOn(api, 'capabilityMatrix').mockResolvedValue({
    capabilities: [], tickflow_tier: 'free',
  } as unknown as Awaited<ReturnType<typeof api.capabilityMatrix>>)
  vi.spyOn(api, 'pbcioSources').mockResolvedValue({
    sources: [], routes: {}, schedules: [], generation: 1,
    native_pipeline_health: {
      daily: {
        status: 'succeeded', job_id: 'pipeline-7', target_date: '2026-12-11',
        rows_received: 42, latest_date: '2026-12-11', error_category: null,
        checked_at: '2026-12-11T15:35:00+08:00', projection_source: 'pipeline_job_receipt',
      },
      index_daily: {
        status: 'failed', job_id: 'pipeline-failed', target_date: '2026-12-11',
        rows_received: null, latest_date: null, error_category: 'upstream_failed',
        checked_at: '2026-12-11T15:36:00+08:00', projection_source: 'pipeline_job_receipt',
      },
    },
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(
      <MemoryRouter><QueryClientProvider client={client}><SettingsDataSourcesPanel /></QueryClientProvider></MemoryRouter>,
    ))
    await act(async () => new Promise(resolve => setTimeout(resolve, 30)))
    expect(host.textContent).toContain('原生数据管道')
    expect(host.textContent).toContain('pipeline-7')
    expect(host.textContent).toContain('2026-12-11')
    expect(host.textContent).toContain('42')
    expect(host.textContent).toContain('回执时间')
    expect(host.textContent).toContain('2026-12-11T15:35:00+08:00')
    expect([...host.querySelectorAll('a')].some(link => link.getAttribute('href') === '/data?job=pipeline-7')).toBe(true)
    expect([...host.querySelectorAll('button')].some(button => button.textContent === '失败重跑')).toBe(true)
    expect(host.textContent).toContain('下次计划 2026-12-11T15:35:00+08:00')
  } finally {
    await act(async () => root.unmount())
    client.clear()
    host.remove()
  }
})

it('shows the pipeline projection error as a visible banner in settings data sources', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  vi.spyOn(api, 'dataSources').mockResolvedValue({
    builtin: [], plugins: [], custom: [], errors: [], config_dir: '/synthetic/data_sources', managed: [],
  })
  vi.spyOn(api, 'capabilityMatrix').mockResolvedValue({
    capabilities: [], tickflow_tier: 'free',
  } as unknown as Awaited<ReturnType<typeof api.capabilityMatrix>>)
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
      <MemoryRouter><QueryClientProvider client={client}><SettingsDataSourcesPanel /></QueryClientProvider></MemoryRouter>,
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
    // P1: 设置入口同页只出现一次管道呈现
    expect(host.querySelectorAll('[aria-label="原生数据管道回执"]')).toHaveLength(1)
    // P2: 数据集名统一中文、底注统一人话且不含内部术语; 三键行值不回退英文枚举
    expect(host.textContent).toContain('历史日线')
    expect(host.textContent).toContain('指数日线')
    expect(host.textContent).toContain('个股维表')
    expect(host.textContent).toContain('技术指标')
    expect(host.textContent).not.toContain('index_daily')
    expect(host.textContent).toContain('数据来自最近一次管道运行回执')
    expect(host.textContent).not.toContain('pipeline job receipt')
    expect(host.textContent).not.toContain('单向投影')
    // 数据集行仍按回执事实显示
    expect(host.textContent).toContain('pipeline-7')
  } finally {
    await act(async () => root.unmount())
    client.clear()
    host.remove()
  }
})

it('skips the native pipeline section when the panel is embedded with hideNativePipeline', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  vi.spyOn(api, 'dataSources').mockResolvedValue({
    builtin: [], plugins: [], custom: [], errors: [], config_dir: '/synthetic/data_sources', managed: [],
  })
  vi.spyOn(api, 'capabilityMatrix').mockResolvedValue({
    capabilities: [], tickflow_tier: 'free',
  } as unknown as Awaited<ReturnType<typeof api.capabilityMatrix>>)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(
      <MemoryRouter><QueryClientProvider client={client}><SettingsDataSourcesPanel hideNativePipeline /></QueryClientProvider></MemoryRouter>,
    ))
    await act(async () => new Promise(resolve => setTimeout(resolve, 30)))
    // P1 直接证据: 内嵌场景跳过管道段, 同页不会出现第二套管道表/横幅
    expect(host.querySelectorAll('[aria-label="原生数据管道回执"]')).toHaveLength(0)
    expect(host.querySelector('[aria-label="投影失败"]')).toBeNull()
  } finally {
    await act(async () => root.unmount())
    client.clear()
    host.remove()
  }
})
