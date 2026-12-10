// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import {
  MAX_SET_SIZE,
  MIN_SET_SIZE,
  RESEARCH_SET_STORAGE_KEY,
  ResearchSetRepository,
  buildCandidateResponse,
  buildSnapshotRef,
  canCreateResearchSet,
  candidateKey,
  collectGenerations,
  createResearchSet,
  parseCandidateQuery,
  resolveEffectiveWindow,
  sortCandidates,
  type CandidateSources,
  type IndexCandidate,
} from './domain'
import type { IndexCoverage, IndexCrossSection, ResearchEntity } from '@/lib/pbcioTypes'

const COVERAGE: IndexCoverage = {
  available: true,
  as_of: '2026-12-01',
  cells: [
    {
      market: 'CN', category: '宽基', total_count: 5, available_count: 5, missing_count: 0,
      coverage_pct: 100, latest_date: '2026-12-01',
      valuation_available_count: 5, valuation_missing_count: 0, valuation_coverage_pct: 100,
      valuation_latest_date: '2026-12-01', valuation_sources: [],
    },
    {
      market: 'CN', category: '行业', total_count: 4, available_count: 2, missing_count: 2,
      coverage_pct: 50, latest_date: '2026-11-28',
      valuation_available_count: 0, valuation_missing_count: 4, valuation_coverage_pct: 0,
      valuation_latest_date: null, valuation_sources: [],
    },
  ],
  totals: { total_count: 9, available_count: 7, missing_count: 2 },
  generation: 42,
}

function crossSection(generation = 42): IndexCrossSection {
  return {
    available: true,
    market: 'CN',
    category: '宽基',
    as_of: '2026-12-01',
    available_count: 2,
    requested_count: 2,
    items: [
      { symbol: '000300.SH', name: '沪深300', market: 'CN', latest_date: '2026-12-01', period_return_pct: 2.36, volatility_20d: 12, observations: 22 },
      { symbol: '000905.SH', name: '中证500', market: 'CN', latest_date: '2026-12-01', period_return_pct: -1.1, volatility_20d: 15, observations: 22 },
    ],
    missing: [],
    generation,
  }
}

const CATALOG: ResearchEntity[] = [
  { symbol: '000300.SH', name: '沪深300', market: 'CN', asset_type: 'index', category: '宽基', currency: 'CNY' },
  { symbol: '000905.SH', name: '中证500', market: 'CN', asset_type: 'index', category: '宽基', currency: 'CNY' },
  { symbol: '399006.SZ', name: '创业板指', market: 'CN', asset_type: 'index', category: '宽基', currency: 'CNY' },
  { symbol: 'HSTECH.HK', name: '恒生科技', market: 'HK', asset_type: 'index', category: '行业', currency: 'HKD' },
  { symbol: '512480.SH', name: '中证行业指数', market: 'CN', asset_type: 'index', category: '行业', currency: 'CNY' },
]

function sources(overrides: Partial<CandidateSources> = {}): CandidateSources {
  return { catalog: CATALOG, coverage: COVERAGE, crossSections: [crossSection()], marketScope: ['CN', 'HK', 'US'], ...overrides }
}

function candidate(symbol: string, market: 'CN' | 'HK' | 'US' = 'CN'): IndexCandidate {
  return {
    symbol, name: symbol, market, category: '宽基', is_common: false, match_reasons: [], match_score: 0,
    latest_daily_date: '2026-12-01', valuation_coverage: 'available', constituent_coverage: 'unknown',
    coverage_status: 'partial', data_gaps: ['成分覆盖未知'],
  }
}

afterEach(() => localStorage.clear())

describe('DISS-T01 名称与代码解析', () => {
  it('代码走 symbol 精确条件，原短语保留', () => {
    const query = parseCandidateQuery('000300')
    expect(query.conditions).toHaveLength(1)
    expect(query.conditions[0]).toMatchObject({ field: 'symbol', operator: 'eq', value: '000300', source_phrase: '000300' })
  })

  it('exact match 排在 contains 之前', () => {
    const response = buildCandidateResponse(parseCandidateQuery('沪深300'), sources())
    expect(response.candidates[0].symbol).toBe('000300.SH')
    expect(response.candidates[0].match_reasons.join('')).toContain('名称精确匹配')
  })
})

describe('DISS-T03 不支持条件', () => {
  it.each(['关联 ETF 规模较大', '行业成员 银行', '主题成员 AI', '基金 产品关系'])('保留原短语并标 unsupported：%s', (text) => {
    const query = parseCandidateQuery(text)
    const unsupported = query.conditions.filter(item => item.support_status === 'unsupported')
    expect(unsupported.length).toBeGreaterThan(0)
    expect(unsupported.every(item => text.includes(item.source_phrase))).toBe(true)
  })

  it('不支持的条件不会被降级成名称匹配', () => {
    const response = buildCandidateResponse(parseCandidateQuery('关联 ETF 规模较大'), sources())
    expect(response.rejected_conditions).toHaveLength(1)
    expect(response.candidates.map(item => item.match_reasons.join(''))).not.toContain('ETF')
    expect(response.next_actions).toContain('edit_conditions')
  })
})

describe('DISS-T05 零结果', () => {
  it('没有匹配时不产生候选', () => {
    const response = buildCandidateResponse(parseCandidateQuery('不存在的指数XYZ'), sources())
    expect(response.candidates).toHaveLength(0)
    expect(response.next_actions).not.toContain('add_to_research_set')
  })
})

describe('DISS-T06 readiness', () => {
  it('日线、估值、成分覆盖与缺口可见', () => {
    const response = buildCandidateResponse(parseCandidateQuery('沪深300'), sources())
    const first = response.candidates[0]
    expect(first.latest_daily_date).toBe('2026-12-01')
    expect(first.valuation_coverage).toBe('available')
    expect(first.constituent_coverage).toBe('unknown')
    expect(first.data_gaps).toContain('成分覆盖未知')
  })

  it('估值缺失时降级为 partial 并写明缺口', () => {
    const response = buildCandidateResponse(parseCandidateQuery('中证行业指数'), sources())
    const first = response.candidates.find(item => item.symbol === '512480.SH')!
    expect(first.valuation_coverage).toBe('missing')
    expect(first.coverage_status).toBe('partial')
    expect(first.data_gaps).toContain('缺少估值覆盖')
  })
})

describe('DISS-T07 / T08 选择与研究集', () => {
  it('上限 5、下限 3', () => {
    expect(MAX_SET_SIZE).toBe(5)
    expect(MIN_SET_SIZE).toBe(3)
    expect(canCreateResearchSet(2)).toBe(false)
    expect(canCreateResearchSet(3)).toBe(true)
    expect(canCreateResearchSet(6)).toBe(false)
  })

  it('3 个对象可建立 ready，1 至 2 个只是 draft', () => {
    const three = createResearchSet([candidate('A'), candidate('B'), candidate('C')], '三只')
    expect(three.status).toBe('ready')
    const two = createResearchSet([candidate('A'), candidate('B')], '两只')
    expect(two.status).toBe('draft')
    expect(canCreateResearchSet(two.objects.length)).toBe(false)
  })

  it('对象按 market:symbol 去重', () => {
    expect(candidateKey(candidate('000300.SH'))).toBe('CN:000300.SH')
    expect(candidateKey(candidate('000300.SH', 'HK'))).toBe('HK:000300.SH')
  })
})

describe('DISS-T09 / T10 localStorage 与 revision', () => {
  it('写入后可恢复同一研究集', () => {
    const repository = new ResearchSetRepository()
    const set = createResearchSet([candidate('A'), candidate('B'), candidate('C')], '恢复测试')
    repository.save(set)
    expect(localStorage.getItem(RESEARCH_SET_STORAGE_KEY)).toContain('schema_version')
    expect(new ResearchSetRepository().load()[0]).toMatchObject({
      research_set_id: set.research_set_id, title: '恢复测试', revision: 1,
    })
  })

  it('同一 id 再保存会更新而不是重复', () => {
    const repository = new ResearchSetRepository()
    const set = createResearchSet([candidate('A'), candidate('B'), candidate('C')], 'v1')
    repository.save(set)
    repository.save({ ...set, title: 'v2', revision: 2 })
    const loaded = repository.load()
    expect(loaded).toHaveLength(1)
    expect(loaded[0]).toMatchObject({ title: 'v2', revision: 2 })
  })

  it('损坏或版本不符的存储不阻断加载', () => {
    localStorage.setItem(RESEARCH_SET_STORAGE_KEY, '{not json')
    expect(new ResearchSetRepository().load()).toEqual([])
    localStorage.setItem(RESEARCH_SET_STORAGE_KEY, JSON.stringify({ schema_version: 99, sets: [{}] }))
    expect(new ResearchSetRepository().load()).toEqual([])
  })
})

describe('DISS-T11 / T12 SnapshotRef', () => {
  it('同一输入生成稳定 snapshot_id', () => {
    const input = {
      revision: 2,
      symbols: ['000300.SH', '000905.SH', '399006.SZ'],
      window: { start: '2026-11-02', end: '2026-12-01' },
      sources: sources(),
    }
    const first = buildSnapshotRef(input)
    const second = buildSnapshotRef({ ...input, symbols: [...input.symbols].reverse() })
    expect(first.snapshot_id).toBe(second.snapshot_id)
    expect(first.scope_mode).toBe('page')
    expect(first.research_set_revision).toBe(2)
    expect(first.generation).toBe(42)
    expect(first.status).toBe('partial')
  })

  it('generation 不一致时标 stale，不伪造 ready', () => {
    const conflicting = sources({ crossSections: [crossSection(41), crossSection(42)] })
    expect(collectGenerations(conflicting)).toEqual([41, 42])
    const snapshot = buildSnapshotRef({
      revision: 1, symbols: ['A', 'B', 'C'], window: { start: '2026-11-02', end: '2026-12-01' }, sources: conflicting,
    })
    expect(snapshot.status).toBe('stale')
    expect(snapshot.generation).toBe(41)
  })

  it('对象集合变化会改变 snapshot_id', () => {
    const window = { start: '2026-11-02', end: '2026-12-01' }
    const first = buildSnapshotRef({ revision: 1, symbols: ['A', 'B', 'C'], window, sources: sources() })
    const second = buildSnapshotRef({ revision: 1, symbols: ['A', 'B', 'D'], window, sources: sources() })
    expect(first.snapshot_id).not.toBe(second.snapshot_id)
  })
})

describe('DISS-T02 页面与 AI 同候选', () => {
  it('同一查询重复构建得到一致的候选顺序与依据', () => {
    const query = parseCandidateQuery('宽基')
    const first = buildCandidateResponse(query, sources())
    const second = buildCandidateResponse(query, sources())
    expect(second.query_id).toBe(first.query_id)
    expect(second.candidates.map(candidateKey)).toEqual(first.candidates.map(candidateKey))
    expect(second.candidates.map(item => item.match_reasons)).toEqual(first.candidates.map(item => item.match_reasons))
  })

  it('查询 id 只由解析器版本与原文决定', () => {
    expect(parseCandidateQuery('沪深300').query_id).toBe(parseCandidateQuery('沪深300').query_id)
    expect(parseCandidateQuery('沪深300').query_id).not.toBe(parseCandidateQuery('中证500').query_id)
  })
})

describe('市场范围', () => {
  it('限定市场后不返回其它市场的候选', () => {
    const response = buildCandidateResponse(parseCandidateQuery('港股'), sources({ marketScope: ['HK'] }))
    expect(response.candidates.every(item => item.market === 'HK')).toBe(true)
    expect(response.candidates.map(item => item.symbol)).toContain('HSTECH.HK')
  })

  it('跨市场候选可观察但不做同口径排名', () => {
    const response = buildCandidateResponse(parseCandidateQuery('恒生科技'), sources())
    expect(response.candidates[0].market).toBe('HK')
    expect(response.candidates[0].period_return_pct).toBeNull()
  })
})

describe('DISS-T15 可见文案', () => {
  it('领域对象的对外字段不含内部技术名', () => {
    const response = buildCandidateResponse(parseCandidateQuery('宽基'), sources())
    const serialised = JSON.stringify(response)
    expect(serialised).not.toContain('dataset')
    expect(serialised).not.toContain('action_id')
    expect(serialised).not.toContain('allowlist')
  })
})

describe('架构复核修正', () => {
  it('目录行自身的 latest_date 会被采用，不因横截面缺失就判成缺日线', () => {
    const catalogOnly: ResearchEntity[] = [
      { symbol: '399006.SZ', name: '创业板指', market: 'CN', asset_type: 'index', category: '宽基', latest_date: '2026-12-05' },
    ]
    const response = buildCandidateResponse(parseCandidateQuery('创业板指'), {
      catalog: catalogOnly, coverage: null, crossSections: [], marketScope: ['CN'],
    })
    expect(response.candidates[0].latest_daily_date).toBe('2026-12-05')
    expect(response.candidates[0].data_gaps).not.toContain('缺少日线')
    expect(response.candidates[0].coverage_status).not.toBe('missing')
  })

  it('名称与目录完全一致时升级为 name 精确条件，query_id 不变', () => {
    const query = parseCandidateQuery('沪深300')
    const response = buildCandidateResponse(query, sources())
    expect(response.query.query_id).toBe(query.query_id)
    expect(response.query.conditions[0]).toMatchObject({ field: 'name', operator: 'eq' })
    expect(response.candidates[0].match_reasons.join('')).toContain('名称精确匹配')
  })

  it('常看解析成 common_only 条件并参与匹配与排序', () => {
    const query = parseCandidateQuery('常看指数')
    expect(query.conditions[0]).toMatchObject({ field: 'common_only', value: true, support_status: 'supported' })

    const marked: ResearchEntity[] = [
      { symbol: '000300.SH', name: '沪深300', market: 'CN', asset_type: 'index', category: '宽基' },
      { symbol: '399006.SZ', name: '创业板指', market: 'CN', asset_type: 'index', category: '宽基' },
    ]
    const response = buildCandidateResponse(query, {
      catalog: marked, coverage: COVERAGE, crossSections: [crossSection()], marketScope: ['CN'],
      commonSymbols: new Set(['000300.SH']),
    })
    expect(response.candidates.map(item => item.symbol)).toEqual(['000300.SH'])
    expect(response.candidates[0].is_common).toBe(true)
  })

  it('显式排序按所选字段，且保持稳定', () => {
    const base = buildCandidateResponse(parseCandidateQuery('宽基'), sources()).candidates
    const byReturn = sortCandidates(base, 'return')
    const returns = byReturn.map(item => item.period_return_pct ?? Number.NEGATIVE_INFINITY)
    expect(returns).toEqual([...returns].sort((a, b) => b - a))
    expect(sortCandidates(base, 'match').map(candidateKey)).toEqual(base.map(candidateKey))
  })

  it('规模字段缺失时为 null，不编造数值', () => {
    const response = buildCandidateResponse(parseCandidateQuery('沪深300'), sources())
    expect(response.candidates[0].scale).toBeNull()
  })
})

describe('架构第三轮：有效窗口', () => {
  it('同日窗口夹到后端最小 30 天，并记录调整说明', () => {
    const window = resolveEffectiveWindow('2026-12-01', '2026-12-01', '2026-12-10')
    expect(window.days).toBe(30)
    expect(window.start).toBe('2026-11-10')
    expect(window.end).toBe('2026-12-10')
    expect(window.adjusted).toBe(true)
    expect(window.note).toContain('最小 30 天')
  })

  it('超长窗口夹到后端最大 2000 天，不保留虚假的原始结束日', () => {
    const window = resolveEffectiveWindow('2020-01-01', '2026-12-10', '2026-12-10')
    expect(window.days).toBe(2000)
    expect(window.end).toBe('2026-12-10')
    expect(window.adjusted).toBe(true)
    expect(window.note).toContain('最大 2000 天')
  })

  it('历史结束日按后端今日锚点形成有效窗口，并在快照中保留说明', () => {
    const window = resolveEffectiveWindow('2026-01-01', '2026-03-01', '2026-12-10')
    expect(window.end).toBe('2026-12-10')
    expect(window.start).not.toBe('2026-01-01')
    expect(window.note).toContain('今日结束日期')

    const snapshot = buildSnapshotRef({
      revision: 1,
      symbols: ['A', 'B', 'C'],
      window: { start: window.start, end: window.end },
      window_note: window.note,
      sources: sources(),
    })
    expect(snapshot.requested_window).toEqual({ start: window.start, end: window.end })
    expect(snapshot.window_note).toContain('今日结束日期')
  })
})

describe('架构第二轮修正', () => {
  it('多个受支持条件按交集匹配，不是任一命中', () => {
    const response = buildCandidateResponse(parseCandidateQuery('沪深300 中证500'), sources())
    expect(response.candidates).toHaveLength(0)
  })

  it('交集命中时仍然返回对象', () => {
    const response = buildCandidateResponse(parseCandidateQuery('沪深300 宽基'), sources())
    expect(response.candidates.map(item => item.symbol)).toEqual(['000300.SH'])
  })

  it('默认排序依次看匹配质量、常看、数据完整度', () => {
    const rows: IndexCandidate[] = [
      { ...candidate('A'), match_score: 10, is_common: false, coverage_status: 'ready' },
      { ...candidate('B'), match_score: 10, is_common: true, coverage_status: 'missing' },
      { ...candidate('C'), match_score: 10, is_common: false, coverage_status: 'missing' },
      { ...candidate('D'), match_score: 90, is_common: false, coverage_status: 'missing' },
    ]
    expect(sortCandidates(rows, 'match').map(item => item.symbol)).toEqual(['D', 'B', 'A', 'C'])
  })

  it('规模缺失时标记为暂无数据而不是普通空值', () => {
    const response = buildCandidateResponse(parseCandidateQuery('沪深300'), sources())
    expect(response.candidates[0].scale).toBeNull()
    expect(response.candidates[0].data_gaps).toContain('成分覆盖未知')
  })
})
