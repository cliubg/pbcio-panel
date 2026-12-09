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

const denseBenchmarks: IndexRiskMatrix['benchmarks'] = [
  benchmarks[0],
  {
    symbol: '000905.SH', name: '中证500', market: 'CN',
    combinations: { CN: { available: true, percentile: 55, latest_date: '2026-12-05' }, US: { available: true, percentile: 21, latest_date: '2026-12-05' } },
    sentiment: { CN: { available: true, score: 45.4, label: '中性', as_of: '2026-12-08' }, US: { available: true, score: 45.4, label: '中性', as_of: '2026-12-08' } },
  },
  {
    symbol: 'SPX.US', name: '标普500', market: 'US',
    combinations: { CN: { available: true, percentile: 94.1, latest_date: '2026-09-01' }, US: { available: true, percentile: 18, latest_date: '2026-09-01' } },
    sentiment: { CN: { available: true, score: 36.5, label: '恐惧', as_of: '2026-12-07' }, US: { available: true, score: 36.5, label: '恐惧', as_of: '2026-12-07' } },
  },
  {
    symbol: 'NDX.US', name: '纳斯达克100', market: 'US',
    combinations: { CN: { available: true, percentile: 91, latest_date: '2026-09-01' }, US: { available: true, percentile: 22, latest_date: '2026-09-01' } },
    sentiment: { CN: { available: true, score: 37, label: '恐惧', as_of: '2026-12-07' }, US: { available: true, score: 37, label: '恐惧', as_of: '2026-12-07' } },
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

it('uses an explicit translucent fill for the lower-right quadrant', async () => {
  await act(async () => root.render(<MemoryRouter><SentimentErpScatter benchmarks={benchmarks} bondMarket="CN" /></MemoryRouter>))

  const quadrant = host.querySelector<SVGRectElement>('[aria-label="高恐贪、低 ERP 象限"]')
  expect(quadrant).not.toBeNull()
  expect(quadrant?.getAttribute('fill')).toBe('#12B76A')
  expect(quadrant?.getAttribute('fill-opacity')).toBe('0.08')
  expect(quadrant?.getAttribute('class') || '').not.toContain('fill-success')
})

it('identifies every dense point through a non-overlapping numbered legend', async () => {
  await act(async () => root.render(<MemoryRouter><SentimentErpScatter benchmarks={denseBenchmarks} bondMarket="CN" /></MemoryRouter>))

  const legend = host.querySelector('[aria-label="散点图例"]')
  expect(legend).not.toBeNull()
  for (const name of ['沪深300', '中证500', '标普500', '纳斯达克100']) {
    expect(legend?.textContent).toContain(name)
  }
  const svg = host.querySelector('svg[role="img"]')!
  const diagramText = [...svg.querySelectorAll('text')].map(node => node.textContent)
  expect(diagramText).not.toContain('标普500')
  expect(diagramText).not.toContain('纳斯达克100')
  expect([...svg.querySelectorAll('[data-point-marker]')].map(node => node.textContent)).toEqual(['1', '2', '3', '4'])
})

it('keeps the chart at a readable minimum width inside a local horizontal scroller', async () => {
  await act(async () => root.render(<MemoryRouter><SentimentErpScatter benchmarks={benchmarks} bondMarket="CN" /></MemoryRouter>))

  const scroller = host.querySelector<HTMLElement>('[role="region"][aria-label="散点图横向滚动区域"]')
  expect(scroller).not.toBeNull()
  expect(scroller?.className).toContain('overflow-x-auto')
  expect(scroller?.getAttribute('tabindex')).toBe('0')
  expect(scroller?.firstElementChild?.className).toContain('min-w-[640px]')
  expect(host.textContent).toContain('可横向滚动查看完整坐标')
})
