export type ResearchRow = Record<string, unknown>

export interface ResearchEntity extends ResearchRow {
  symbol: string
  name: string
  market: string
  asset_type: string
  currency?: string
  category?: string
  native_symbol?: string
  source?: string
}

export interface ResearchSource {
  name: string
  display_name: string
  description?: string
  datasets: string[]
  config_fields: { name: string; label?: string; secret?: boolean; required?: boolean; default?: unknown }[]
  config: Record<string, unknown>
  enabled: boolean
  configured: boolean
  credential_storage?: Record<string, 'tsp' | 'legacy_config' | 'environment' | 'keychain' | 'missing' | 'unset'>
  connection_test?: ResearchRow | null
  dataset_labels?: Record<string, string>
  health?: Record<string, ResearchRow>
  coverage?: ResearchCoverage[]
  issues?: ResearchRow[]
}

export interface RoutePreview extends ResearchRow {
  key: string
  previous_source: string | null
  target_source: string
  affected_entities: number
  target_entities_with_history: number
  first_date: string | null
  last_date: string | null
  warnings: string[]
  changes: ResearchRow
  requires_acknowledgement: boolean
  can_apply: boolean
  preview_token: string
}

export interface ResearchCoverage extends ResearchRow {
  dataset: string
  source: string
  entities: number
  rows: number
  first_date: string | null
  last_date: string | null
  date_role?: string
  record_first_date?: string | null
  record_last_date?: string | null
  oldest_entity_date: string | null
  updated_at: string
}

export interface ResearchJob {
  id: string
  request: { source: string; dataset: string; params: ResearchRow }
  status: string
  created_at: string
  started_at: string | null
  finished_at: string | null
  error: string | null
  result: ResearchRow | null
  attempts: number
  child_progress?: { total: number; active: number; states: Record<string, number> }
  child_jobs?: ResearchRow[]
}

export interface ResearchObservations {
  symbol: string
  dataset: string
  rows: ResearchRow[]
  summary: ResearchRow
  generation: number
  metadata?: ResearchRow
  reason?: string
  source?: string
  returned_count?: number
  summary_scope?: string
}

export interface ResearchBondSpread {
  symbol: string
  benchmark_symbol: string
  generation: number
  rows: ResearchRow[]
  gaps: { date: string; code: string; reason: string }[]
  summary: ResearchRow
  reason?: string
}

export interface QuantStrategy extends ResearchRow {
  id: string
  name: string
  status: string
  runner_configured?: boolean
  last_inference_health?: string | null
  next_daily_at?: string | null
  input_as_of?: string
  model_version?: string
  reason?: string
  latest_run?: ResearchRow
  latest_signals?: ResearchRow[]
  paper?: ResearchRow
}
