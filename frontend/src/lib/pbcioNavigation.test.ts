import { describe, expect, it } from 'vitest'
import { PBCIO_GROUPS, pbcioNavLayout, pbcioNavPath } from './pbcioNavigation'

describe('PBCIO research navigation', () => {
  it('maps old financial and index deep links to the same stock research group', () => {
    expect(pbcioNavPath('/financials')).toBe('/research/stocks')
    expect(pbcioNavPath('/indices')).toBe('/research/stocks')
    expect(pbcioNavPath('/settings', '?tab=data-sources')).toBe('/research/sources')
    expect(pbcioNavPath('/paper')).toBe('/research/tracking')
  })

  it('presents four primary domains and retains an installed user page', () => {
    const available = ['/', ...PBCIO_GROUPS.flatMap(group => [...group.pages]), '/analysis/user']
    const result = pbcioNavLayout({ v: 1, items: [{ type: 'page', id: '/analysis/user' }] }, available)
    expect(result.items).toHaveLength(4)
    const assets = result.items[1]
    expect(assets.type).toBe('group')
    if (assets.type === 'group') {
      expect(assets.children.some(page => page.id === '/analysis/user')).toBe(true)
      expect(assets.children.some(page => page.id === '/financials')).toBe(false)
    }
  })
})
