import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { Button, inputClass, Metrics, Notice, PagedRecords, Records, ResearchHeader, actionError, displayValue, useSelection } from './ui'
import { DATASET_LABELS, STATUS_LABELS, SyncForm } from './SourceManagement'
import { FundNavReceipt } from './FundNavReceipt'
import { KlineBatchReceipt } from './KlineBatchReceipt'
export { Sources } from './SourceManagement'

export function Coverage() {
  const query = useQuery({ queryKey: QK.pbcioCoverage, queryFn: api.pbcioCoverage, refetchInterval: 15000 })
  return <>
    <ResearchHeader title="数据覆盖" path="数据管理 / 数据覆盖" context={{ page_id: 'data.coverage', action_ids: [], domain: '数据管理', dataset: 'coverage' }} />
    <div className="pbcio-body space-y-5">
      <Notice error={query.error} loading={query.isLoading} empty={!query.isLoading && !query.data?.datasets.length ? '尚无研究数据发布。原行情数据仍由在用数据页维护。' : undefined} />
      <p className="text-xs text-secondary">日期含义随数据内容变化。比如股指期货有合约上市日和行情交易日。更新时点用于核对本机最近一次发布，单标的历史详见相应研究页。</p>
      <Records rows={query.data?.datasets.map(row => ({
        ...row,
        dataset: DATASET_LABELS[row.dataset] || row.dataset,
        date_range: [...new Set([row.record_first_date ?? row.first_date, row.record_last_date ?? row.last_date].filter(Boolean))].join(' 至 '),
      })) ?? []}
        columns={[['dataset', '数据内容'], ['source', '来源'], ['symbols', '标的数'], ['rows', '已存记录数'], ['date_role', '日期含义'], ['date_range', '日期范围'], ['updated_at', '最近发布']]} />
      <a href="/data" className="text-sm text-accent underline">原 A 股行情、ETF 和指数数据详情</a>
      <details className="rounded-lg border border-border p-4">
        <summary className="cursor-pointer text-sm">高级同步设置</summary>
        <div className="pt-4"><SyncForm /></div>
      </details>
    </div>
  </>
}

export function Tasks() {
  const { params, update } = useSelection()
  const selectedId = params.get('job') || ''
  const [chosenPlan, setChosenPlan] = useState('')
  const planId = chosenPlan || params.get('plan') || ''
  const [minutes, setMinutes] = useState<number | null>(null)
  const [childOffset, setChildOffset] = useState(0)
  const qc = useQueryClient()
  const query = useQuery({ queryKey: QK.pbcioJobs, queryFn: api.pbcioJobs, refetchInterval: 5000 })
  const sources = useQuery({ queryKey: QK.pbcioSources, queryFn: api.pbcioSources })
  const detail = useQuery({ queryKey: QK.pbcioJob(selectedId), queryFn: () => api.pbcioJob(selectedId), enabled: !!selectedId, refetchInterval: 5000 })
  const retry = useMutation({ mutationFn: api.pbcioRetry, onSuccess: result => { update({ job: result.job.id }); void qc.invalidateQueries({ queryKey: QK.pbcioJobs }) }, onError: actionError })
  const schedule = useMutation({ mutationFn: api.pbcioSchedules, onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioSources }), onError: actionError })
  const selectedPlan = sources.data?.schedules.find(item => item.id === planId)
  const plannedMinutes = minutes ?? Number(selectedPlan?.interval_minutes || 60)
  return <>
    <ResearchHeader title="更新任务" path="数据管理 / 更新任务" context={{ page_id: 'data.tasks', action_ids: [], domain: '数据管理', dataset: 'jobs', filters: { job_id: selectedId, plan_id: planId } }} />
    <div className="pbcio-body space-y-5">
      <Notice error={query.error} loading={query.isLoading} />
      {detail.data && <section className="space-y-3 rounded-lg border border-border p-4"><h2 className="font-medium">任务执行详情</h2><p className="text-xs text-secondary">编号 <code className="break-all">{selectedId}</code></p><Metrics items={[{ label: '实际状态', value: STATUS_LABELS[detail.data.job.status] || detail.data.job.status }, { label: '接收记录', value: displayValue(detail.data.job.result?.rows_received), note: '以真实回执为准' }, { label: '执行尝试', value: String(detail.data.job.attempts) + ' 次' }]} /><Notice error={detail.data.job.error} />{typeof detail.data.job.result?.reason === 'string' && <p className="text-xs text-secondary">{detail.data.job.result.reason}</p>}{detail.data.job.request.source === 'csrc_eid' && <FundNavReceipt metadata={detail.data.job.result?.metadata} />}{detail.data.job.request.source === 'tickflow_free' && <KlineBatchReceipt metadata={detail.data.job.result?.metadata} showDetails />}{detail.data.job.child_progress && <><p className="text-sm">本批共 {detail.data.job.child_progress.total} 个子任务，仍有 {detail.data.job.child_progress.active} 个在执行或等待。</p><Records rows={Object.entries(detail.data.job.child_progress.states).map(([status, count]) => ({ status: STATUS_LABELS[status] || status, count }))} columns={[["status", "实际状态"], ["count", "任务数"]]} /><div className="max-h-80 overflow-auto">{detail.data.job.child_jobs?.slice(childOffset, childOffset + 20).map(row => <div key={String(row.id)} className="flex flex-wrap gap-3 border-b border-border py-2 text-xs"><Link className="text-accent underline" to={'/research/tasks?job=' + String(row.id)} onClick={() => setChildOffset(0)}>{String(row.id)}</Link><span>{STATUS_LABELS[String(row.status)] || String(row.status)}</span><span>{String(row.error || '')}</span></div>)}</div><div className="flex gap-2"><Button disabled={!childOffset} onClick={() => setChildOffset(Math.max(0, childOffset - 20))}>前一批</Button><Button disabled={childOffset + 20 >= (detail.data.job.child_jobs?.length || 0)} onClick={() => setChildOffset(childOffset + 20)}>后一批</Button></div></>}<details><summary className="cursor-pointer text-sm">实际取数参数与完整回执</summary><Records rows={Object.entries({ request: detail.data.job.request, result: detail.data.job.result, attempts: detail.data.job.attempts, error: detail.data.job.error }).map(([field, value]) => ({ field, value }))} columns={[['field', '项目'], ['value', '实际回执']]} /></details><Button disabled={retry.isPending || !['failed', 'partial', 'cancelled'].includes(detail.data.job.status)} onClick={() => retry.mutate(selectedId)}>重试此失败或部分完成任务</Button></section>}
      <PagedRecords title="最近更新任务" rows={(query.data?.jobs ?? []).map(row => ({
        ...row, source: row.request.source, source_name: sources.data?.sources.find(source => source.name === row.request.source)?.display_name || row.request.source, dataset: DATASET_LABELS[row.request.dataset] || row.request.dataset,
        symbols: row.request.params.symbol ?? (Array.isArray(row.request.params.symbols) ? row.request.params.symbols.join('、') : ''),
        status: STATUS_LABELS[row.status] || row.status, label: (DATASET_LABELS[row.request.dataset] || row.request.dataset) + (row.request.params.symbol ? ' · ' + row.request.params.symbol : row.request.params.symbols_count ? ' · ' + row.request.params.symbols_count + ' 个标的' : ' · 范围任务'),
      }))} columns={[['label', '任务与范围'], ['source_name', '来源'], ['status', '状态'], ['finished_at', '结束时点'], ['error', '实际错误']]}
        onSelect={row => update({ job: String(row.id) })} />
      <PagedRecords title="自动更新计划" rows={(sources.data?.schedules ?? []).map(row => {
        const request = row.request as { source: string; dataset: string; params: Record<string, unknown> }
        return { ...row, label: row.label || row.name || row.id, source_name: sources.data?.sources.find(item => item.name === request.source)?.display_name || request.source, dataset_label: DATASET_LABELS[request.dataset] || request.dataset }
      })} columns={[['label', '计划与范围'], ['source_name', '采集来源'], ['dataset_label', '内容'], ['enabled', '启用'], ['interval_minutes', '间隔（分钟）']]}
        onSelect={row => { setChosenPlan(String(row.id)); setMinutes(Number(row.interval_minutes || 60)) }} />
      {selectedPlan && <div className="flex flex-wrap items-center gap-3 rounded-lg border border-border p-3"><span className="text-sm">{String(selectedPlan.label || selectedPlan.name || selectedPlan.id)}</span><label className="text-sm">间隔 <input type="number" min={5} className={inputClass + ' w-24'} value={plannedMinutes} onChange={event => setMinutes(Number(event.target.value))} /> 分钟</label><Button disabled={schedule.isPending || plannedMinutes < 5} onClick={() => schedule.mutate((sources.data?.schedules ?? []).map(item => item.id === planId ? { ...item, interval_minutes: plannedMinutes } : item))}>保存间隔</Button><Button disabled={schedule.isPending} onClick={() => schedule.mutate((sources.data?.schedules ?? []).map(item => item.id === planId ? { ...item, enabled: !item.enabled } : item))}>{selectedPlan.enabled ? '暂停此计划' : '启用此计划'}</Button></div>}
      <SyncForm />
    </div>
  </>
}
