// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { toast } from '@/components/Toast'
import { api, ApiError } from './api'

vi.mock('@/components/Toast', () => ({ toast: vi.fn() }))

const CAPABILITY_ERROR = 'capability not available: financial; configure a financial source'
const FINANCIAL_REQUESTS = [
  ['metrics', () => api.financialMetrics('600519.SH'), '/api/financials/metrics'],
  ['income', () => api.financialIncome('600519.SH'), '/api/financials/income'],
  ['balance sheet', () => api.financialBalanceSheet('600519.SH'), '/api/financials/balance-sheet'],
  ['cash flow', () => api.financialCashFlow('600519.SH'), '/api/financials/cash-flow'],
  ['shares', () => api.financialShares('600519.SH'), '/api/financials/shares'],
] as const

function response(status: number, detail: string) {
  return new Response(JSON.stringify({ detail }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

it.each(FINANCIAL_REQUESTS)('suppresses the known %s capability 403 toast without changing the thrown error', async (_name, request, path) => {
  const fetcher = vi.fn().mockResolvedValue(response(403, CAPABILITY_ERROR))
  vi.stubGlobal('fetch', fetcher)

  await expect(request()).rejects.toEqual(new ApiError(CAPABILITY_ERROR, 403))
  expect(fetcher).toHaveBeenCalledWith(expect.stringContaining(path), expect.any(Object))
  expect(toast).not.toHaveBeenCalled()
})

it.each(FINANCIAL_REQUESTS.flatMap(([name, request]) => [
  [name, 404, request],
  [name, 500, request],
] as const))('preserves the global toast for a financial %s HTTP %s', async (_name, status, request) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(status, CAPABILITY_ERROR)))

  await expect(request()).rejects.toEqual(new ApiError(CAPABILITY_ERROR, status))
  expect(toast).toHaveBeenCalledWith(CAPABILITY_ERROR, 'error')
})

it('preserves the global toast for an unknown financial 403 detail', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(403, 'provider rejected the request')))

  await expect(api.financialMetrics('600519.SH')).rejects.toEqual(new ApiError('provider rejected the request', 403))
  expect(toast).toHaveBeenCalledWith('provider rejected the request', 'error')
})

it('preserves the global toast for financial status and sync 403 responses', async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(response(403, CAPABILITY_ERROR))
    .mockResolvedValueOnce(response(403, CAPABILITY_ERROR))
  vi.stubGlobal('fetch', fetcher)

  await expect(api.financialStatus()).rejects.toEqual(new ApiError(CAPABILITY_ERROR, 403))
  await expect(api.financialSync('metrics')).rejects.toEqual(new ApiError(CAPABILITY_ERROR, 403))
  expect(toast).toHaveBeenNthCalledWith(1, CAPABILITY_ERROR, 'error')
  expect(toast).toHaveBeenNthCalledWith(2, CAPABILITY_ERROR, 'error')
})

it('preserves the global toast for a non-financial 403 with the same detail', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(403, CAPABILITY_ERROR)))

  await expect(api.capabilities()).rejects.toEqual(new ApiError(CAPABILITY_ERROR, 403))
  expect(toast).toHaveBeenCalledWith(CAPABILITY_ERROR, 'error')
})

it('keeps authentication failures silent as before', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(401, CAPABILITY_ERROR)))

  await expect(api.financialMetrics('600519.SH')).rejects.toEqual(new ApiError(CAPABILITY_ERROR, 401))
  expect(toast).not.toHaveBeenCalled()
})

it('keeps offline failures silent as before', async () => {
  const offline = new TypeError('Failed to fetch')
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(offline))

  await expect(api.financialMetrics('600519.SH')).rejects.toBe(offline)
  expect(toast).not.toHaveBeenCalled()
})

it('keeps timeout feedback as before', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('fetch', vi.fn((_url: string, init?: RequestInit) => new Promise((_resolve, reject) => {
    init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
  })))

  const request = api.financialMetrics('600519.SH')
  const rejection = expect(request).rejects.toEqual(new ApiError('请求超时（30s）· /api/financials/metrics', 0))
  await vi.advanceTimersByTimeAsync(30_000)

  await rejection
  expect(toast).toHaveBeenCalledWith('请求超时（30s）· /api/financials/metrics', 'error')
})
