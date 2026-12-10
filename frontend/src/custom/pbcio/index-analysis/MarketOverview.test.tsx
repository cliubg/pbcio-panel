// @vitest-environment jsdom
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { IndexMarketOverview } from './MarketOverview'
import { api } from '@/lib/api'
import type { IndexCrossSection, IndexMarketOverview as IndexMarketOverviewData } from '@/lib/pbcioTypes'

vi.mock('../ui', async importOriginal => ({
  ...(await importOriginal<typeof import('../ui')>()),
  ComparisonChart: () => <div data-testid="comparison-chart-stub" />,
}))
vi.mock('@/components/charts/FinancialPlot', () => ({
  FinancialPlot: () => <div data-testid="financial-plot-stub" />,
}))

const overview: IndexMarketOverviewData = {
  available: true,
  common_start: '2025-12-09',
  common_end: '2026-12-08',
  common_observations: 240,
  generation: 67,
  note: '各市场交易日历不同，曲线只在各市场均有已发布收盘的日期上归一为 100；未用前值补齐休市日。',
  markets: [
    { symbol: '000300.SH', name: '沪深300', market: 'CN', available: true, latest_date: '2026-12-08', source: 'csi', period_return_pct: -13.15, volatility_20d: 18.31, drawdown_52w: -20.67, quality: { first_date: '2025-12-09', latest_date: '2026-12-08', observations: 242, common_observations: 240, common_coverage_pct: 99.2, latest_lag_days: 0, status: 'aligned' } },
    { symbol: 'HSI.HK', name: '恒生指数', market: 'HK', available: true, latest_date: '2026-12-08', source: 'yahoo', period_return_pct: -12.47, volatility_20d: 16.9, drawdown_52w: -19.36, quality: { first_date: '2025-12-09', latest_date: '2026-12-08', observations: 246, common_observations: 240, common_coverage_pct: 97.6, latest_lag_days: 0, status: 'aligned' } },
    { symbol: 'SPX.US', name: '标普500', market: 'US', available: true, latest_date: '2026-12-08', source: 'shiller', period_return_pct: 5.49, volatility_20d: 27.27, drawdown_52w: -7.63, quality: { first_date: '2025-12-09', latest_date: '2026-12-08', observations: 250, common_observations: 240, common_coverage_pct: 96, latest_lag_days: 0, status: 'aligned' } },
  ],
  series: [
    { symbol: '沪深300', price_basis: 'price_index', currency: 'CNY', points: [{ date: '2025-12-09', value: 100 }, { date: '2026-12-08', value: 86.85 }] },
    { symbol: '恒生指数', price_basis: 'price_index', currency: 'HKD', points: [{ date: '2025-12-09', value: 100 }, { date: '2026-12-08', value: 87.53 }] },
    { symbol: '标普500', price_basis: 'price_index', currency: 'USD', points: [{ date: '2025-12-09', value: 100 }, { date: '2026-12-08', value: 105.49 }] },
  ],
}

let root: Root
let host: HTMLDivElement

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  vi.spyOn(api, 'pbcioIndexMarketOverview').mockResolvedValue(overview)
  vi.spyOn(api, 'pbcioIndexCrossSection').mockResolvedValue({
    available: false, market: 'CN', category: '宽基', available_count: 0, requested_count: 0,
    universe_total: 0, scan_limit: 20, generation: 1, items: [], missing: [], note: '样本不足',
  } satisfies IndexCrossSection)
})

afterEach(async () => {
  await new Promise(resolve => setTimeout(resolve, 0))
  root.unmount()
  host.remove()
  vi.restoreAllMocks()
})

it('uses neutral wording while preserving market switching and common-date evidence', async () => {
  await actRender()
  const section = host.querySelector('[aria-label="宽基总览"]')
  expect(section).not.toBeNull()
  expect(host.textContent).toContain('宽基总览')
  expect(host.textContent).not.toContain('三' + '地')
  expect(host.textContent).toContain('沪深300')
  expect(host.textContent).toContain('恒生指数')
  expect(host.textContent).toContain('标普500')
  expect(host.textContent).toContain('240 个共同日')
  expect(host.textContent).toContain('跨市场数据质量')
  expect(host.textContent).toContain('共同日 240/242 个观察 · 占本市场样本 99.2%')
  expect(host.textContent).toContain('各市场交易日历不同')
  expect(host.querySelector('[aria-label="宽基收益与风险象限图"]')).not.toBeNull()
  expect(host.querySelector('a[href*="market=CN"]')).not.toBeNull()
  expect(host.querySelector('a[href*="market=HK"]')).not.toBeNull()
  expect(host.querySelector('a[href*="market=US"]')).not.toBeNull()
})

async function actRender() {
  const { act } = await import('react')
  await act(async () => root.render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <IndexMarketOverview />
      </QueryClientProvider>
    </MemoryRouter>,
  ))
  await act(async () => new Promise(resolve => setTimeout(resolve, 0)))
}
