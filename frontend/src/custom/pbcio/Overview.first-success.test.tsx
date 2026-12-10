// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { Overview } from './Strategies'
import { api, pbcioFirstSuccessUrl } from '@/lib/api'

let host: HTMLDivElement
let root: Root
let client: QueryClient

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  vi.spyOn(api, 'pbcioCoverage').mockResolvedValue({ datasets: [], generation: 1 })
  vi.spyOn(api, 'pbcioQuant').mockResolvedValue({ strategies: [] })
  vi.spyOn(api, 'pbcioFavorites').mockResolvedValue({ symbols: [] })
  vi.spyOn(api, 'pbcioCatalog').mockResolvedValue({ items: [], total: 0 })
  vi.spyOn(api, 'pbcioJobs').mockResolvedValue({ jobs: [] })
  vi.spyOn(api, 'pbcioSamples').mockResolvedValue({
    schema_version: 1,
    active_bundle_id: 'pbcio-demo-2026-12-01-v1',
    provider_id: 'pbcio.demo.bundle',
    provider_kind: 'bundled_sample',
    data_origin: 'synthetic',
    as_of: '2026-12-01',
    read_only: true,
    network_required: false,
    credential_required: false,
    tasks: [],
    health: { status: 'ready' },
  })
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ configured: false }), { status: 200, headers: { 'content-type': 'application/json' } })))
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('shows a clickable offline sample entry on the overview', async () => {
  await act(async () => root.render(
    <MemoryRouter>
      <QueryClientProvider client={client}><Overview /></QueryClientProvider>
    </MemoryRouter>,
  ))
  await act(async () => new Promise(resolve => setTimeout(resolve, 0)))

  const link = host.querySelector<HTMLAnchorElement>('a[aria-label="打开离线样本研究"]')
  expect(link).not.toBeNull()
  expect(link?.getAttribute('href')).toBe(pbcioFirstSuccessUrl())
  expect(link?.getAttribute('href')).toContain('data_mode=sample')
  expect(link?.getAttribute('href')).toContain('bundle_id=pbcio-demo-2026-12-01-v1')
  expect(host.textContent).toContain('离线样本研究')
  expect(host.textContent).toContain('无需私人密钥或 AI')
})
