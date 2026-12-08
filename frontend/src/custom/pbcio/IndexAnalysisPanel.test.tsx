// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { IndexAnalysisPanel } from './IndexAnalysisPanel'
import { HoldingPeriodDistribution } from './index-analysis/HoldingPeriodDistribution'

vi.mock('@/components/charts/FinancialPlot', () => ({ FinancialPlot: () => <div>真实图表组件占位</div> }))

let root: Root
let host: HTMLDivElement
let client: QueryClient

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div'); document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  vi.spyOn(api, 'pbcioIndexAnalysis').mockResolvedValue({
    symbol: '000300.SH', bond_market: 'CN',
    fear_greed: {
      available: true, score: 62.5, label: '贪婪', as_of: '2026-12-08', observations: 300,
      components: [
        { key: 'momentum', label: '价格动量', available: true, value: 1.2, unit: '%', score: 70, note: '125 日均线偏离' },
        { key: 'volatility', label: '波动率', available: true, value: 18, unit: '%', score: 55, note: '20 日年化波动率' },
        { key: 'safe_haven', label: '避险需求', available: false, note: '需要 10 年期国债收益率' },
      ],
      note: '简化版恐贪指数',
    },
    erp: {
      available: true, latest: 2.4, latest_date: '2026-12-01', latest_pe: 13.1, latest_bond_yield: 1.8,
      samples: 60, bond_source: '国债曲线', mean: 2.1, std: 0.6, percentile: 80, band_low: 1.5, band_high: 2.7,
      series: [{ date: '2026-11-01', erp: 2.2, pe: 13.2, bond_yield: 1.8 }, { date: '2026-12-01', erp: 2.4, pe: 13.1, bond_yield: 1.8 }],
    },
    valuation_history: {
      available: true,
      latest_date: '2026-12-08',
      latest_pe: 13.11,
      samples: 1438,
      start_date: '2021-01-01',
      mean: 14.2,
      median: 13.8,
      std: 1.6,
      zscore: -0.68,
      percentile: 25,
      band_low: 12.6,
      band_high: 15.8,
      minimum: 9.5,
      maximum: 18.9,
      source: 'csi',
      valuation_field: 'csindex.index-perf.peg',
      series: [
        { date: '2021-01-01', pe: 16.2 },
        { date: '2024-09-13', pe: 10.4 },
        { date: '2026-12-08', pe: 13.11 },
      ],
      note: '市盈率口径以来源披露为准。',
    },
    metrics: {
      available: true, as_of: '2026-12-08', observations: 300, close: 4013.84,
      momentum_20d: 1.5, momentum_60d: -2.1, volatility_20d: 18.9, rsi_14: 47.7,
      drawdown_52w: -8.2, ma20_deviation: 0.3, ma60_deviation: -4.1,
      history: [
        { date: '2026-11-03', momentum_20d: 2.4, volatility_20d: 16.2, drawdown_52w: -3.1, rsi_14: 55, ma20_deviation: 0.8 },
        { date: '2026-11-20', momentum_20d: -0.8, volatility_20d: 19.4, drawdown_52w: -6.5, rsi_14: 46, ma20_deviation: -0.2 },
        { date: '2026-12-08', momentum_20d: 1.5, volatility_20d: 18.9, drawdown_52w: -8.2, rsi_14: 47.7, ma20_deviation: 0.3 },
      ],
    },
    drawdown: {
      available: true,
      as_of: '2026-12-08',
      observations: 1924,
      current_drawdown_pct: -18.4,
      current_peak_date: '2024-10-08',
      current_underwater_days: 791,
      max_drawdown_pct: -45.6,
      max_drawdown_peak_date: '2021-02-10',
      max_drawdown_trough_date: '2024-09-13',
      max_drawdown_recovery_date: null,
      max_drawdown_recovery_observations: null,
      max_drawdown_recovery_calendar_days: null,
      longest_underwater: {
        start_date: '2021-02-10', end_date: '2026-12-08', observations: 1409,
        calendar_days: 2127, ongoing: true,
      },
      series: [
        { date: '2023-10-27', drawdown_pct: -38.66 },
        { date: '2025-04-07', drawdown_pct: -24.1 },
        { date: '2026-12-08', drawdown_pct: -18.4 },
      ],
      note: '回撤按全历史已发布收盘相对此前峰值的跌幅计算。',
    },
    holding_periods: {
      available: true,
      as_of: '2026-12-08',
      observations: 1924,
      min_samples: 20,
      horizons: [
        {
          horizon_days: 20, horizon_label: '20 个交易日', available: true, samples: 1904,
          positive_pct: 55.2, median_return_pct: 0.8, mean_return_pct: 0.9,
          p10_return_pct: -6.2, p90_return_pct: 7.8, worst_return_pct: -18.4, best_return_pct: 22.1,
          first_window_start: '2016-01-04', first_window_end: '2016-02-01', last_window_end: '2026-12-08',
          distribution: [
            { label: '≤ -20%', tone: 'negative', count: 0, pct: 0 },
            { label: '-20% ~ -10%', tone: 'negative', count: 31, pct: 1.6 },
            { label: '-10% ~ -5%', tone: 'negative', count: 168, pct: 8.8 },
            { label: '-5% ~ 0%', tone: 'negative', count: 654, pct: 34.3 },
            { label: '0% ~ 5%', tone: 'positive', count: 760, pct: 39.9 },
            { label: '5% ~ 10%', tone: 'positive', count: 236, pct: 12.4 },
            { label: '10% ~ 20%', tone: 'positive', count: 53, pct: 2.8 },
            { label: '20% ~ 30%', tone: 'positive', count: 2, pct: 0.1 },
            { label: '> 30%', tone: 'positive', count: 0, pct: 0 },
          ],
        },
        {
          horizon_days: 60, horizon_label: '60 个交易日', available: true, samples: 1864,
          positive_pct: 61.4, median_return_pct: 2.4, mean_return_pct: 2.8,
          p10_return_pct: -10.1, p90_return_pct: 14.6, worst_return_pct: -24.5, best_return_pct: 35.2,
          first_window_start: '2016-01-04', first_window_end: '2016-04-01', last_window_end: '2026-12-08',
          distribution: [
            { label: '≤ -20%', tone: 'negative', count: 12, pct: 0.6 },
            { label: '-20% ~ -10%', tone: 'negative', count: 176, pct: 9.4 },
            { label: '-10% ~ -5%', tone: 'negative', count: 268, pct: 14.4 },
            { label: '-5% ~ 0%', tone: 'negative', count: 264, pct: 14.2 },
            { label: '0% ~ 5%', tone: 'positive', count: 403, pct: 21.6 },
            { label: '5% ~ 10%', tone: 'positive', count: 311, pct: 16.7 },
            { label: '10% ~ 20%', tone: 'positive', count: 312, pct: 16.7 },
            { label: '20% ~ 30%', tone: 'positive', count: 98, pct: 5.3 },
            { label: '> 30%', tone: 'positive', count: 20, pct: 1.1 },
          ],
        },
        {
          horizon_days: 240, horizon_label: '240 个交易日', available: false, samples: 9,
          reason: '当前仅 9 个滚动窗口，少于 20 个',
          first_window_start: '2025-12-09', first_window_end: '2026-12-08', last_window_end: '2026-12-08',
        },
      ],
      note: '滚动窗口相互重叠，分布描述历史体验，不代表未来收益概率。',
    },
    monthly_returns: {
      available: true,
      as_of: '2026-12-08',
      latest_month: '2026-12',
      samples: 13,
      total_return_pct: 12.4,
      positive_month_pct: 61.5,
      best_month: { year: 2026, month: 7, return_pct: 8.6 },
      worst_month: { year: 2025, month: 2, return_pct: -6.4 },
      years: [
        {
          year: 2026,
          months: [1.2, -2.1, 0.8, 3.4, 1.1, 2.5, 8.6, -1.3, 2.0, null, null, 1.6],
          annual_return_pct: 9.4, positive_months: 8, negative_months: 2, flat_months: 0, observed_months: 10, through_date: '2026-12-08',
        },
        {
          year: 2025,
          months: [-1.1, -6.4, 2.2, 1.7, 0.4, 2.8, -3.2, 1.1, 4.2, -0.5, 2.6, 1.9],
          annual_return_pct: 5.8, positive_months: 8, negative_months: 4, flat_months: 0, observed_months: 12, through_date: '2025-12-31',
        },
      ],
      seasonality: {
        available: true,
        history_start: '2023-02',
        history_end: '2025-12',
        years: 3,
        samples: 34,
        excluded_current_month: '2026-12',
        months: Array.from({ length: 12 }, (_, index) => ({
          month: index + 1,
          samples: index === 0 ? 2 : 3,
          median_return_pct: index % 3 === 0 ? 1.8 : index % 3 === 1 ? -0.9 : 0.4,
          mean_return_pct: index % 3 === 0 ? 1.6 : index % 3 === 1 ? -0.7 : 0.5,
          positive_pct: index % 3 === 0 ? 66.7 : index % 3 === 1 ? 33.3 : 100,
          best_month: { year: 2025, month: index + 1, return_pct: 4.2 },
          worst_month: { year: 2024, month: index + 1, return_pct: -2.1 },
        })),
        note: '季节性统计使用全部可用完整月份。',
      },
      note: '按每个自然月最后一个已发布收盘计算。',
    },
    sources: { daily: ['tsp'], valuation: ['csi'], bond: ['chinabond'] },
    inputs: {
      daily: {
        dataset: 'daily', available: true, source: 'tsp', source_registered: true,
        row_count: 1924, first_date: '2019-01-02', latest_date: '2026-12-08',
      },
      valuation: {
        dataset: 'index_valuation', available: true, source: 'csi', source_registered: true,
        row_count: 1438, first_date: '2021-01-01', latest_date: '2026-12-08',
      },
      bond: {
        dataset: 'yield_curve', available: true, source: 'chinabond', source_registered: true,
        row_count: 2240, first_date: '2019-01-02', latest_date: '2026-12-08',
      },
    },
  })
  vi.spyOn(api, 'pbcioSources').mockResolvedValue({ sources: [], routes: {}, schedules: [], generation: 1 })
  vi.spyOn(api, 'pbcioIndexRelative').mockResolvedValue({
    available: true,
    symbol: '000300.SH', benchmark: '000905.SH',
    range: { start: '2025-12-09', end: '2026-12-08' },
    common_start: '2025-12-09', common_end: '2026-12-08', observations: 240,
    asset_return_pct: 8.2, benchmark_return_pct: 5.1, excess_return_pct: 3.1,
    beta: 0.92, correlation: 0.81, tracking_error_pct: 6.4,
    asset_volatility_20d: 18.9, benchmark_volatility_20d: 20.1, relative_volatility: 0.94,
    asset_drawdown_52w: -8.2, benchmark_drawdown_52w: -10.1,
    series: [
      { symbol: '000300.SH', points: [{ date: '2025-12-09', value: 100 }, { date: '2026-12-08', value: 108.2 }] },
      { symbol: '000905.SH', points: [{ date: '2025-12-09', value: 100 }, { date: '2026-12-08', value: 105.1 }] },
    ],
    monthly_relative: {
      available: true,
      samples: 11,
      positive_month_pct: 63.6,
      mean_excess_pct: 0.42,
      best_month: {
        year: 2026, month: 4, asset_return_pct: 5.8, benchmark_return_pct: 2.1, excess_return_pct: 3.7,
      },
      worst_month: {
        year: 2025, month: 9, asset_return_pct: -3.2, benchmark_return_pct: -0.8, excess_return_pct: -2.4,
      },
      rows: Array.from({ length: 11 }, (_, index) => ({
        year: index < 1 ? 2025 : 2026,
        month: index < 1 ? 12 : index,
        asset_return_pct: index % 3 === 0 ? 2.8 : index % 3 === 1 ? -1.2 : 0.8,
        benchmark_return_pct: index % 3 === 0 ? 1.1 : index % 3 === 1 ? -0.7 : 0.2,
        excess_return_pct: index % 3 === 0 ? 1.7 : index % 3 === 1 ? -0.5 : 0.6,
      })),
      note: '按月末共同已发布日期计算。',
    },
    rolling_linkage: {
      available: true,
      window_days: 60,
      rolling_windows: 181,
      latest_date: '2026-12-08',
      latest_correlation: 0.76,
      latest_beta: 0.88,
      correlation_min: 0.51,
      correlation_max: 0.91,
      beta_min: 0.62,
      beta_max: 1.12,
      points: [
        { date: '2026-06-10', correlation: 0.61, beta: 0.72 },
        { date: '2026-09-10', correlation: 0.84, beta: 1.02 },
        { date: '2026-12-08', correlation: 0.76, beta: 0.88 },
      ],
      note: '滚动窗口使用共同已发布交易日的日收益。',
    },
    note: '共同日期比较。',
    generation: 73,
  })
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear(); host.remove(); vi.restoreAllMocks()
})

it('renders the fear and greed gauge, ERP card and trend metrics', async () => {
  await act(async () => root.render(
    <MemoryRouter><QueryClientProvider client={client}>
      <IndexAnalysisPanel symbol="000300.SH" name="沪深300" />
    </QueryClientProvider></MemoryRouter>,
  ))
  await act(async () => new Promise(resolve => setTimeout(resolve, 20)))
  expect(host.textContent).toContain('指数分析')
  expect(host.textContent).toContain('恐贪指数')
  expect(host.textContent).toContain('贪婪')
  expect(host.textContent).toContain('股债收益差')
  expect(host.textContent).toContain('2.40')
  expect(host.textContent).toContain('指数估值分位')
  expect(host.textContent).toContain('最新 PE')
  expect(host.textContent).toContain('历史分位')
  expect(host.querySelector('[aria-label="指数估值分位"]')).not.toBeNull()
  expect(host.querySelector('[aria-label*="指数估值历史曲线"]')).not.toBeNull()
  expect(host.textContent).toContain('沪深300')
  expect(host.textContent).toContain('20 日动量')
  expect(host.textContent).toContain('回撤与修复')
  expect(host.textContent).toContain('最大回撤')
  expect(host.textContent).toContain('最长水下期')
  expect(host.querySelector('[aria-label="指数回撤分析"]')).not.toBeNull()
  expect(host.querySelector('[aria-label*="指数水下回撤曲线"]')).not.toBeNull()
  expect(host.textContent).toContain('持有期收益分布')
  expect(host.textContent).toContain('正收益占比')
  expect(host.textContent).toContain('第10百分位')
  expect(host.querySelector('[aria-label="指数持有期收益分布"]')).not.toBeNull()
  expect(host.querySelector('[aria-label="20 个交易日历史持有期收益分布"]')).not.toBeNull()
  expect(host.textContent).toContain('月度收益热力图')
  expect(host.textContent).toContain('近三年累计')
  expect(host.textContent).toContain('2026年7月 · +8.60%')
  expect(host.querySelector('[aria-label="指数月度收益热力图"]')).not.toBeNull()
  expect(host.textContent).toContain('月度季节性')
  expect(host.textContent).toContain('完整月份')
  expect(host.textContent).toContain('最强月中位')
  expect(host.textContent).toContain('月份明细与样本数')
  expect(host.querySelector('[aria-label="指数月度季节性剖面"]')).not.toBeNull()
  expect(host.querySelector('[aria-label="恐贪指数 62.5"]')).not.toBeNull()
  expect(host.querySelector('[aria-label*="股债收益差历史曲线"]')).not.toBeNull()
  expect(host.querySelector('[aria-label*="20日动量历史轨迹"]')).not.toBeNull()
  expect(host.textContent).toContain('相对强弱')
  expect(host.textContent).toContain('超额收益')
  expect(host.textContent).toContain('+3.10%')
  expect(host.querySelector('[aria-label="相对强弱基准"]')).not.toBeNull()
  expect(host.textContent).toContain('月度超额分解')
  expect(host.textContent).toContain('月度胜率')
  expect(host.textContent).toContain('2026年4月 · +3.70%')
  expect(host.querySelector('[aria-label="指数相对基准月度超额分解"]')).not.toBeNull()
  expect(host.textContent).toContain('60 日滚动相关与 Beta')
  expect(host.textContent).toContain('最新滚动相关')
  expect(host.querySelector('[aria-label="指数滚动联动"]')).not.toBeNull()
  expect(host.querySelector('[aria-label="滚动相关系数历史轨迹"]')).not.toBeNull()
  expect(host.querySelector('[aria-label="滚动 Beta历史轨迹"]')).not.toBeNull()
  const volatilityTab = [...host.querySelectorAll('button')].find(button => button.textContent === '20日波动')!
  await act(async () => volatilityTab.click())
  expect(host.querySelector('[aria-label*="20日年化波动历史轨迹"]')).not.toBeNull()
  const drawdownTab = [...host.querySelectorAll('button')].find(button => button.textContent === '52周回撤')!
  await act(async () => drawdownTab.click())
  expect(host.querySelector('[aria-label*="52周回撤历史轨迹"]')).not.toBeNull()
  const holdingTab = [...host.querySelectorAll('button')].find(button => button.textContent === '60 个交易日')!
  await act(async () => holdingTab.click())
  expect(host.querySelector('[aria-label="60 个交易日历史持有期收益分布"]')).not.toBeNull()
})

it('updates cleanly when holding-period data arrives after loading', async () => {
  const result = {
    available: true,
    as_of: '2026-12-08',
    observations: 300,
    min_samples: 20,
    horizons: [{
      horizon_days: 20,
      horizon_label: '20 个交易日',
      available: true,
      samples: 280,
      positive_pct: 55,
      median_return_pct: 0.8,
      mean_return_pct: 1.1,
      p10_return_pct: -5,
      p90_return_pct: 7,
      worst_return_pct: -10,
      best_return_pct: 12,
      first_window_start: '2025-01-01',
      last_window_end: '2026-12-08',
      distribution: [{ label: '0% ~ 5%', tone: 'positive' as const, count: 154, pct: 55 }],
    }],
  }

  await act(async () => root.render(<HoldingPeriodDistribution />))
  expect(host.textContent).toBe('')
  await act(async () => root.render(<HoldingPeriodDistribution result={result} />))

  expect(host.textContent).toContain('持有期收益分布')
  expect(host.querySelector('[aria-label="20 个交易日历史持有期收益分布"]')).not.toBeNull()
})
