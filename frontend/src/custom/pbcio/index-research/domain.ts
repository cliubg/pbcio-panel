// 指数发现领域层：候选查询、研究集与页面级快照引用。
// 纯函数 + 本地仓库，不新增后端接口，不写真实数据根。

import type { IndexCoverage, IndexCrossSection, ResearchEntity } from '@/lib/pbcioTypes'

export const PARSER_VERSION = 'pbcio-index-candidate/1'
export const RESEARCH_SET_STORAGE_KEY = 'pbcio-index-research-set-v1'
export const RESEARCH_SET_SCHEMA_VERSION = 1
export const MIN_SET_SIZE = 3
export const MAX_SET_SIZE = 5

export type MarketScope = 'CN' | 'HK' | 'US'
export type CandidateField = 'name' | 'symbol' | 'market' | 'category' | 'common_only' | 'keyword'
export type CandidateOperator = 'eq' | 'contains' | 'in'
export type SupportStatus = 'supported' | 'unsupported' | 'needs_confirmation'
export type CoverageStatus = 'ready' | 'partial' | 'missing'
export type CoverageLevel = 'available' | 'missing' | 'unknown'

export interface CandidateCondition {
  condition_id: string
  source_phrase: string
  field: CandidateField
  operator: CandidateOperator
  value: string | boolean | string[]
  support_status: SupportStatus
  confidence: number
}

export interface CandidateQuery {
  query_id: string
  raw_text: string
  conditions: CandidateCondition[]
  market_scope: MarketScope[]
  parser_version: string
  created_at: string
}

export type CandidateSort = 'match' | 'common' | 'return' | 'volatility' | 'valuation' | 'date'

export interface IndexCandidate {
  symbol: string
  name: string
  market: MarketScope
  category: string
  currency?: string
  source?: string
  compiler?: string
  scale?: number | null
  is_common: boolean
  match_reasons: string[]
  match_score: number
  latest_daily_date: string | null
  valuation_coverage: CoverageLevel
  constituent_coverage: CoverageLevel
  coverage_status: CoverageStatus
  data_gaps: string[]
  period_return_pct?: number | null
  volatility_20d?: number | null
}

export interface EvidenceRef {
  kind: 'catalog' | 'coverage' | 'cross-section'
  label: string
  as_of?: string
  generation?: number
}

export interface CandidateResponse {
  query_id: string
  query: CandidateQuery
  candidates: IndexCandidate[]
  rejected_conditions: CandidateCondition[]
  next_actions: ('edit_conditions' | 'add_to_research_set' | 'compare')[]
}

export interface SnapshotRef {
  snapshot_id: string
  research_set_revision: number
  generation: number
  data_mode: 'published' | 'sample'
  scope_mode: 'page'
  requested_window: { start: string; end: string }
  window_note?: string
  as_of: string
  selected_symbols: string[]
  source_fingerprint: string
  status: 'ready' | 'partial' | 'stale'
  evidence: EvidenceRef[]
}

export interface ResearchSet {
  research_set_id: string
  title: string
  revision: number
  status: 'draft' | 'ready' | 'partial' | 'stale'
  objects: IndexCandidate[]
  snapshot?: SnapshotRef
  created_at: string
  updated_at: string
}

export interface CandidateSources {
  catalog: ResearchEntity[]
  coverage?: IndexCoverage | null
  crossSections?: IndexCrossSection[]
  marketScope: MarketScope[]
  commonSymbols?: Set<string>
}

/** 短稳定哈希：只用于本地 id 与快照指纹，不求密码学强度。 */
export function stableHash(input: string): string {
  let hash = 5381
  for (let index = 0; index < input.length; index += 1) {
    hash = ((hash << 5) + hash + input.charCodeAt(index)) >>> 0
  }
  return hash.toString(36)
}

export function candidateKey(candidate: Pick<IndexCandidate, 'market' | 'symbol'>): string {
  return `${candidate.market}:${candidate.symbol}`
}

const DAY_MS = 86_400_000
const MIN_WINDOW_DAYS = 30
const MAX_WINDOW_DAYS = 2000

export interface EffectiveWindow {
  start: string
  end: string
  days: number
  requested_start: string
  requested_end: string
  adjusted: boolean
  note?: string
}

function parseIsoDate(value: string): number | null {
  const time = Date.parse(`${value}T00:00:00Z`)
  return Number.isFinite(time) ? time : null
}

function isoDate(time: number): string {
  return new Date(time).toISOString().slice(0, 10)
}

/**
 * 把页面选择的区间映射到后端实际计算窗口。
 * 后端 cross-section 只接受 days=30..2000，并以今天为结束日；
 * 因此 requested_window、界面区间和请求天数必须共用这里的结果。
 */
export function resolveEffectiveWindow(start: string, end: string, today: string): EffectiveWindow {
  const startTime = parseIsoDate(start)
  const endTime = parseIsoDate(end)
  const todayTime = parseIsoDate(today)
  const rawDays = startTime !== null && endTime !== null
    ? Math.round((endTime - startTime) / DAY_MS)
    : 366
  const days = Math.min(MAX_WINDOW_DAYS, Math.max(MIN_WINDOW_DAYS, Number.isFinite(rawDays) ? rawDays : 366))
  const effectiveEndTime = todayTime ?? endTime ?? Date.now()
  const effectiveStartTime = effectiveEndTime - days * DAY_MS
  const notes: string[] = []
  if (startTime === null || endTime === null || todayTime === null) {
    notes.push('日期无法解析，按默认 366 天窗口计算')
  } else if (rawDays < MIN_WINDOW_DAYS) {
    notes.push('所选区间不足 30 天，按后端最小 30 天计算')
  } else if (rawDays > MAX_WINDOW_DAYS) {
    notes.push('所选区间超过 2000 天，按后端最大 2000 天计算')
  }
  if (effectiveStartTime !== startTime || effectiveEndTime !== endTime) {
    if (!notes.length) notes.push('后端按今日结束日期计算有效区间')
  }
  return {
    start: isoDate(effectiveStartTime),
    end: isoDate(effectiveEndTime),
    days,
    requested_start: start,
    requested_end: end,
    adjusted: notes.length > 0,
    note: notes.length ? notes.join('；') : undefined,
  }
}

const UNSUPPORTED_MARKERS = ['行业成员', '主题成员', '规模', 'ETF', '基金', '产品关系', '成分股', '重仓']
const MARKET_MARKERS: Record<string, MarketScope> = {
  A股: 'CN', a股: 'CN', CN: 'CN', '中国大陆': 'CN',
  港股: 'HK', HK: 'HK', '香港': 'HK',
  美股: 'US', US: 'US', '美国': 'US',
}
const CATEGORY_MARKERS = ['宽基', '行业', '主题']
const COMMON_MARKERS = ['常看指数', '常看', '常用指数', '常用']

function conditionId(field: CandidateField, value: string): string {
  return `${field}:${stableHash(value)}`
}

function looksLikeSymbol(phrase: string): boolean {
  return /^[0-9]{4,6}(?:\.(?:SH|SZ|BJ))?$/.test(phrase)
    || /^[0-9]{5}\.HK$/.test(phrase)
    || /^[A-Z]{1,6}(?:\.(?:SH|SZ|HK|US))?$/.test(phrase)
}

/**
 * 确定性规则解析。不支持的短语原样保留并标记 unsupported，
 * 绝不静默降级成名称匹配。
 */
export function parseCandidateQuery(rawText: string, now = new Date()): CandidateQuery {
  const trimmed = rawText.trim()
  // 先按显式分隔符切段；含不支持标记的整段原样保留，避免把用户原话拆碎后误判成名称匹配。
  const segments = trimmed ? trimmed.split(/[,，、;；/]+/).map(item => item.trim()).filter(Boolean) : []
  const phrases: string[] = []
  for (const segment of segments) {
    const hasUnsupported = UNSUPPORTED_MARKERS.some(marker => segment.toLowerCase().includes(marker.toLowerCase()))
    if (hasUnsupported) phrases.push(segment)
    else phrases.push(...segment.split(/\s+/).map(item => item.trim()).filter(Boolean))
  }
  const conditions: CandidateCondition[] = []
  const marketScope = new Set<MarketScope>()

  for (const phrase of phrases) {
    const unsupported = UNSUPPORTED_MARKERS.find(marker => phrase.toLowerCase().includes(marker.toLowerCase()))
    if (unsupported) {
      conditions.push({
        condition_id: conditionId('keyword', phrase),
        source_phrase: phrase,
        field: 'keyword',
        operator: 'contains',
        value: phrase,
        support_status: 'unsupported',
        confidence: 0,
      })
      continue
    }

    const market = MARKET_MARKERS[phrase]
    if (market) {
      marketScope.add(market)
      conditions.push({
        condition_id: conditionId('market', market),
        source_phrase: phrase,
        field: 'market',
        operator: 'eq',
        value: market,
        support_status: 'supported',
        confidence: 1,
      })
      continue
    }

    const common = COMMON_MARKERS.find(item => phrase.includes(item))
    if (common) {
      conditions.push({
        condition_id: conditionId('common_only', 'true'),
        source_phrase: phrase,
        field: 'common_only',
        operator: 'eq',
        value: true,
        support_status: 'supported',
        confidence: 1,
      })
      continue
    }

    const category = CATEGORY_MARKERS.find(item => phrase === item)
    if (category) {
      conditions.push({
        condition_id: conditionId('category', category),
        source_phrase: phrase,
        field: 'category',
        operator: 'eq',
        value: category,
        support_status: 'supported',
        confidence: 1,
      })
      continue
    }

    if (looksLikeSymbol(phrase)) {
      conditions.push({
        condition_id: conditionId('symbol', phrase),
        source_phrase: phrase,
        field: 'symbol',
        operator: 'eq',
        value: phrase,
        support_status: 'supported',
        confidence: 1,
      })
      continue
    }

    conditions.push({
      condition_id: conditionId('keyword', phrase),
      source_phrase: phrase,
      field: 'keyword',
      operator: 'contains',
      value: phrase,
      support_status: 'supported',
      confidence: 0.6,
    })
  }

  return {
    query_id: stableHash(`${PARSER_VERSION}|${trimmed.toLowerCase()}`),
    raw_text: trimmed,
    conditions,
    market_scope: Array.from(marketScope),
    parser_version: PARSER_VERSION,
    created_at: now.toISOString(),
  }
}

function coverageCell(coverage: IndexCoverage | null | undefined, market: MarketScope, category: string) {
  return coverage?.cells?.find(cell => cell.market === market && cell.category === category)
}

function toLevel(value: boolean | undefined | null): CoverageLevel {
  if (value === true) return 'available'
  if (value === false) return 'missing'
  return 'unknown'
}

function scoreCandidate(candidate: IndexCandidate, query: CandidateQuery): { score: number; reasons: string[] } {
  let score = 0
  const reasons: string[] = []
  const name = candidate.name.toLowerCase()
  const symbol = candidate.symbol.toLowerCase()

  for (const condition of query.conditions) {
    if (condition.support_status === 'unsupported') continue
    const value = String(condition.value).toLowerCase()
    if (condition.field === 'symbol' && symbol === value) {
      score = Math.max(score, 100)
      reasons.push(`代码精确匹配 ${condition.source_phrase}`)
    } else if (condition.field === 'symbol' && symbol.includes(value)) {
      score = Math.max(score, 70)
      reasons.push(`代码包含 ${condition.source_phrase}`)
    } else if (condition.field === 'keyword' && name === value) {
      score = Math.max(score, 90)
      reasons.push(`名称精确匹配 ${condition.source_phrase}`)
    } else if (condition.field === 'keyword' && name.includes(value)) {
      score = Math.max(score, 55)
      reasons.push(`名称包含 ${condition.source_phrase}`)
    } else if (condition.field === 'name' && candidate.name === String(condition.value)) {
      score = Math.max(score, 95)
      reasons.push(`名称精确匹配 ${condition.source_phrase}`)
    } else if (condition.field === 'category' && candidate.category === String(condition.value)) {
      score = Math.max(score, 40)
      reasons.push(`分类为 ${condition.source_phrase}`)
    } else if (condition.field === 'market' && candidate.market === String(condition.value)) {
      score = Math.max(score, 30)
      reasons.push(`市场为 ${condition.source_phrase}`)
    } else if (condition.field === 'common_only' && condition.value === true && candidate.is_common) {
      score = Math.max(score, 20)
      reasons.push('属于常看指数')
    }
  }

  if (query.conditions.length === 0) {
    score = candidate.coverage_status === 'ready' ? 10 : 5
    reasons.push('未给条件，按目录与就绪度列出')
  }

  return { score, reasons }
}

function matchesQuery(candidate: IndexCandidate, query: CandidateQuery): boolean {
  const supported = query.conditions.filter(condition => condition.support_status !== 'unsupported')
  if (!supported.length) return true
  // 所有受支持条件都必须成立：多条件是交集，不是任一命中。
  return supported.every(condition => {
    const value = String(condition.value).toLowerCase()
    if (condition.field === 'symbol') return candidate.symbol.toLowerCase().includes(value)
    if (condition.field === 'keyword') return candidate.name.toLowerCase().includes(value)
    if (condition.field === 'name') return candidate.name === String(condition.value)
    if (condition.field === 'category') return candidate.category === String(condition.value)
    if (condition.field === 'market') return candidate.market === String(condition.value)
    if (condition.field === 'common_only') return condition.value !== true || candidate.is_common
    return true
  })
}

/**
 * 把现有 catalog / coverage / cross-section 归一成候选，
 * 页面搜索与 AI 共用这一条路径，因此顺序与依据天然一致。
 */
export function buildCandidateResponse(
  query: CandidateQuery,
  sources: CandidateSources,
): CandidateResponse {
  const rejected = query.conditions.filter(condition => condition.support_status === 'unsupported')

  // 目录里存在同名对象时，把关键词条件升级成名称精确条件，保留原 query_id。
  const exactNames = new Set(sources.catalog.map(row => String(row.name || '')))
  const effectiveConditions = query.conditions.map(condition =>
    condition.support_status === 'supported'
      && condition.field === 'keyword'
      && exactNames.has(String(condition.value))
      ? { ...condition, field: 'name' as const, operator: 'eq' as const, confidence: 1 }
      : condition,
  )
  const effectiveQuery: CandidateQuery = { ...query, conditions: effectiveConditions }

  const crossBySymbol = new Map<string, IndexCrossSection['items'][number]>()
  for (const section of sources.crossSections ?? []) {
    for (const item of section.items ?? []) crossBySymbol.set(`${section.market}:${item.symbol}`, item)
  }

  const candidates: IndexCandidate[] = []
  for (const row of sources.catalog) {
    const market = String(row.market || '') as MarketScope
    if (!['CN', 'HK', 'US'].includes(market)) continue
    if (sources.marketScope.length && !sources.marketScope.includes(market)) continue

    const category = String(row.category || '')
    const cell = coverageCell(sources.coverage, market, category)
    const cross = crossBySymbol.get(`${market}:${String(row.symbol)}`)
    // 横截面最具体，其次目录行自身的有效日期，最后才是市场+分类的覆盖单元。
    const latest = cross?.latest_date
      || (row.latest_date ? String(row.latest_date) : '')
      || cell?.latest_date
      || null

    const daily = latest ? 'available' : 'missing'
    const valuation: CoverageLevel = cell
      ? toLevel((cell.valuation_coverage_pct ?? 0) > 0)
      : 'unknown'
    // 现有目录与覆盖接口不提供成分覆盖，诚实地标为未知并列入缺口。
    const constituent: CoverageLevel = 'unknown'
    const gaps: string[] = []
    if (daily === 'missing') gaps.push('缺少日线')
    if (valuation === 'missing') gaps.push('缺少估值覆盖')
    if (valuation === 'unknown') gaps.push('估值覆盖未知')
    gaps.push('成分覆盖未知')

    const status: CoverageStatus = daily === 'missing'
      ? 'missing'
      : valuation === 'missing' || valuation === 'unknown'
        ? 'partial'
        : 'ready'

    const candidate: IndexCandidate = {
      symbol: String(row.symbol),
      name: String(row.name || row.symbol),
      market,
      category,
      currency: row.currency ? String(row.currency) : undefined,
      source: row.source ? String(row.source) : undefined,
      compiler: row.compiler ? String(row.compiler) : row.publisher ? String(row.publisher) : undefined,
      scale: typeof row.constituent_count === 'number' ? row.constituent_count
        : typeof row.scale === 'number' ? row.scale
        : null,
      is_common: sources.commonSymbols?.has(String(row.symbol)) ?? false,
      match_reasons: [],
      match_score: 0,
      latest_daily_date: latest,
      valuation_coverage: valuation,
      constituent_coverage: constituent,
      coverage_status: status,
      data_gaps: gaps,
      period_return_pct: cross?.period_return_pct ?? null,
      volatility_20d: cross?.volatility_20d ?? null,
    }

    if (!matchesQuery(candidate, effectiveQuery)) continue
    const scored = scoreCandidate(candidate, effectiveQuery)
    candidate.match_score = scored.score
    candidate.match_reasons = scored.reasons
    candidates.push(candidate)
  }

  candidates.sort((left, right) => {
    if (right.match_score !== left.match_score) return right.match_score - left.match_score
    if (left.coverage_status !== right.coverage_status) {
      const rank: Record<CoverageStatus, number> = { ready: 0, partial: 1, missing: 2 }
      return rank[left.coverage_status] - rank[right.coverage_status]
    }
    return left.symbol.localeCompare(right.symbol)
  })

  const next_actions: CandidateResponse['next_actions'] = []
  if (effectiveQuery.conditions.some(condition => condition.support_status === 'unsupported')) next_actions.push('edit_conditions')
  if (candidates.length) next_actions.push('add_to_research_set')
  if (candidates.length >= 2) next_actions.push('compare')

  return { query_id: query.query_id, query: effectiveQuery, candidates, rejected_conditions: rejected, next_actions }
}

const SORT_LABELS: Record<CandidateSort, string> = {
  match: '匹配质量', common: '常看优先', return: '区间收益', volatility: '年化波动', valuation: '估值覆盖', date: '日线截止',
}

export function candidateSortLabel(sort: CandidateSort): string {
  return SORT_LABELS[sort]
}

/** 显式排序：字段名、日期与来源始终在界面上可见。 */
export function sortCandidates(candidates: IndexCandidate[], sort: CandidateSort): IndexCandidate[] {
  const rows = candidates.slice()
  const bySymbol = (left: IndexCandidate, right: IndexCandidate) => left.symbol.localeCompare(right.symbol)
  rows.sort((left, right) => {
    switch (sort) {
      case 'common':
        if (left.is_common !== right.is_common) return left.is_common ? -1 : 1
        return bySymbol(left, right)
      case 'return':
        return (right.period_return_pct ?? -Infinity) - (left.period_return_pct ?? -Infinity) || bySymbol(left, right)
      case 'volatility':
        return (left.volatility_20d ?? Infinity) - (right.volatility_20d ?? Infinity) || bySymbol(left, right)
      case 'valuation':
        return String(left.valuation_coverage).localeCompare(String(right.valuation_coverage)) || bySymbol(left, right)
      case 'date':
        return String(right.latest_daily_date || '').localeCompare(String(left.latest_daily_date || '')) || bySymbol(left, right)
      case 'match':
      default: {
        if (left.match_score !== right.match_score) return right.match_score - left.match_score
        if (left.is_common !== right.is_common) return left.is_common ? -1 : 1
        const rank: Record<CoverageStatus, number> = { ready: 0, partial: 1, missing: 2 }
        if (rank[left.coverage_status] !== rank[right.coverage_status]) {
          return rank[left.coverage_status] - rank[right.coverage_status]
        }
        return bySymbol(left, right)
      }
    }
  })
  return rows
}

/** 收集本次响应的 generation；不一致时上层据此把快照标成 stale。 */
export function collectGenerations(sources: CandidateSources): number[] {
  const generations = new Set<number>()
  if (typeof sources.coverage?.generation === 'number') generations.add(sources.coverage.generation)
  for (const section of sources.crossSections ?? []) {
    if (typeof section.generation === 'number') generations.add(section.generation)
  }
  return Array.from(generations).sort((left, right) => left - right)
}

export interface SnapshotInput {
  revision: number
  symbols: string[]
  window: { start: string; end: string }
  window_note?: string
  sources: CandidateSources
  dataMode?: 'published' | 'sample'
}

/**
 * 页面级读取引用。generation 冲突时返回 stale，不伪造 ready。
 */
export function buildSnapshotRef(input: SnapshotInput): SnapshotRef {
  const generations = collectGenerations(input.sources)
  const generation = generations[0] ?? 0
  const stale = generations.length > 1
  const fingerprintSource = [
    input.symbols.slice().sort().join(','),
    input.window.start,
    input.window.end,
    String(generation),
    generations.join('/'),
  ].join('|')
  const asOf = input.sources.crossSections?.map(section => section.as_of).filter(Boolean).sort().at(-1)
    || input.sources.coverage?.as_of
    || ''
  const status: SnapshotRef['status'] = stale ? 'stale' : 'partial'

  const evidence: EvidenceRef[] = [
    { kind: 'catalog', label: '指数目录' },
    { kind: 'coverage', label: '覆盖状态', as_of: input.sources.coverage?.as_of, generation: input.sources.coverage?.generation },
    { kind: 'cross-section', label: '区间表现', as_of: asOf || undefined, generation },
  ]

  return {
    snapshot_id: stableHash(fingerprintSource),
    research_set_revision: input.revision,
    generation,
    data_mode: input.dataMode ?? 'published',
    scope_mode: 'page',
    requested_window: { ...input.window },
    window_note: input.window_note,
    as_of: asOf || '',
    selected_symbols: input.symbols.slice().sort(),
    source_fingerprint: stableHash(fingerprintSource),
    status,
    evidence,
  }
}

interface StoredResearchSet {
  schema_version: number
  sets: ResearchSet[]
}

function isBrowser(): boolean {
  return typeof localStorage !== 'undefined'
}

function readStore(): StoredResearchSet {
  if (!isBrowser()) return { schema_version: RESEARCH_SET_SCHEMA_VERSION, sets: [] }
  try {
    const raw = localStorage.getItem(RESEARCH_SET_STORAGE_KEY)
    if (!raw) return { schema_version: RESEARCH_SET_SCHEMA_VERSION, sets: [] }
    const parsed = JSON.parse(raw) as StoredResearchSet
    if (parsed?.schema_version !== RESEARCH_SET_SCHEMA_VERSION || !Array.isArray(parsed.sets)) {
      return { schema_version: RESEARCH_SET_SCHEMA_VERSION, sets: [] }
    }
    return parsed
  } catch {
    return { schema_version: RESEARCH_SET_SCHEMA_VERSION, sets: [] }
  }
}

function writeStore(store: StoredResearchSet): void {
  if (!isBrowser()) return
  try {
    localStorage.setItem(RESEARCH_SET_STORAGE_KEY, JSON.stringify(store))
  } catch {
    // 存储不可用时保持内存态可用，不阻断研究。
  }
}

export class ResearchSetRepository {
  load(): ResearchSet[] {
    return readStore().sets
  }

  save(set: ResearchSet): ResearchSet {
    const store = readStore()
    const index = store.sets.findIndex(item => item.research_set_id === set.research_set_id)
    const next = { ...set, updated_at: new Date().toISOString() }
    if (index >= 0) store.sets[index] = next
    else store.sets.push(next)
    writeStore(store)
    return next
  }

  clear(): void {
    if (!isBrowser()) return
    try {
      localStorage.removeItem(RESEARCH_SET_STORAGE_KEY)
    } catch {
      // ignore
    }
  }
}

export function createResearchSet(objects: IndexCandidate[], title: string, revision = 1, now = new Date()): ResearchSet {
  const timestamp = now.toISOString()
  return {
    research_set_id: stableHash(`${timestamp}|${objects.map(candidateKey).sort().join(',')}`),
    title: title.trim() || '未命名研究集',
    revision: Math.max(1, revision),
    status: objects.length >= MIN_SET_SIZE ? 'ready' : 'draft',
    objects: objects.slice(0, MAX_SET_SIZE),
    created_at: timestamp,
    updated_at: timestamp,
  }
}

export function canCreateResearchSet(count: number): boolean {
  return count >= MIN_SET_SIZE && count <= MAX_SET_SIZE
}
