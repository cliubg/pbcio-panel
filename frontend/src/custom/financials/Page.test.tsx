// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { Financials } from './Page'

vi.mock('@/lib/useSharedQueries', () => ({
  useCapabilities: () => ({ data: { capabilities: {} } }),
  useCapabilityMatrix: () => ({ data: { capabilities: [{
    id: 'financial', usable: false, current_display: 'TickFlow',
    candidates: [{ name: 'fuyao', display: 'Fuyao', available: true }],
  }] } }),
}))
vi.mock('@/lib/useFinancials', () => ({
  useFinancialStatus: () => ({ data: { available: false, tables: {} }, isLoading: false }),
  useFinancialSync: () => ({ isPending: false, mutate: vi.fn() }),
}))
vi.mock('@/lib/useLastStock', () => ({ useLastStock: () => ({ last: null, remember: vi.fn() }) }))
vi.mock('@/components/financials/StockFinancialSearch', () => ({ StockFinancialSearch: () => <div>个股查询</div> }))
vi.mock('@/components/financials/StockFinancialDetail', () => ({ StockFinancialDetail: () => null }))
vi.mock('@/components/financials/ReportHistoryPanel', () => ({ ReportHistoryPanel: () => null }))

it('explains the selected financial source and offers the existing settings entry when access is unavailable', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const host = document.createElement('div')
  const root = createRoot(host)
  try {
    await act(async () => root.render(<MemoryRouter><Financials /></MemoryRouter>))
    expect(host.textContent).toContain('当前来源为 TickFlow')
    expect(host.textContent).toContain('Fuyao')
    expect(host.querySelector('a')?.getAttribute('href')).toBe('/settings?tab=data-sources')
    expect(host.textContent).not.toContain('个股查询')
    expect(host.querySelector('a[href*="shy3130"]')).toBeNull()
  } finally {
    await act(async () => root.unmount())
  }
})
