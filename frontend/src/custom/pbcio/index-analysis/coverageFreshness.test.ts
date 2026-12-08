import { describe, expect, it } from 'vitest'
import { coverageFreshness } from './coverageFreshness'

describe('coverageFreshness', () => {
  it('treats a weekend or holiday-sized gap as current', () => {
    expect(coverageFreshness('2026-12-08', '2026-12-06')).toMatchObject({ status: 'current', days: 2, label: '最新' })
  })

  it('flags a short source delay without calling it stale', () => {
    expect(coverageFreshness('2026-12-08', '2026-12-01')).toMatchObject({ status: 'lagging', days: 7, label: '滞后 7 天' })
  })

  it('marks a long delay as stale', () => {
    expect(coverageFreshness('2026-12-08', '2026-11-01')).toMatchObject({ status: 'stale', days: 37, label: '滞后 37 天' })
  })

  it('does not infer freshness when either date is missing', () => {
    expect(coverageFreshness('2026-12-08', undefined)).toMatchObject({ status: 'unknown', label: '日期未确认' })
    expect(coverageFreshness(undefined, '2026-12-08')).toMatchObject({ status: 'unknown', label: '日期未确认' })
  })
})
