import { expect, it } from 'vitest'
import { researchLink } from './researchLinks'

it('returns to the proper research object for an index or a fund rather than an A-share stock page', () => {
  const index = new URL(researchLink({ symbol: 'HSI.HK', asset_type: 'index', market: 'HK' }), 'http://localhost')
  expect(index.searchParams.get('tab')).toBe('index')
  expect(index.searchParams.get('market')).toBe('HK')
  expect(researchLink({ symbol: '000001.OF', asset_type: 'fund' })).toBe('/research/funds?symbol=000001.OF')
  expect(researchLink({ symbol: 'DXY', asset_type: 'series' })).toBe('/research/fx?symbol=DXY')
})
