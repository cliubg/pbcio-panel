import { useState } from 'react'
import { Button, Notice, inputClass } from '../ui'
import {
  candidateSortLabel,
  sortCandidates,
  type CandidateCondition,
  type CandidateResponse,
  type CandidateSort,
  type IndexCandidate,
} from './domain'

const FIELD_LABELS: Record<string, string> = {
  name: '名称', symbol: '代码', market: '市场', category: '分类', common_only: '常看', keyword: '关键词',
}
const OPERATOR_LABELS: Record<string, string> = { eq: '等于', contains: '包含', in: '属于' }
const COVERAGE_LABELS: Record<string, string> = { available: '有', missing: '缺', unknown: '未知' }
const MARKET_LABELS: Record<string, string> = { CN: 'A股', HK: '港股', US: '美股' }
const STATUS_LABELS: Record<string, string> = { ready: '完整', partial: '部分', missing: '缺失' }

function replacePhrase(rawText: string, phrase: string, next: string): string {
  const index = rawText.indexOf(phrase)
  if (index < 0) return next ? `${rawText} ${next}`.trim() : rawText
  const head = rawText.slice(0, index)
  const tail = rawText.slice(index + phrase.length)
  return `${head}${next}${tail}`.replace(/\s+/g, ' ').trim()
}

function removePhrase(rawText: string, phrase: string): string {
  return replacePhrase(rawText, phrase, '').replace(/\s+/g, ' ').trim()
}

function conditionValueLabel(condition: CandidateCondition): string {
  if (condition.support_status === 'unsupported') return condition.source_phrase
  if (condition.field === 'market') return MARKET_LABELS[String(condition.value)] ?? String(condition.value)
  if (condition.field === 'common_only') return condition.value === true ? '常看' : '非常看'
  return String(condition.value)
}

function conditionEditValue(condition: CandidateCondition): string {
  if (condition.support_status === 'unsupported') return String(condition.value)
  if (condition.field === 'market') return MARKET_LABELS[String(condition.value)] ?? String(condition.value)
  if (condition.field === 'common_only') return condition.value === true ? '常看' : '非常看'
  return String(condition.value)
}

export function ConditionChips({ conditions, rawText, onChange }: {
  conditions: CandidateCondition[]
  rawText: string
  onChange: (nextRawText: string) => void
}) {
  const [editing, setEditing] = useState<string | null>(null)
  const [draft, setDraft] = useState('')

  if (!conditions.length) {
    return <p className="text-sm text-secondary">输入名称、代码、市场或分类开始找指数。</p>
  }

  return (
    <ul className="flex flex-wrap gap-2" aria-label="检索条件">
      {conditions.map(condition => {
        const unsupported = condition.support_status === 'unsupported'
        return (
          <li key={condition.condition_id} className="flex items-center gap-1 rounded-full border border-border bg-surface px-2.5 py-1 text-xs">
            <span className="text-secondary">{FIELD_LABELS[condition.field] ?? condition.field}</span>
            <span className="text-muted">{OPERATOR_LABELS[condition.operator] ?? condition.operator}</span>
            <span className={unsupported ? 'text-warning' : 'text-foreground'}>
              {unsupported ? `${condition.source_phrase}（暂不支持）` : conditionValueLabel(condition)}
            </span>
            {editing === condition.condition_id ? (
              <>
                <input
                  aria-label={`修改条件 ${condition.source_phrase}`}
                  className={`${inputClass} h-7 w-28`}
                  value={draft}
                  autoFocus
                  onChange={event => setDraft(event.target.value)}
                  onKeyDown={event => {
                    if (event.key === 'Enter') {
                      onChange(replacePhrase(rawText, condition.source_phrase, draft.trim()))
                      setEditing(null)
                    }
                    if (event.key === 'Escape') setEditing(null)
                  }}
                />
                <button
                  type="button"
                  className="text-accent hover:underline"
                  onClick={() => {
                    onChange(replacePhrase(rawText, condition.source_phrase, draft.trim()))
                    setEditing(null)
                  }}
                >
                  确定
                </button>
              </>
            ) : (
              <button
                type="button"
                className="text-accent hover:underline"
                onClick={() => { setEditing(condition.condition_id); setDraft(conditionEditValue(condition)) }}
              >
                修改
              </button>
            )}
            <button
              type="button"
              className="text-secondary hover:text-foreground"
              aria-label={`删除条件 ${condition.source_phrase}`}
              onClick={() => onChange(removePhrase(rawText, condition.source_phrase))}
            >
              删除
            </button>
          </li>
        )
      })}
    </ul>
  )
}

const SORT_OPTIONS: CandidateSort[] = ['match', 'common', 'return', 'volatility', 'valuation', 'date']

export function CandidateQueryPanel({ response, loading, error, selectedKeys, onToggle, rawText, onRawTextChange, sort, onSortChange, window: requestedWindow, windowNote }: {
  response: CandidateResponse | null
  loading: boolean
  error: unknown
  selectedKeys: Set<string>
  onToggle: (candidate: IndexCandidate) => void
  rawText: string
  onRawTextChange: (next: string) => void
  sort: CandidateSort
  onSortChange: (next: CandidateSort) => void
  window: { start: string; end: string }
  windowNote?: string
}) {
  const candidates = sortCandidates(response?.candidates ?? [], sort)
  const rejected = response?.rejected_conditions ?? []

  return (
    <section className="space-y-3 rounded-card border border-border bg-surface p-4" aria-label="找指数">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-medium text-foreground">找指数</h2>
        <span className="text-xs text-secondary">{candidates.length} 个候选</span>
      </div>

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <label className="text-secondary" htmlFor="idx-discovery-sort">排序</label>
        <select
          id="idx-discovery-sort"
          className={inputClass}
          value={sort}
          onChange={event => onSortChange(event.target.value as CandidateSort)}
        >
          {SORT_OPTIONS.map(option => <option key={option} value={option}>{candidateSortLabel(option)}</option>)}
        </select>
        <span className="text-muted">
          指数规模数据尚未接入 · 按 {candidateSortLabel(sort)} · 区间 {requestedWindow.start} → {requestedWindow.end}
          {windowNote ? ` · ${windowNote}` : ''}
          {candidates[0]?.latest_daily_date ? ` · 日线截止 ${candidates[0].latest_daily_date}` : ''}
          {candidates[0]?.source ? ` · 来源 ${candidates[0].source}` : ''}
        </span>
      </div>

      <ConditionChips conditions={response?.query.conditions ?? []} rawText={rawText} onChange={onRawTextChange} />

      {!!rejected.length && (
        <div className="rounded-md border border-warning/40 bg-warning/5 p-3 text-xs text-warning">
          以下说法首版暂不支持，已原样保留，可删除或改写：{rejected.map(item => item.source_phrase).join('、')}
        </div>
      )}

      <Notice error={error} loading={loading} empty={!loading && !error && !candidates.length ? '没有匹配的指数。可以删除条件或换个说法再试。' : undefined} />

      {!!candidates.length && (
        <div className="pbcio-table-scroll">
          <table className="w-full text-sm" style={{ minWidth: 1040 }}>
            <thead>
              <tr className="text-left text-xs text-secondary">
                <th className="py-1 pr-3">选择</th>
                <th className="py-1 pr-3">名称</th>
                <th className="py-1 pr-3">代码</th>
                <th className="py-1 pr-3">市场</th>
                <th className="py-1 pr-3">分类</th>
                <th className="py-1 pr-3">常看</th>
                <th className="py-1 pr-3">指数规模</th>
                <th className="py-1 pr-3">来源</th>
                <th className="py-1 pr-3">编制方</th>
                <th className="py-1 pr-3">日线截止</th>
                <th className="py-1 pr-3">估值</th>
                <th className="py-1 pr-3">成分</th>
                <th className="py-1 pr-3">数据完整度</th>
                <th className="py-1">匹配依据</th>
              </tr>
            </thead>
            <tbody>
              {candidates.map(candidate => {
                const key = `${candidate.market}:${candidate.symbol}`
                const checked = selectedKeys.has(key)
                return (
                  <tr key={key} className="border-t border-border align-top">
                    <td className="py-2 pr-3">
                      <input
                        type="checkbox"
                        aria-label={`选择 ${candidate.name}`}
                        checked={checked}
                        onChange={() => onToggle(candidate)}
                      />
                    </td>
                    <td className="py-2 pr-3 text-foreground">{candidate.name}</td>
                    <td className="py-2 pr-3 font-mono text-xs">{candidate.symbol}</td>
                    <td className="py-2 pr-3">{MARKET_LABELS[candidate.market] ?? candidate.market}</td>
                    <td className="py-2 pr-3">{candidate.category}</td>
                    <td className="py-2 pr-3">{candidate.is_common ? '是' : '—'}</td>
                    <td className="py-2 pr-3">{candidate.scale == null ? '暂无数据' : String(candidate.scale)}</td>
                    <td className="py-2 pr-3">{candidate.source || '—'}</td>
                    <td className="py-2 pr-3">{candidate.compiler || '—'}</td>
                    <td className="py-2 pr-3">{candidate.latest_daily_date ?? '—'}</td>
                    <td className="py-2 pr-3">{COVERAGE_LABELS[candidate.valuation_coverage]}</td>
                    <td className="py-2 pr-3">{COVERAGE_LABELS[candidate.constituent_coverage]}</td>
                    <td className="py-2 pr-3">{STATUS_LABELS[candidate.coverage_status]}</td>
                    <td className="py-2 text-xs text-secondary">
                      <div>{candidate.match_reasons.join('；') || '按目录列出'}</div>
                      {!!candidate.data_gaps.length && <div className="text-warning">缺口：{candidate.data_gaps.join('、')}</div>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {!!candidates.length && (
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => onRawTextChange('')}>清空条件</Button>
        </div>
      )}
    </section>
  )
}
