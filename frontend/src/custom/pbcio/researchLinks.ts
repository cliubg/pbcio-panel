import type { ResearchRow } from '@/lib/pbcioTypes'

export function researchLink(entity: ResearchRow): string {
  const symbol = String(entity.symbol || '')
  if (!symbol) return '/research/sources'
  const query = new URLSearchParams({ symbol })
  if (entity.asset_type === 'fund') return '/research/funds?' + query
  if (entity.asset_type === 'index' || entity.asset_type === 'stock') {
    query.set('tab', entity.asset_type === 'index' ? 'index' : 'stock')
    query.set('market', String(entity.market || 'CN'))
    return '/research/stocks?' + query
  }
  if (entity.type === 'yield' && ['chinabond', 'chinamoney', 'treasury'].includes(String(entity.source))) return '/research/bonds?' + query
  if (entity.type === 'fx' || ['DEXCHUS', 'CFETS_USDCNY.CN', 'CFETS_RMB.CN', 'DXY'].includes(symbol)) return '/research/fx?' + query
  if (entity.type === 'commodity' || ['DCOILWTICO', 'DCOILBRENTEU', 'XAUUSD.FXCM', 'XAGUSD.FXCM'].includes(symbol)) return '/research/commodities?' + query
  return '/research/sources?' + new URLSearchParams({ source_view: 'config', symbol })
}
