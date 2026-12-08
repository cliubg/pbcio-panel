// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it } from 'vitest'
import type { IndexAnalysis } from '@/lib/pbcioTypes'
import { IndexDataSourceStatus } from './IndexDataSourceStatus'

let root: Root
let host: HTMLDivElement

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
})

function data(inputs: IndexAnalysis['inputs']): IndexAnalysis {
  return {
    symbol: '000001.SH',
    bond_market: 'CN',
    fear_greed: { available: false },
    erp: { available: false },
    metrics: { available: false },
    sources: { daily: ['tsp'], valuation: [], bond: ['chinabond'] },
    inputs,
  }
}

it('shows the actual row count and cutoff for every available input', async () => {
  await act(async () => root.render(<MemoryRouter><IndexDataSourceStatus symbol="000001.SH" data={data({
    daily: {
      dataset: 'daily', available: true, source: 'tsp', source_registered: true,
      row_count: 1924, first_date: '2019-01-02', latest_date: '2026-12-08',
    },
    valuation: {
      dataset: 'index_valuation', available: false, source_registered: false,
      row_count: 0, reason: '未找到指数估值来源',
    },
    bond: {
      dataset: 'yield_curve', available: true, source: 'chinabond', source_registered: true,
      row_count: 2240, first_date: '2019-01-02', latest_date: '2026-12-08',
    },
  })} /></MemoryRouter>))

  expect(host.textContent).toContain('1,924 行 · 截至 2026-12-08')
  expect(host.textContent).toContain('2,240 行 · 截至 2026-12-08')
  expect(host.textContent).toContain('读取区间 2019-01-02 → 2026-12-08')
  expect(host.textContent).toContain('未同步来源')
  expect(host.textContent).toContain('未找到指数估值来源')
  expect(host.querySelector('a[href*="dataset=daily"]')).not.toBeNull()
  expect(host.querySelector('a[href*="dataset=yield_curve"]')).not.toBeNull()
  expect(host.querySelector('a[href*="return_to=index-analysis"]')).not.toBeNull()
  expect(host.querySelector('a[href*="dataset=daily"][href*="source_view=market"]')).not.toBeNull()
  expect(host.querySelector('a[href*="dataset=daily"][href*="source=tsp"]')).toBeNull()
  expect(host.querySelector('a[href*="dataset=yield_curve"][href*="source=chinabond"]')).not.toBeNull()
})

it('distinguishes a registered source from a missing source when no rows exist', async () => {
  await act(async () => root.render(<MemoryRouter><IndexDataSourceStatus symbol="000001.SH" data={data({
    daily: { dataset: 'daily', available: true, source: 'tsp', source_registered: true, row_count: 1, latest_date: '2026-12-08' },
    valuation: { dataset: 'index_valuation', available: false, source: 'csi', source_registered: true, row_count: 0 },
    bond: { dataset: 'yield_curve', available: false, source_registered: false, row_count: 0 },
  })} /></MemoryRouter>))

  expect(host.textContent).toContain('来源已登记')
  expect(host.textContent).toContain('csi')
  expect(host.textContent).toContain('尚无已发布记录')
  expect(host.textContent).toContain('缺口')
})
