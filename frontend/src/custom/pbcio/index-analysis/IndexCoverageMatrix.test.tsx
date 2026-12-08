// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { IndexCoverage, ResearchSource } from '@/lib/pbcioTypes'
import { IndexCoverageMatrix } from './IndexCoverageMatrix'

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

const coverage: IndexCoverage = {
  available: true,
  as_of: '2026-12-08',
  cells: [{
    market: 'US', category: '宽基', total_count: 9, available_count: 9, missing_count: 0,
    coverage_pct: 100, latest_date: '2026-12-08', valuation_available_count: 1,
    valuation_missing_count: 8, valuation_coverage_pct: 11.1, valuation_latest_date: '2026-09-01',
    valuation_sources: [{ name: 'shiller', display_name: 'Shiller', enabled: true, markets: ['US'], categories: ['宽基'] }],
  }],
  totals: {
    total_count: 9, available_count: 9, missing_count: 0, coverage_pct: 100,
    valuation_available_count: 1, valuation_missing_count: 8, valuation_coverage_pct: 11.1,
  },
  generation: 72,
}

const sources: ResearchSource[] = [{
  name: 'yahoo', display_name: 'Yahoo', datasets: ['daily'], config_fields: [], config: {},
  enabled: true, configured: true,
  health: {
    daily: {
      status: 'failed', error: 'HTTP 404，保留上次有效数据', job_id: 'job-index-404',
      checked_at: '2026-12-08T15:56:38Z',
    },
  },
}]

it('shows source health beside coverage and keeps the failed task reachable', async () => {
  await act(async () => root.render(
    <MemoryRouter>
      <IndexCoverageMatrix coverage={coverage} loading={false} error={undefined}
        sources={sources} market="US" category="宽基" onSelect={vi.fn()} />
    </MemoryRouter>,
  ))

  expect(host.textContent).toContain('指数来源健康')
  expect(host.textContent).toContain('发布新鲜度')
  expect(host.querySelector('[aria-label="美股宽基发布日期新鲜度"]')?.textContent).toBe('最新')
  expect(host.textContent).toContain('需处理')
  expect(host.textContent).toContain('最近同步失败')
  expect(host.textContent).toContain('HTTP 404')
  expect(host.querySelector('a[href="/research/tasks?job=job-index-404"]')).not.toBeNull()
  expect(host.querySelector('a[href*="source=yahoo"]')).not.toBeNull()
})

it('does not turn missing health receipts into a successful sync claim', async () => {
  await act(async () => root.render(
    <MemoryRouter>
      <IndexCoverageMatrix coverage={coverage} loading={false} error={undefined}
        sources={[]} market="US" category="宽基" onSelect={vi.fn()} />
    </MemoryRouter>,
  ))

  expect(host.textContent).toContain('尚无来源健康回执')
  expect(host.textContent).not.toContain('同步正常')
})

it('shows a stale source date without hiding the coverage count', async () => {
  const staleCoverage: IndexCoverage = {
    ...coverage,
    cells: [{ ...coverage.cells[0], latest_date: '2026-11-01' }],
  }
  await act(async () => root.render(
    <MemoryRouter>
      <IndexCoverageMatrix coverage={staleCoverage} loading={false} error={undefined}
        sources={[]} market="US" category="宽基" onSelect={vi.fn()} />
    </MemoryRouter>,
  ))

  expect(host.textContent).toContain('9/9')
  expect(host.textContent).toContain('滞后 37 天')
  expect(host.textContent).toContain('陈旧 1')
})
