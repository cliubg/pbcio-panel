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
    combinations: { CN: { available: true, percentile: 74.5 }, US: { available: true, percentile: 9.6 } },
    sentiment: { CN: { available: true, score: 44.8, label: '中性' }, US: { available: true, score: 44.8, label: '中性' } },
  },
  {
    symbol: 'SPX.US', name: '标普500', market: 'US',
    combinations: { CN: { available: true, percentile: 94.1 }, US: { available: true, percentile: 8.8 } },
    sentiment: { CN: { available: true, score: 36.5, label: '恐惧' }, US: { available: true, score: 36.5, label: '恐惧' } },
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
