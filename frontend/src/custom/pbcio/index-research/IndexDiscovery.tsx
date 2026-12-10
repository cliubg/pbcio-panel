import { useEffect, useMemo, useRef, useState } from 'react'
import { useQueries, useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { Button, Notice, initialDates, openPageAssistant, useAssistantAvailability, usePageContext, useSelection } from '../ui'
import { CandidateQueryPanel } from './CandidateQueryPanel'
import { ResearchSetPanel } from './ResearchSetPanel'
import {
  MAX_SET_SIZE,
  MIN_SET_SIZE,
  ResearchSetRepository,
  buildCandidateResponse,
  buildSnapshotRef,
  candidateKey,
  createResearchSet,
  parseCandidateQuery,
  resolveEffectiveWindow,
  type CandidateSort,
  type IndexCandidate,
  type ResearchSet,
} from './domain'

const repository = new ResearchSetRepository()

function signatureOf(value: {
  queryId: string
  markets: string[]
  start: string
  end: string
  keys: string[]
}): string {
  return [value.queryId, value.markets.join(','), value.start, value.end, value.keys.join('|')].join('#')
}

/**
 * 指数发现模块：页面搜索、页面 AI 共用同一 CandidateQuery、候选列表、
 * 研究集与页面级 SnapshotRef。无模型时整条链路仍可用。
 */
export function IndexDiscovery() {
  const { params, update } = useSelection()
  const rawText = params.get('q') || ''
  const market = (params.get('market') || 'CN') as 'CN' | 'HK' | 'US'
  const defaults = initialDates()
  const start = params.get('start') || defaults.start
  const end = params.get('end') || defaults.end
  // 页面选择、快照引用和 cross-section 请求共用同一有效窗口。
  const effectiveWindow = useMemo(
    () => resolveEffectiveWindow(start, end, defaults.end),
    [start, end, defaults.end],
  )
  const windowDays = effectiveWindow.days
  const windowNote = effectiveWindow.note

  const [draft, setDraft] = useState<IndexCandidate[]>([])
  const [title, setTitle] = useState('')
  const [set, setSet] = useState<ResearchSet | null>(null)
  const [revision, setRevision] = useState(0)
  const [refreshNonce, setRefreshNonce] = useState(0)
  const [sort, setSort] = useState<CandidateSort>('match')
  const firstSignature = useRef<string | null>(null)

  const assistant = useAssistantAvailability()
  const assistantReady = assistant.data?.configured === true

  const query = useMemo(() => parseCandidateQuery(rawText), [rawText])
  const category = query.conditions.find(item => item.field === 'category')
  const categoryValue = category ? String(category.value) : ''
  const marketScope = query.market_scope.length ? query.market_scope : [market]

  const hasQuery = !!rawText.trim()
  // 后端 q 是单个子串过滤：只传最有区分度的那一个条件，
  // 其余条件留在本地逐条匹配，避免多词原句被后端提前过滤成 0。
  const supported = query.conditions.filter(item => item.support_status === 'supported')
  const catalogQ = String(
    supported.find(item => item.field === 'symbol')?.value
    ?? supported.find(item => item.field === 'name')?.value
    ?? supported.find(item => item.field === 'keyword')?.value
    ?? '',
  )
  const commonOnly = supported.some(item => item.field === 'common_only' && item.value === true)

  const catalog = useQuery({
    queryKey: ['pbcio', 'index-research', 'catalog', market, catalogQ, categoryValue, commonOnly],
    queryFn: () => api.pbcioCatalog({
      asset_type: 'index', market, q: catalogQ,
      // 没有分类条件时不预设「宽基」，否则按名称找非宽基指数会被漏掉。
      category: category ? categoryValue : '',
      common_only: commonOnly ? 1 : 0,
      limit: 60, offset: 0,
    }),
    enabled: hasQuery,
    staleTime: 60_000,
  })

  const commonCatalog = useQuery({
    queryKey: ['pbcio', 'index-research', 'common', market],
    queryFn: () => api.pbcioCatalog({ asset_type: 'index', market, common_only: 1, limit: 100, offset: 0 }),
    enabled: hasQuery,
    staleTime: 300_000,
  })

  const coverage = useQuery({
    queryKey: ['pbcio', 'index-coverage'],
    queryFn: api.pbcioIndexCoverage,
    staleTime: 300_000,
  })

  // 目录查全类时，横截面也按目录实际返回的分类逐个取，
  // 避免「目录是全类、横截面却只查宽基」这种口径不一致。
  const crossCategories = useMemo(() => {
    if (categoryValue) return [categoryValue]
    const found = new Set(
      (catalog.data?.items ?? []).map(item => String(item.category || '')).filter(Boolean),
    )
    return Array.from(found).slice(0, 3)
  }, [categoryValue, catalog.data])

  const crossQueries = useQueries({
    queries: crossCategories.map(item => ({
      queryKey: ['pbcio', 'index-research', 'cross-section', market, item, windowDays, refreshNonce] as const,
      queryFn: () => api.pbcioIndexCrossSection(market, item, windowDays, 20, 0),
      enabled: hasQuery && !!item,
      staleTime: 60_000,
    })),
  })
  const crossSections = {
    data: crossQueries.flatMap(query => (query.data ? [query.data] : [])),
    isLoading: crossQueries.some(query => query.isLoading),
    isFetching: crossQueries.some(query => query.isFetching),
    error: crossQueries.find(query => query.error)?.error,
  }

  const sources = useMemo(() => ({
    catalog: catalog.data?.items ?? [],
    coverage: coverage.data ?? null,
    crossSections: crossSections.data,
    marketScope: marketScope as Array<'CN' | 'HK' | 'US'>,
    commonSymbols: new Set((commonCatalog.data?.items ?? []).map(item => String(item.symbol))),
  }), [catalog.data, coverage.data, crossSections.data, commonCatalog.data, marketScope])

  const response = useMemo(
    () => (hasQuery && catalog.data ? buildCandidateResponse(query, sources) : null),
    [hasQuery, catalog.data, query, sources],
  )

  const selectedKeys = useMemo(() => new Set(draft.map(candidateKey)), [draft])
  const draftKeys = draft.map(candidateKey)

  const signature = signatureOf({
    queryId: query.query_id,
    markets: marketScope,
    start,
    end,
    keys: draftKeys,
  })

  // 条件、区间、市场范围或选择对象变化时递增 revision。
  useEffect(() => {
    if (firstSignature.current === null) {
      firstSignature.current = signature
      return
    }
    if (firstSignature.current === signature) return
    firstSignature.current = signature
    setRevision(value => value + 1)
  }, [signature])

  // 刷新后恢复同一研究集。
  useEffect(() => {
    const stored = repository.load()
    if (stored.length) {
      const latest = stored[stored.length - 1]
      setSet(latest)
      setDraft(latest.objects)
      setTitle(latest.title)
      setRevision(latest.revision)
      firstSignature.current = null
    }
  }, [])

  const snapshot = useMemo(() => {
    if (draft.length < MIN_SET_SIZE) return undefined
    return buildSnapshotRef({
      revision,
      symbols: draft.map(item => item.symbol),
      window: { start: effectiveWindow.start, end: effectiveWindow.end },
      window_note: windowNote,
      sources,
    })
  }, [draft, revision, effectiveWindow, windowNote, sources])

  const setStatus: ResearchSet['status'] = draft.length < MIN_SET_SIZE
    ? 'draft'
    : snapshot?.status === 'stale'
      ? 'stale'
      : snapshot?.status === 'partial'
        ? 'partial'
        : 'ready'

  // 对象、条件、区间、市场范围或快照变化都要写回，
  // 只同步 revision 会让刷新先恢复旧对象与旧快照。
  const syncSignature = JSON.stringify({
    revision,
    keys: draftKeys,
    status: setStatus,
    snapshotId: snapshot?.snapshot_id ?? '',
  })

  useEffect(() => {
    if (!set) return
    const current = JSON.stringify({
      revision: set.revision,
      keys: set.objects.map(candidateKey),
      status: set.status,
      snapshotId: set.snapshot?.snapshot_id ?? '',
    })
    if (current === syncSignature) return
    const nextSnapshot = draft.length < MIN_SET_SIZE
      ? undefined
      : snapshot ?? set.snapshot
    setSet(repository.save({
      ...set,
      revision,
      objects: draft,
      status: setStatus,
      snapshot: nextSnapshot,
    }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [syncSignature])

  const toggle = (candidate: IndexCandidate) => {
    const key = candidateKey(candidate)
    setDraft(previous => {
      if (previous.some(item => candidateKey(item) === key)) {
        return previous.filter(item => candidateKey(item) !== key)
      }
      if (previous.length >= MAX_SET_SIZE) return previous
      return [...previous, candidate]
    })
  }

  const createSet = () => {
    if (draft.length < MIN_SET_SIZE || draft.length > MAX_SET_SIZE) return
    const next = createResearchSet(draft, title, revision)
    const saved = repository.save({ ...next, snapshot })
    setSet(saved)
    setTitle(saved.title)
  }

  const refreshSnapshot = () => {
    setRefreshNonce(value => value + 1)
    setRevision(value => value + 1)
  }

  const summary = useMemo(() => {
    if (!response) return []
    const lines: string[] = []
    lines.push(response.candidates.length
      ? `当前条件返回 ${response.candidates.length} 个候选指数。`
      : '当前条件没有匹配的指数。')
    if (response.rejected_conditions.length) {
      lines.push(`有 ${response.rejected_conditions.length} 个说法首版暂不支持：${response.rejected_conditions.map(item => item.source_phrase).join('、')}。`)
    }
    if (draft.length) {
      lines.push(`已选 ${draft.length} 个：${draft.map(item => `${item.name}（${item.symbol}）`).join('、')}。`)
    }
    if (snapshot) {
      lines.push(`页面快照状态为 ${snapshot.status === 'stale' ? '需要刷新' : snapshot.status === 'ready' ? '可比较' : '部分数据'}，数据截止 ${snapshot.as_of || '未知'}。`)
    }
    if (response.candidates.some(item => item.data_gaps.length)) {
      lines.push('候选存在数据缺口，已逐项列出，未用 0 值或中性分补齐。')
    }
    return lines
  }, [response, draft, snapshot])

  usePageContext({
    page: '资产研究 / 指数研究 / 找指数',
    page_id: 'asset.index.detail',
    domain: '资产研究',
    asset_type: 'index',
    symbols: draft.map(item => item.symbol),
    start_date: effectiveWindow.start || undefined,
    end_date: effectiveWindow.end || undefined,
    dataset: 'index_catalog',
    generation: snapshot?.generation,
    action_ids: [],
    filters: {
      query_id: query.query_id,
      research_set_id: set?.research_set_id || '',
      research_set_revision: revision,
      snapshot_id: snapshot?.snapshot_id || '',
      selected_symbols: draft.map(item => item.symbol).join(','),
      market_scope: marketScope.join(','),
      candidate_summary: summary.join(' '),
      ui_state: catalog.isLoading ? 'loading' : catalog.error ? 'error' : response?.candidates.length ? 'ready' : 'empty',
    },
  }, hasQuery, 4)

  const questions = [
    '当前这些候选指数在同区间的表现和波动有什么差别？',
    '这些候选的数据覆盖和缺口分别是什么？',
    '当前研究集的快照是否可以直接比较，缺什么？',
  ]

  return (
    <div className="space-y-4">
      <CandidateQueryPanel
        response={response}
        loading={catalog.isLoading}
        error={catalog.error}
        selectedKeys={selectedKeys}
        onToggle={toggle}
        rawText={rawText}
        onRawTextChange={value => update({ q: value, offset: '', symbol: '' })}
        sort={sort}
        onSortChange={setSort}
        window={{ start: effectiveWindow.start, end: effectiveWindow.end }}
        windowNote={windowNote}
      />

      <ResearchSetPanel
        draft={draft}
        set={set}
        snapshot={snapshot}
        windowNote={windowNote}
        title={title}
        onTitleChange={setTitle}
        onCreate={createSet}
        onRemove={candidate => setDraft(previous => previous.filter(item => candidateKey(item) !== candidateKey(candidate)))}
        onRefresh={refreshSnapshot}
        creating={false}
        refreshing={crossSections.isFetching}
      />

      <section className="space-y-3 rounded-card border border-border bg-surface p-4" aria-label="页面 AI">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-medium text-foreground">页面 AI</h2>
          <span className="text-xs text-secondary">
            {assistantReady ? '基于当前候选与研究集提问' : '配置模型后可直接运行下方快捷问题'}
          </span>
        </div>
        {!!summary.length && (
          <ul className="space-y-1 text-sm text-secondary">
            {summary.map(line => <li key={line}>{line}</li>)}
          </ul>
        )}
        <div className="grid gap-2">
          {questions.map(question => (
            <Button
              key={question}
              disabled={!assistantReady}
              title={assistantReady ? undefined : '配置模型后方可发送'}
              onClick={() => assistantReady && openPageAssistant(question)}
            >
              {question}
            </Button>
          ))}
        </div>
        {!assistantReady && (
          <a className="text-sm text-accent underline" href="/settings?tab=ai">去设置页配置</a>
        )}
        <Notice error={coverage.error || crossSections.error} loading={coverage.isLoading || crossSections.isLoading} />
      </section>
    </div>
  )
}
