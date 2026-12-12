import { navPageIds, type NavLayout, type NavNode } from './navLayout'

export const PBCIO_NAV_VERSION = '2'
const STOCK_PAGES = ['/market-dashboard', '/regime', '/research/indices', '/industry-analysis', '/concept-analysis', '/limit-ladder', '/research/stocks', '/stock-analysis', '/financials', '/watchlist', '/review']
const TRACKING_PAGES = ['/research/tracking', '/monitor', '/abnormal', '/signals', '/paper', '/lots']

export const PBCIO_GROUPS = [
  { id: 'group:pbcio-assets', label: '资产研究', pages: [...STOCK_PAGES, '/research/bonds', '/research/fx', '/research/commodities', '/research/funds'] },
  { id: 'group:pbcio-strategies', label: '策略研究', pages: ['/research/strategies', '/screener', '/factors', '/backtest', '/research/engines', ...TRACKING_PAGES] },
  { id: 'group:pbcio-data', label: '数据管理', pages: ['/research/sources', '/research/coverage', '/research/tasks', '/research/samples', '/data'] },
] as const

const LABELS: Record<string, string> = { '/': '总览', '/market-dashboard': '市场看板', '/research/stocks': '跨市场股票研究', '/research/indices': '指数研究', '/research/strategies': '本机策略库', '/screener': '选股策略', '/factors': '因子研究', '/backtest': '回测验证', '/research/tracking': '本机策略跟踪', '/data': '行情数据同步' }
export const pbcioNavLabel = (id: string, original: string) => LABELS[id] || original
export const pbcioNavTarget = (id: string, original: string) => id === '/research/stocks' ? '/research/stocks?tab=stock' : original

export function pbcioAvailable(entries: readonly { id: string }[]): boolean {
  return entries.some(item => item.id === '/research/stocks')
}

export function pbcioNavigationEntries<T extends { id: string }>(entries: readonly T[]): T[] {
  return [...entries]
}

export function pbcioNavPath(pathname: string, search = ''): string {
  if (pathname === '/indices') return '/research/indices'
  if (pathname === '/research/stocks' && ['index', 'sector', 'basis'].includes(new URLSearchParams(search).get('tab') || '')) return '/research/indices'
  if (pathname === '/settings' && new URLSearchParams(search).get('tab') === 'data-sources') return '/research/sources'
  return pathname
}

export function pbcioNavLayout(previous: NavLayout, availableIds: readonly string[]): NavLayout {
  const available = new Set(availableIds)
  const assigned = new Set<string>(['/', '/settings'])
  const pages = (ids: readonly string[]): NavNode[] => ids.filter(id => available.has(id)).map(id => {
    assigned.add(id)
    return { type: 'page', id }
  })
  const groups = PBCIO_GROUPS.map(group => {
    let children: NavNode[]
    if (group.id === 'group:pbcio-assets') {
      children = [{ type: 'group', id: 'group:pbcio-stocks', label: '股票', children: pages(STOCK_PAGES) },
        ...pages(group.pages.filter(id => !STOCK_PAGES.includes(id)))]
    } else if (group.id === 'group:pbcio-strategies') {
      children = [...pages(group.pages.filter(id => !TRACKING_PAGES.includes(id))),
        { type: 'group', id: 'group:pbcio-tracking', label: '跟踪监控', children: pages(TRACKING_PAGES) }]
    } else children = pages(group.pages)
    return { type: 'group' as const, id: group.id, label: group.label, children }
  })
  // Keep installed user research pages reachable, including offline registrations.
  const userIds = [...previous.items.flatMap(navPageIds), ...availableIds].filter(id => !assigned.has(id))
  const userPages = [...new Set(userIds)].map(id => { assigned.add(id); return { type: 'page' as const, id } })
  if (userPages.length) groups[0].children.push({ type: 'group', id: 'group:pbcio-custom-research', label: '自定义研究', children: userPages })
  return { v: 1, items: [{ type: 'page', id: '/' }, ...groups] }
}
