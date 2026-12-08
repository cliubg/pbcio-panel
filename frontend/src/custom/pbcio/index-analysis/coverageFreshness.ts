export type CoverageFreshnessStatus = 'current' | 'lagging' | 'stale' | 'unknown'

export interface CoverageFreshness {
  status: CoverageFreshnessStatus
  days?: number
  label: string
}

const DAY_MS = 86_400_000

function parseDate(value: string | null | undefined): number | undefined {
  if (!value) return undefined
  const parsed = Date.parse(value + 'T00:00:00Z')
  return Number.isFinite(parsed) ? parsed : undefined
}

export function coverageFreshness(asOf: string | null | undefined, latestDate: string | null | undefined): CoverageFreshness {
  const reference = parseDate(asOf)
  const latest = parseDate(latestDate)
  if (reference === undefined || latest === undefined) return { status: 'unknown', label: '日期未确认' }
  const days = Math.max(0, Math.round((reference - latest) / DAY_MS))
  if (days <= 3) return { status: 'current', days, label: '最新' }
  if (days <= 10) return { status: 'lagging', days, label: `滞后 ${days} 天` }
  return { status: 'stale', days, label: `滞后 ${days} 天` }
}

export function coverageFreshnessTone(status: CoverageFreshnessStatus): string {
  if (status === 'current') return 'bg-success/10 text-success'
  if (status === 'lagging') return 'bg-warning/10 text-warning'
  if (status === 'stale') return 'bg-danger/10 text-danger'
  return 'bg-elevated text-muted'
}
