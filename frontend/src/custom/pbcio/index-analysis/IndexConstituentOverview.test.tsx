// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it } from 'vitest'
import { IndexConstituentOverview, summarizeIndexConstituents } from './IndexConstituentOverview'

const rows = [
  { snapshot_date: '2026-11-30', constituent_symbol: '600999.SH', constituent_code: '600999', constituent_exchange: 'SH', constituent_name: '旧快照' },
  { snapshot_date: '2026-12-08', constituent_symbol: '688001.SH', constituent_code: '688001', constituent_exchange: 'SH', constituent_name: '科创甲', weight: 0.1 },
  { snapshot_date: '2026-12-08', constituent_symbol: '600001.SH', constituent_code: '600001', constituent_exchange: 'SH', constituent_name: '沪市甲', weight: 0.2 },
  { snapshot_date: '2026-12-08', constituent_symbol: '300001.SZ', constituent_code: '300001', constituent_exchange: 'SZ', constituent_name: '创业甲' },
  { snapshot_date: '2026-12-08', constituent_symbol: '000001.SZ', constituent_code: '000001', constituent_exchange: 'SZ', constituent_name: '深市甲', weight: 0.15 },
  { snapshot_date: '2026-12-08', constituent_symbol: '830001.BJ', constituent_code: '830001', constituent_exchange: 'BJ', constituent_name: '北交甲' },
]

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

it('summarizes the latest constituent snapshot and normalizes ratio weights', () => {
  const summary = summarizeIndexConstituents(rows)

  expect(summary.snapshotDate).toBe('2026-12-08')
  expect(summary.total).toBe(5)
  expect(summary.excludedEarlierSnapshots).toBe(1)
  expect(summary.boards).toEqual([
    { board: '沪市主板', count: 1 },
    { board: '深市主板', count: 1 },
    { board: '科创板', count: 1 },
    { board: '创业板', count: 1 },
    { board: '北交所', count: 1 },
  ])
  expect(summary.disclosedWeights).toBe(3)
  expect(summary.topWeights[0]).toEqual({ symbol: '600001.SH', name: '沪市甲', weight_pct: 20 })
})

it('renders board and weight coverage without inventing missing weights', async () => {
  await act(async () => root.render(<IndexConstituentOverview rows={rows} />))

  expect(host.textContent).toContain('成分结构快照')
  expect(host.textContent).toContain('5 只')
  expect(host.textContent).toContain('科创板')
  expect(host.textContent).toContain('已披露权重前十')
  expect(host.querySelector('[aria-label="指数成分结构快照"]')).not.toBeNull()
  expect(host.querySelector('[aria-label="指数成分板块分布堆叠条"]')).not.toBeNull()

  await act(async () => root.render(<IndexConstituentOverview rows={rows.map(row => ({ ...row, weight: null }))} />))
  expect(host.textContent).toContain('当前来源只披露成分名单')
  expect(host.textContent).not.toContain('已披露权重前十')
})
