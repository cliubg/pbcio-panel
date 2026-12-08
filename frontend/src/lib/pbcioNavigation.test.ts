import { describe, expect, it } from 'vitest'
import { PBCIO_GROUPS, pbcioNavigationEntries, pbcioNavLayout, pbcioNavPath } from './pbcioNavigation'
import { navPageIds } from './navLayout'

describe('PBCIO research navigation', () => {
  it('keeps the original pages independently selected instead of collapsing them into the new workbench', () => {
    expect(pbcioNavPath('/financials')).toBe('/financials')
    expect(pbcioNavPath('/indices')).toBe('/research/indices')
    expect(pbcioNavPath('/settings', '?tab=data-sources')).toBe('/research/sources')
    expect(pbcioNavPath('/paper')).toBe('/paper')
  })

  it('presents four primary domains and retains an installed user page', () => {
    const available = ['/', ...PBCIO_GROUPS.flatMap(group => [...group.pages]), '/analysis/user']
    const result = pbcioNavLayout({ v: 1, items: [{ type: 'page', id: '/analysis/user' }] }, available)
    expect(result.items).toHaveLength(4)
    const assets = result.items[1]
    expect(assets.type).toBe('group')
    if (assets.type === 'group') {
      expect(navPageIds(assets)).toContain('/analysis/user')
    }
  })

  it('retains every original registered page exactly once with visible stock and tracking groups', () => {
    const originals = ['/watchlist', '/screener', '/indices', '/data', '/stock-analysis', '/limit-ladder', '/concept-analysis', '/industry-analysis', '/financials', '/regime', '/monitor', '/abnormal', '/lots', '/signals', '/paper', '/review', '/research/engines']
    const ids = ['/', '/market-dashboard', ...PBCIO_GROUPS.flatMap(group => [...group.pages]), ...originals]
    const entries = [...new Set(ids)].map(id => ({ id }))
    expect(pbcioNavigationEntries(entries)).toEqual(entries)
    const tree = pbcioNavLayout({ v: 1, items: entries.map(x => ({ type: 'page' as const, id: x.id })) }, entries.map(x => x.id))
    const pages = tree.items.flatMap(navPageIds)
    for (const id of entries.map(x => x.id)) expect(pages.filter(page => page === id)).toHaveLength(1)
    const stocks = tree.items.flatMap(node => node.type === 'group' ? node.children : []).find(node => node.id === 'group:pbcio-stocks')
    expect(stocks?.type).toBe('group')
    if (stocks) expect(navPageIds(stocks)).toEqual(expect.arrayContaining(['/stock-analysis', '/limit-ladder', '/concept-analysis', '/industry-analysis', '/financials', '/regime']))
  })
})
