// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { CATEGORY_OPTIONS, INVALIDATE_KEYS, SettingsBackupPanel } from './Backup'
import { QK } from '@/lib/queryKeys'

const mocks = vi.hoisted(() => ({
  exportUrl: vi.fn(),
  inspect: vi.fn(),
  apply: vi.fn(),
}))
vi.mock('@/lib/api', () => ({
  api: {
    configBackupExportUrl: mocks.exportUrl,
    configBackupInspect: mocks.inspect,
    configBackupApply: mocks.apply,
  },
}))
vi.mock('@/components/Toast', () => ({ toast: vi.fn() }))
vi.mock('@/lib/strategyLibrary', () => ({
  notifyStrategyLibraryChanged: vi.fn(),
  STRATEGY_LIBRARY_QUERY_KEYS: [] as unknown as readonly (readonly unknown[])[],
}))

const INSPECT_RESULT = {
  created_at: '2026-12-10T00:00:00+08:00',
  app_version: '0.4.3',
  has_secrets: true,
  categories: [
    { key: 'research_config', label: '研究来源与计划配置', count: 1, conflicts: 0 },
    { key: 'secrets', label: '密钥', count: 1, conflicts: 0 },
  ],
  total_files: 2,
  conflict_files: 0,
  out_of_scope_files: 0,
}

const APPLY_RESULT = {
  categories: [
    { key: 'research_config', label: '研究来源与计划配置', imported: 1, skipped_conflict: 0, failed: [] },
  ],
  preferences_merged: false,
  secrets_merged: false,
  skipped_unselected: 1,
  out_of_scope_files: 0,
  reload_hints: {},
}

let root: Root | undefined
let qc: QueryClient
const node = document.createElement('div')
document.body.appendChild(node)

const button = (text: string) =>
  [...node.querySelectorAll('button')].find((el) => el.textContent?.trim() === text)!
const checkboxFor = (labelText: string) =>
  [...node.querySelectorAll('label')]
    .find((el) => el.textContent?.includes(labelText))
    ?.querySelector<HTMLInputElement>('input[type="checkbox"]')

async function click(el: HTMLElement) {
  expect(el).toBeTruthy()
  await act(async () => el.click())
}

async function render(mode: 'all' | 'export' | 'import' = 'all') {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  root = createRoot(node)
  await act(async () =>
    root!.render(
      <MemoryRouter initialEntries={['/settings?tab=backup']}>
        <QueryClientProvider client={qc}>
          <SettingsBackupPanel mode={mode} />
        </QueryClientProvider>
      </MemoryRouter>,
    ),
  )
}

async function pick(filename = 'backup.zip') {
  const input = node.querySelector<HTMLInputElement>('input[type="file"]')!
  Object.defineProperty(input, 'files', { configurable: true, value: [new File(['data'], filename)] })
  await act(async () => input.dispatchEvent(new Event('change', { bubbles: true })))
}

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  Object.values(mocks).forEach((fn) => fn.mockReset())
  mocks.exportUrl.mockReturnValue('blob:test')
  mocks.inspect.mockResolvedValue(INSPECT_RESULT)
  mocks.apply.mockResolvedValue(APPLY_RESULT)
})

afterEach(() => {
  act(() => root?.unmount())
  root = undefined
  qc?.clear()
  node.innerHTML = ''
})

it('includes research_config in the default plain export and keeps secrets explicit (M06/T09)', async () => {
  const option = CATEGORY_OPTIONS.find((c) => c.key === 'research_config')
  expect(option).toBeTruthy()
  expect(option!.sensitive).toBeUndefined()

  await render('export')
  const research = checkboxFor('研究来源与计划配置')!
  expect(research).toBeTruthy()
  expect(research.checked).toBe(true)

  // 密钥与访问凭证仍需显式选择
  expect(checkboxFor('密钥（API Key）')!.checked).toBe(false)
  expect(checkboxFor('访问凭证')!.checked).toBe(false)

  // “全选普通配置”同样包含研究配置, 不带回密钥
  await click(button('全选普通配置'))
  expect(checkboxFor('研究来源与计划配置')!.checked).toBe(true)
  expect(checkboxFor('密钥（API Key）')!.checked).toBe(false)
  expect(checkboxFor('访问凭证')!.checked).toBe(false)
})

it('preselects research_config on inspect and invalidates pbcio and data-source queries after apply', async () => {
  await render('import')
  const invalidated = vi.spyOn(qc, 'invalidateQueries')
  await pick('backup.zip')
  await vi.waitFor(() => expect(mocks.inspect).toHaveBeenCalledTimes(1))

  // 普通类别预选, 敏感类别仍需显式勾选
  const research = node.querySelector<HTMLInputElement>('input[aria-label="导入 研究来源与计划配置"]')!
  const secrets = node.querySelector<HTMLInputElement>('input[aria-label="导入 密钥"]')!
  expect(research.checked).toBe(true)
  expect(secrets.checked).toBe(false)

  await click(button('导入所选 1 个类别'))
  await click(button('确认导入'))
  await vi.waitFor(() => expect(mocks.apply).toHaveBeenCalledTimes(1))
  expect(mocks.apply.mock.calls[0][2]).toEqual(['research_config'])

  // 导入成功后失效研究域根键 (pbcioSources/Coverage/Jobs/Favorites) 与自定义数据源键
  await vi.waitFor(() => expect(invalidated).toHaveBeenCalledWith({ queryKey: QK.pbcioRoot }))
  expect(invalidated).toHaveBeenCalledWith({ queryKey: QK.dataSources })
  expect(INVALIDATE_KEYS).toContainEqual(QK.pbcioRoot)
})
