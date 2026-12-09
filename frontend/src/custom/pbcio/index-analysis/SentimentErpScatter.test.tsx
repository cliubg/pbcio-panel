// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it } from 'vitest'
import type { IndexRiskMatrix } from '@/lib/pbcioTypes'
import { SentimentErpScatter } from './SentimentErpScatter'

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

const benchmarks: IndexRiskMatrix['benchmarks'] = [
  {
    symbol: '000300.SH', name: '沪深300', market: 'CN',
    combinations: { CN: { available: true, percentile: 74.5, latest_date: '2026-12-08' }, US: { available: true, percentile: 9.6, latest_date: '2026-12-08' } },
    sentiment: { CN: { available: true, score: 44.8, label: '中性', as_of: '2026-12-08' }, US: { available: true, score: 44.8, label: '中性', as_of: '2026-12-08' } },
  },
  {
    symbol: 'SPX.US', name: '标普500', market: 'US',
    combinations: { CN: { available: true, percentile: 94.1, latest_date: '2026-09-01' }, US: { available: true, percentile: 8.8, latest_date: '2026-09-01' } },
    sentiment: { CN: { available: true, score: 36.5, label: '恐惧', as_of: '2026-12-07' }, US: { available: true, score: 36.5, label: '恐惧', as_of: '2026-12-07' } },
  },
]

it('plots fear greed against ERP percentile for the selected bond leg', async () => {
  await act(async () => root.render(<MemoryRouter><SentimentErpScatter benchmarks={benchmarks} bondMarket="CN" /></MemoryRouter>))

  expect(host.textContent).toContain('可比较宽基')
  expect(host.textContent).toContain('2/2')
  expect(host.textContent).toContain('平均恐贪')
  expect(host.querySelector('[aria-label="恐贪与股债收益差对比散点，中债 10Y"]')).not.toBeNull()
  expect(host.textContent).toContain('沪深300')
  expect(host.textContent).toContain('标普500')
  expect(host.textContent).toContain('恐贪截止 2026-12-07')
  expect(host.textContent).toContain('ERP 截止 2026-09-01')
  expect(host.textContent).toContain('日期不一致，未合并或外推')
  expect(host.querySelector('[aria-label="散点数据点与截止日期"]')).not.toBeNull()
})

it('keeps missing combinations out of the comparison', async () => {
  const missing: IndexRiskMatrix['benchmarks'] = [
    ...benchmarks,
    {
      symbol: '000905.SH', name: '中证500', market: 'CN',
      combinations: { CN: { available: true, percentile: 67.2 }, US: { available: true, percentile: 14.5 } },
      sentiment: { CN: { available: false, reason: '至少需要 130 个交易日' }, US: { available: true, score: 30, label: '恐惧' } },
    },
  ]
  await act(async () => root.render(<MemoryRouter><SentimentErpScatter benchmarks={missing} bondMarket="CN" /></MemoryRouter>))

  expect(host.textContent).toContain('可比较宽基')
  expect(host.textContent).toContain('2/3')
  expect(host.textContent).toContain('中债 10Y')
})
