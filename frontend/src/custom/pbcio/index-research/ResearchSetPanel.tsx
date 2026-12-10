import { Button, Notice, inputClass } from '../ui'
import { MAX_SET_SIZE, MIN_SET_SIZE, canCreateResearchSet, candidateKey, type IndexCandidate, type ResearchSet, type SnapshotRef } from './domain'

const SNAPSHOT_STATUS: Record<string, string> = {
  ready: '可比较', partial: '部分数据', stale: '需要刷新',
}
const SET_STATUS: Record<string, string> = {
  draft: '草稿', ready: '可建立', partial: '部分数据', stale: '需要刷新',
}

function EvidenceDetails({ snapshot, windowNote }: { snapshot?: SnapshotRef; windowNote?: string }) {
  if (!snapshot) return null
  return (
    <details className="mt-3 rounded-md border border-border bg-base/40 p-3 text-xs text-secondary">
      <summary className="cursor-pointer text-sm font-medium text-accent">来源与证据</summary>
      <dl className="mt-2 grid gap-1 sm:grid-cols-2">
        <div>快照：{snapshot.snapshot_id}</div>
        <div>数据版本：{snapshot.generation}</div>
        <div>请求区间：{snapshot.requested_window.start} → {snapshot.requested_window.end}</div>
        {snapshot.window_note || windowNote ? <div>区间说明：{snapshot.window_note || windowNote}</div> : null}
        <div>数据截止：{snapshot.as_of || '—'}</div>
        <div>来源指纹：{snapshot.source_fingerprint}</div>
        <div>证据：{snapshot.evidence.map(item => item.label).join('、')}</div>
      </dl>
    </details>
  )
}

export function ResearchSetPanel({ draft, set, snapshot, windowNote, title, onTitleChange, onCreate, onRemove, onRefresh, creating, refreshing }: {
  draft: IndexCandidate[]
  set: ResearchSet | null
  snapshot?: SnapshotRef
  windowNote?: string
  title: string
  onTitleChange: (value: string) => void
  onCreate: () => void
  onRemove: (candidate: IndexCandidate) => void
  onRefresh: () => void
  creating: boolean
  refreshing: boolean
}) {
  const canCreate = canCreateResearchSet(draft.length)

  return (
    <section className="space-y-3 rounded-card border border-border bg-surface p-4" aria-label="研究集">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-medium text-foreground">研究集</h2>
        <span className="text-xs text-secondary">
          已选 {draft.length} / {MAX_SET_SIZE} 个{draft.length > 0 && draft.length < MIN_SET_SIZE ? `，再选 ${MIN_SET_SIZE - draft.length} 个可建立` : ''}
        </span>
      </div>

      {!draft.length && <Notice empty="从候选里勾选指数，选满 3 个即可建立研究集。" />}

      {!!draft.length && (
        <ul className="flex flex-wrap gap-2" aria-label="已选指数">
          {draft.map(candidate => (
            <li key={candidateKey(candidate)} className="flex items-center gap-2 rounded-full border border-border bg-elevated px-3 py-1 text-xs">
              <span className="text-foreground">{candidate.name}</span>
              <span className="font-mono text-[10px] text-muted">{candidate.symbol}</span>
              <button
                type="button"
                className="text-secondary hover:text-foreground"
                aria-label={`移除 ${candidate.name}`}
                onClick={() => onRemove(candidate)}
              >
                移除
              </button>
            </li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-end gap-2">
        <label className="text-sm">
          <span className="mr-2 text-secondary">标题</span>
          <input
            className={inputClass}
            value={title}
            placeholder="研究集标题"
            onChange={event => onTitleChange(event.target.value)}
          />
        </label>
        <Button disabled={!canCreate || creating} onClick={onCreate}>
          {creating ? '建立中…' : '建立研究集'}
        </Button>
        <Button disabled={!snapshot || refreshing} onClick={onRefresh}>
          {refreshing ? '刷新中…' : '刷新快照'}
        </Button>
      </div>

      {!canCreate && draft.length > 0 && (
        <p className="text-xs text-secondary">当前只保存草稿。选满 {MIN_SET_SIZE} 个、最多 {MAX_SET_SIZE} 个后才能建立研究集。</p>
      )}

      {set && (
        <div className="rounded-md border border-border p-3 text-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-foreground">{set.title}</span>
            <span className="text-xs text-secondary">
              {SET_STATUS[set.status]} · 第 {set.revision} 版 · {set.objects.length} 个对象
            </span>
          </div>
          <ul className="mt-2 flex flex-wrap gap-2 text-xs">
            {set.objects.map(candidate => (
              <li key={candidateKey(candidate)} className="rounded border border-border px-2 py-1">
                {candidate.name} <span className="font-mono text-muted">{candidate.symbol}</span>
              </li>
            ))}
          </ul>
          <EvidenceDetails snapshot={snapshot ?? (set.objects.length >= MIN_SET_SIZE ? set.snapshot : undefined)} windowNote={windowNote} />
          {set.objects.length < MIN_SET_SIZE && (
            <p className="mt-2 text-xs text-secondary">当前对象集不足 3 个，已清除上一次快照。</p>
          )}
        </div>
      )}

      {!set && snapshot && (
        <div className="rounded-md border border-border p-3 text-sm text-secondary">
          快照状态：{SNAPSHOT_STATUS[snapshot.status]}。建立研究集后会把这份快照一起保存。
          <EvidenceDetails snapshot={snapshot} windowNote={windowNote} />
        </div>
      )}
    </section>
  )
}
