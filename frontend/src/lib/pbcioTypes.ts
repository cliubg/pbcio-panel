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

export interface NativePipelineHealthEntry extends ResearchRow {
  status: string
  job_id?: string | null
  target_date?: string | null
  rows_received?: number | null
  latest_date?: string | null
  error_category?: string | null
  checked_at?: string | null
  error?: string | null
  projection_source?: string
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

export interface SampleCatalogTask extends ResearchRow {
  dataset?: string
  status?: string
}

export interface SampleCatalog {
  schema_version: number
  active_bundle_id: string
  provider_id: string
  provider_kind: string
  data_origin: string
  as_of: string
  read_only: boolean
  network_required: boolean
  credential_required: boolean
  tasks: SampleCatalogTask[]
  health: { status: string }
}

export interface SampleObservation {
  schema_version: number
  data_mode: 'sample'
  provider_id: string
  provider_kind: string
  snapshot_id: string
  source: string
  data_origin: 'synthetic'
  read_only: true
  dataset: string
  object: {
    kind: string
    id: string
    market?: string | null
    currency?: string | null
  }
  filters: {
    asset_type?: string | null
    symbol?: string | null
    start_date?: string | null
    end_date?: string | null
  }
  generation: null
  coverage: {
    first_date: string | null
    last_date: string | null
    rows: number
    complete: boolean
  }
  rows: ResearchRow[]
  health: {
    status: string
    checksum_matched: boolean
    network_used: boolean
  }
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
  latest_run?: ResearchRow | null
  latest_signals?: ResearchRow[]
  paper?: ResearchRow
}

export interface QuantDashboardCurvePoint {
  date: string
  value: number
}

export interface QuantDashboardCurveSeries extends ResearchRow {
  id: string
  label: string
  basis?: string
  account_id?: string
  strategies: string[]
  points: QuantDashboardCurvePoint[]
}

export interface QuantDashboardStrategy extends QuantStrategy {
  latest_run?: ResearchRow | null
  signal_count?: number
  signal_change?: ResearchRow
  run_health?: ResearchRow
  model_iteration?: ResearchRow
  top_signals?: ResearchRow[]
  schedule?: ResearchRow
  training_schedule?: ResearchRow
  account?: ResearchRow | null
  curve?: ResearchRow
}

export interface QuantDashboard {
  schema_version: number
  generated_at: string
  formal_enabled: boolean
  strategies: QuantDashboardStrategy[]
  summary: ResearchRow & {
    strategy_count?: number
    configured_count?: number
    scheduled_count?: number
    training_scheduled_count?: number
    attention_count?: number
    latest_input_as_of?: string | null
    next_run_at?: string | null
    health_counts?: Record<string, number>
  }
  comparison: ResearchRow & {
    available: boolean
    reason?: string | null
    comparison_start?: string | null
    series: QuantDashboardCurveSeries[]
  }
  notes: string[]
}

export interface IndexAnalysisComponent {
  key: string
  label: string
  available: boolean
  value?: number
  unit?: string
  score?: number
  note?: string
}

export interface FearGreedResult {
  available: boolean
  reason?: string
  score?: number
  label?: string
  components?: IndexAnalysisComponent[]
  as_of?: string
  observations?: number
  history?: {
    date: string
    score: number
    label: string
    components: Record<string, number>
  }[]
  regime_distribution?: {
    label: string
    count: number
    pct: number
  }[]
  history_change_20d?: number | null
  note?: string
}

export interface ErpSeriesPoint { date: string; erp: number; pe: number; bond_yield: number }

export interface ErpResult {
  available: boolean
  reason?: string
  latest?: number
  latest_date?: string
  latest_pe?: number
  latest_bond_yield?: number
  samples?: number
  bond_source?: string
  mean?: number
  std?: number
  zscore?: number
  percentile?: number
  band_low?: number
  band_high?: number
  series?: ErpSeriesPoint[]
}

export interface IndexValuationHistory {
  available: boolean
  reason?: string
  observations?: number
  latest_date?: string
  latest_pe?: number
  samples?: number
  start_date?: string
  mean?: number
  median?: number
  std?: number
  zscore?: number | null
  percentile?: number
  band_low?: number
  band_high?: number
  minimum?: number
  maximum?: number
  source?: string
  valuation_field?: string
  series?: { date: string; pe: number }[]
  note?: string
}

export interface ErpMatrixCell {
  available: boolean
  reason?: string
  latest?: number
  latest_date?: string
  latest_pe?: number
  latest_bond_yield?: number
  samples?: number
  bond_source?: string
  mean?: number
  std?: number
  zscore?: number
  percentile?: number
  band_low?: number
  band_high?: number
  valuation_sources?: string[]
  bond_sources?: string[]
}

export interface IndexRiskMatrix {
  available: boolean
  benchmarks: {
    symbol: string
    name: string
    market: 'CN' | 'US'
    combinations: Record<'CN' | 'US', ErpMatrixCell>
  }[]
  note: string
  generation: number
}

export type MarketEnvironmentStatus = 'ready' | 'partial' | 'missing' | 'stale' | 'failed'

export interface MarketEnvironmentInputStatus {
  available: boolean
  source?: string | null
  sources?: string[]
  first_date?: string | null
  latest_date?: string | null
  row_count?: number
  reason?: string | null
}

export interface MarketEnvironmentEvidenceRef {
  evidence_id: string
  generation: number
  dataset: string
  symbol: string
  source: string
  as_of: string | null
  fields: string[]
}

export interface MarketEnvironmentGap {
  panel: string
  dataset: string
  reason: string
  last_available_date: string | null
}

export interface MarketEnvironmentErpHistoryPoint {
  valuation_date: string
  bond_observation_date: string | null
  spread_pct: number | null
  pe: number | null
  bond_yield_pct: number | null
}

export interface MarketEnvironmentErp {
  available: boolean
  status: MarketEnvironmentStatus
  current_spread_pct: number | null
  historical_percentile: number | null
  zscore: number | null
  pe_input: number | null
  earnings_yield_pct: number | null
  bond_yield_input: number | null
  valuation_date: string | null
  bond_observation_date: string | null
  sample_count: number
  history_start?: string
  history: MarketEnvironmentErpHistoryPoint[]
  sources: string[]
  mean_pct?: number
  band_low_pct?: number
  band_high_pct?: number
  reason?: string
  applicability?: 'applicable' | 'background_only' | 'not_applicable'
}

export interface MarketEnvironmentFearGreedComponent {
  key: string
  label: string
  available: boolean
  value?: number
  unit?: string
  score?: number
  note?: string
}

export interface MarketEnvironmentFearGreedHistoryPoint {
  date: string
  score: number
  label: string
  components: Record<string, number>
}

export interface MarketEnvironmentRegimeDistribution {
  label: string
  count: number
  pct: number
}

export interface MarketEnvironmentFearGreed {
  available: boolean
  status: MarketEnvironmentStatus
  score: number | null
  label: string | null
  market_observation_date: string | null
  bond_observation_date: string | null
  previous_bond_observation_date?: string | null
  observations: number
  history_start?: string
  history_change_20d?: number | null
  components: MarketEnvironmentFearGreedComponent[]
  history: MarketEnvironmentFearGreedHistoryPoint[]
  regime_distribution: MarketEnvironmentRegimeDistribution[]
  omitted_inputs: string[]
  sources: string[]
  reason?: string
  applicability?: 'applicable' | 'background_only' | 'not_applicable'
}

export interface BroadBenchmarkEnvironment {
  benchmark_symbol: string
  benchmark_name: string
  benchmark_market: 'CN' | 'HK' | 'US'
  role: 'research_object' | 'background_only'
  requested_by_symbol?: string
  bond_leg: {
    market: 'CN' | 'US'
    label: string
    symbol: string
  }
  status: MarketEnvironmentStatus
  erp: MarketEnvironmentErp
  fear_greed: MarketEnvironmentFearGreed
  inputs: {
    daily: MarketEnvironmentInputStatus
    valuation: MarketEnvironmentInputStatus
    bond: MarketEnvironmentInputStatus
  }
  evidence: MarketEnvironmentEvidenceRef[]
  gaps: MarketEnvironmentGap[]
}

export interface MarketEnvironmentResponse {
  schema_version: number
  scope_mode: 'standalone'
  environment_id: string
  snapshot_id: string | null
  research_set_revision: number | null
  generation: number
  requested_as_of: string | null
  status: MarketEnvironmentStatus
  requested_combinations: Array<{
    benchmark_symbol: string
    bond_market: 'CN' | 'US'
  }>
  items: BroadBenchmarkEnvironment[]
  warnings: string[]
}

export interface IndexCoverage {
  available: boolean
  as_of?: string
  cells: {
    market: 'CN' | 'HK' | 'US'
    category: string
    total_count: number
    available_count: number
    missing_count: number
    coverage_pct?: number | null
    latest_date?: string | null
    valuation_available_count?: number
    valuation_missing_count?: number
    valuation_coverage_pct?: number | null
    valuation_latest_date?: string | null
    valuation_sources?: {
      name: string
      display_name: string
      enabled: boolean
      markets: string[]
      categories: string[]
    }[]
  }[]
  totals: {
    total_count: number
    available_count: number
    missing_count: number
    coverage_pct?: number | null
    valuation_available_count?: number
    valuation_missing_count?: number
    valuation_coverage_pct?: number | null
  }
  note?: string
  generation: number
}

export interface IndexRelativeAnalysis {
  available: boolean
  reason?: string
  symbol?: string
  benchmark?: string
  range?: { start: string; end: string }
  common_start?: string
  common_end?: string
  observations?: number
  asset_return_pct?: number
  benchmark_return_pct?: number
  excess_return_pct?: number
  beta?: number | null
  correlation?: number | null
  tracking_error_pct?: number
  asset_volatility_20d?: number | null
  benchmark_volatility_20d?: number | null
  relative_volatility?: number | null
  asset_drawdown_52w?: number | null
  benchmark_drawdown_52w?: number | null
  series?: { symbol: string; points: { date: string; value: number }[] }[]
  monthly_relative?: {
    available: boolean
    reason?: string
    samples?: number
    positive_month_pct?: number
    mean_excess_pct?: number
    best_month?: {
      year: number
      month: number
      asset_return_pct: number
      benchmark_return_pct: number
      excess_return_pct: number
    }
    worst_month?: {
      year: number
      month: number
      asset_return_pct: number
      benchmark_return_pct: number
      excess_return_pct: number
    }
    rows?: {
      year: number
      month: number
      asset_return_pct: number
      benchmark_return_pct: number
      excess_return_pct: number
    }[]
    note?: string
  }
  rolling_linkage?: {
    available: boolean
    reason?: string
    window_days?: number
    observations?: number
    rolling_windows?: number
    latest_date?: string
    latest_correlation?: number | null
    latest_beta?: number | null
    correlation_min?: number | null
    correlation_max?: number | null
    beta_min?: number | null
    beta_max?: number | null
    points?: {
      date: string
      correlation: number | null
      beta: number | null
    }[]
    note?: string
  }
  sources?: { asset: string[]; benchmark: string[] }
  note?: string
  warnings?: string[]
  generation?: number
}

export interface IndexCrossSection {
  available: boolean
  market: 'CN' | 'HK' | 'US'
  category: string
  as_of?: string
  available_count: number
  requested_count: number
  universe_total?: number
  scan_limit?: number
  offset?: number
  next_offset?: number
  has_more?: boolean
  range?: { start: string; end: string; days: number }
  items: {
    symbol: string
    name: string
    market: 'CN' | 'HK' | 'US'
    source?: string
    latest_date: string
    period_return_pct: number
    momentum_20d?: number
    volatility_20d?: number
    drawdown_52w?: number
    observations: number
  }[]
  missing: { symbol: string; name: string; reason: string }[]
  summary?: {
    positive_count: number
    negative_count: number
    unchanged_count: number
    up_share_pct?: number
    median_return_pct?: number
    average_volatility_20d?: number
    average_drawdown_52w?: number
    leader?: { symbol: string; name: string; period_return_pct: number }
    laggard?: { symbol: string; name: string; period_return_pct: number }
  }
  distribution?: { label: string; count: number; pct: number }[]
  correlation?: {
    available: boolean
    reason?: string
    symbols?: { symbol: string; name: string }[]
    matrix?: ((
      | { correlation: number | null; samples?: number | null }
      | null
    )[] | null)[]
    average_pairwise?: number
    highest_pair?: {
      left: { symbol: string; name: string }
      right: { symbol: string; name: string }
      correlation: number
      samples: number
    }
    lowest_pair?: {
      left: { symbol: string; name: string }
      right: { symbol: string; name: string }
      correlation: number
      samples: number
    }
    minimum_observations?: number
    note?: string
  }
  note?: string
  generation?: number
}

export interface IndexMarketOverview {
  available: boolean
  reason?: string
  common_start?: string
  common_end?: string
  common_observations?: number
  reference_date?: string
  markets: {
    symbol: string
    name: string
    market: 'CN' | 'HK' | 'US'
    available: boolean
    reason?: string
    source?: string
    currency?: string
    price_basis?: string
    latest_date?: string
    observations?: number
    period_return_pct?: number
    volatility_20d?: number
    drawdown_52w?: number
    quality?: {
      first_date: string
      latest_date: string
      observations: number
      common_observations: number
      common_coverage_pct: number
      latest_lag_days: number | null
      status: 'aligned' | 'latest_lag' | 'insufficient'
    }
  }[]
  series: {
    symbol: string
    source?: string
    currency?: string
    price_basis?: string
    points: { date: string; value: number }[]
  }[]
  note?: string
  warnings?: string[]
  range?: { start: string; end: string; days: number }
  generation?: number
}

export interface IndexTrendMetrics {
  available: boolean
  reason?: string
  as_of?: string
  observations?: number
  close?: number
  momentum_20d?: number
  momentum_60d?: number
  volatility_20d?: number
  rsi_14?: number
  drawdown_52w?: number
  ma20_deviation?: number
  ma60_deviation?: number
  history?: {
    date: string
    momentum_20d: number
    momentum_60d?: number | null
    volatility_20d?: number | null
    drawdown_52w: number
    rsi_14?: number | null
    ma20_deviation: number
  }[]
}

export interface IndexDrawdownAnalysis {
  available: boolean
  reason?: string
  as_of?: string
  observations?: number
  current_drawdown_pct?: number
  current_peak_date?: string
  current_underwater_days?: number | null
  max_drawdown_pct?: number
  max_drawdown_peak_date?: string
  max_drawdown_trough_date?: string
  max_drawdown_recovery_date?: string | null
  max_drawdown_recovery_observations?: number | null
  max_drawdown_recovery_calendar_days?: number | null
  longest_underwater?: {
    start_date: string
    end_date: string
    observations: number
    calendar_days: number | null
    ongoing: boolean
  } | null
  series?: { date: string; drawdown_pct: number }[]
  note?: string
}

export interface IndexMonthlyReturns {
  available: boolean
  reason?: string
  as_of?: string
  latest_month?: string
  samples?: number
  total_return_pct?: number
  positive_month_pct?: number
  best_month?: { year: number; month: number; return_pct: number }
  worst_month?: { year: number; month: number; return_pct: number }
  years?: {
    year: number
    months: (number | null)[]
    annual_return_pct?: number | null
    positive_months?: number
    negative_months?: number
    flat_months?: number
    observed_months?: number
    through_date?: string | null
  }[]
  seasonality?: {
    available: boolean
    reason?: string
    history_start?: string
    history_end?: string
    years?: number
    samples?: number
    excluded_current_month?: string | null
    months?: {
      month: number
      samples: number
      median_return_pct?: number | null
      mean_return_pct?: number | null
      positive_pct?: number | null
      best_month?: { year: number; month: number; return_pct: number } | null
      worst_month?: { year: number; month: number; return_pct: number } | null
    }[]
    note?: string
  }
  note?: string
}

export interface IndexHoldingPeriodAnalysis {
  available: boolean
  reason?: string
  as_of?: string
  observations?: number
  min_samples?: number
  horizons?: {
    horizon_days: number
    horizon_label: string
    available: boolean
    reason?: string
    samples: number
    positive_pct?: number
    median_return_pct?: number
    mean_return_pct?: number
    p10_return_pct?: number
    p90_return_pct?: number
    worst_return_pct?: number
    best_return_pct?: number
    first_window_start?: string
    first_window_end?: string | null
    last_window_end?: string
    distribution?: {
      label: string
      tone: 'negative' | 'positive'
      count: number
      pct: number
    }[]
  }[]
  note?: string
}

export interface IndexInputStatus {
  dataset: 'daily' | 'index_valuation' | 'yield_curve'
  available: boolean
  source?: string
  sources?: string[]
  available_sources?: string[]
  source_registered: boolean
  row_count: number
  first_date?: string | null
  latest_date?: string | null
  reason?: string | null
}

export interface IndexAnalysis {
  symbol: string
  bond_market: 'CN' | 'US'
  fear_greed: FearGreedResult
  erp: ErpResult
  valuation_history?: IndexValuationHistory
  metrics: IndexTrendMetrics
  drawdown?: IndexDrawdownAnalysis
  holding_periods?: IndexHoldingPeriodAnalysis
  monthly_returns?: IndexMonthlyReturns
  sources: { daily: string[]; valuation: string[]; bond: string[] }
  inputs?: {
    daily: IndexInputStatus
    valuation: IndexInputStatus
    bond: IndexInputStatus
  }
}
