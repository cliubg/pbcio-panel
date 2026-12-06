import type { NavLayout, NavPage } from './navLayout'

export const PBCIO_GROUPS = [
  { id: 'group:pbcio-assets', label: '资产研究', pages: ['/research/stocks', '/research/bonds', '/research/fx', '/research/commodities', '/research/funds'] },
  { id: 'group:pbcio-strategies', label: '策略研究', pages: ['/research/strategies', '/factors', '/backtest', '/research/tracking'] },
  { id: 'group:pbcio-data', label: '数据管理', pages: ['/research/sources', '/research/coverage', '/research/tasks'] },
] as const

const STOCK_PATHS = new Set(['/stock-analysis', '/financials', '/indices', '/concept-analysis', '/industry-analysis', '/limit-ladder', '/regime'])
const TRACKING_PATHS = new Set(['/monitor', '/abnormal', '/lots', '/paper', '/signals'])
const LEGACY_PATHS = new Set([
  '/', '/watchlist', '/settings', ...STOCK_PATHS, ...TRACKING_PATHS,
  '/screener', '/data', '/review', '/research/engines',
])

export function pbcioAvailable(entries: readonly { id: string }[]): boolean {
  return entries.some(item => item.id === '/research/stocks')
}

export function pbcioNavigationEntries<T extends { id: string }>(entries: readonly T[]): T[] {
  if (!pbcioAvailable(entries)) return [...entries]
  return entries.filter(item => !LEGACY_PATHS.has(item.id) || item.id === '/')
}

export function pbcioNavPath(pathname: string, search = ''): string {
  if (STOCK_PATHS.has(pathname)) return '/research/stocks'
  if (TRACKING_PATHS.has(pathname)) return '/research/tracking'
  if (pathname === '/screener') return '/research/strategies'
  if (pathname === '/data') return '/research/coverage'
  if (pathname === '/review' || pathname === '/research/engines') return '/backtest'
  if (pathname === '/settings' && new URLSearchParams(search).get('tab') === 'data-sources') return '/research/sources'
  if (pathname === '/watchlist') return '/'
  return pathname
}

export function pbcioNavLayout(previous: NavLayout, availableIds: readonly string[]): NavLayout {
  const available = new Set(availableIds)
  const assigned = new Set<string>(LEGACY_PATHS)
  const groups = PBCIO_GROUPS.map(group => {
    const children: NavPage[] = group.pages.filter(path => available.has(path)).map(id => ({ type: 'page' as const, id }))
    for (const item of children) assigned.add(item.id)
    return { type: 'group' as const, id: group.id, label: group.label, children }
  })
  // Keep installed user research pages reachable, including offline registrations.
  const userPages: NavPage[] = previous.items.flatMap(node => node.type === 'group' ? node.children : [node])
    .filter(node => available.has(node.id) && !assigned.has(node.id))
    .map(node => {
      assigned.add(node.id)
      return { type: 'page', id: node.id }
    })
  groups[0].children.push(...userPages)
  return { v: 1, items: [{ type: 'page', id: '/' }, ...groups] }
}
