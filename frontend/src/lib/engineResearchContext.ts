import type { EngineResearchSelection } from '@/custom/assistant/client'
import type { EngineSnapshotSummary } from './engineJobTypes'
import { usePageContext } from './researchContext'

export function isEngineDigest(value?: string | null): value is string {
  return !!value && /^[0-9a-f]{64}$/.test(value)
}

export function isEngineNode(value?: string | null): value is string {
  return !!value && /^[a-z][a-z0-9_-]{0,39}$/.test(value)
}

export function useEngineResearchContext(
  page: string, selection: EngineResearchSelection, snapshot?: EngineSnapshotSummary, priority = 1,
) {
  const scope = snapshot?.backtest
  usePageContext({
    page,
    domain: '策略研究',
    ...(scope ? {
      market: 'CN', asset_type: 'stock', currency: 'CNY',
      symbol: scope.symbols.length === 1 ? scope.symbols[0] : undefined,
      symbols: scope.symbols.slice(0, 20),
      start_date: scope.start, end_date: scope.end,
    } : {}),
    engine_research: {
      view: selection.view,
      job_id: isEngineDigest(selection.job_id) ? selection.job_id : undefined,
      node_id: isEngineNode(selection.node_id) ? selection.node_id : undefined,
      snapshot_id: isEngineDigest(selection.snapshot_id) ? selection.snapshot_id : undefined,
      schedule_id: isEngineDigest(selection.schedule_id) ? selection.schedule_id : undefined,
      price_basis: selection.price_basis,
    },
  }, true, priority)
}
