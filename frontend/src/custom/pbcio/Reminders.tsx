import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { ResearchRow } from '@/lib/pbcioTypes'
import { Button, inputClass, Notice, Records, actionError } from './ui'

export function PriceReminderForm({ symbol }: { symbol: string }) {
  const [level, setLevel] = useState('')
  const [direction, setDirection] = useState('gte')
  const save = useMutation({ mutationFn: () => api.pbcioSaveReminder({ symbol, level: Number(level), direction }), onError: actionError })
  return <details className="rounded-lg border border-border p-3"><summary className="cursor-pointer text-sm font-medium">设置日线价格提醒</summary><div className="mt-3 flex flex-wrap items-center gap-3">
    <label className="text-sm">收盘价 <select className={inputClass} value={direction} onChange={event => setDirection(event.target.value)}><option value="gte">达到或高于</option><option value="lte">达到或低于</option></select></label>
    <input aria-label="日线提醒价位" type="number" min={0} step="any" className={inputClass} placeholder="按当前原币与价格口径" value={level} onChange={event => setLevel(event.target.value)} />
    <Button disabled={save.isPending || Number(level) <= 0} onClick={() => save.mutate()}>保存价格提醒</Button>
    <Link to="/research/tracking?tab=monitor" className="text-sm text-accent underline">在监控中心查看 ↗</Link>
    {save.isSuccess && <span role="status" className="text-xs text-secondary">已保存，从下一条实际日线更新开始检查。</span>}
  </div></details>
}

export function DailyReminders() {
  const query = useQuery({ queryKey: ['pbcio', 'reminders'], queryFn: api.pbcioReminders, refetchInterval: 15000 })
  const qc = useQueryClient()
  const [selected, setSelected] = useState<ResearchRow | null>(null)
  const save = useMutation({ mutationFn: () => api.pbcioSaveReminder({ ...selected, reminder_id: selected?.id, enabled: !selected?.enabled }), onSuccess: () => { setSelected(null); void qc.invalidateQueries({ queryKey: QK.pbcioRoot }) }, onError: actionError })
  return <section className="space-y-3 rounded-lg border border-border p-4"><h2 className="font-medium">研究资产日线提醒</h2>
    <p className="text-xs text-secondary">按已发布日线收盘检查，采用创建时的币种和价格口径。同一提醒、同一交易日只记一次。原行情监控规则在下方。</p>
    <Notice error={query.error} loading={query.isLoading} />
    <Records rows={(query.data?.reminders ?? []).map(row => ({ ...row, condition: row.direction === 'gte' ? '达到或高于' : '达到或低于', enabled_label: row.enabled ? '已启用' : '已暂停' }))} columns={[['symbol', '标的'], ['condition', '收盘条件'], ['level', '价格'], ['currency', '币种'], ['enabled_label', '状态']]} onSelect={setSelected} />
    {selected && <Button disabled={save.isPending} onClick={() => save.mutate()}>{selected.enabled ? '暂停此提醒' : '按当前价基重新启用此提醒'}</Button>}
    {query.data?.health?.status === 'failed' && <Notice empty={'最近检查失败 ' + String(query.data.health.error) + '，请核数据源和更新任务。'} />}
    <h3 className="text-sm font-medium">触发记录</h3><Records rows={[...(query.data?.events ?? [])].reverse()} columns={[['date', '实际交易日'], ['symbol', '标的'], ['close', '收盘'], ['level', '提醒价'], ['quote_source', '行情来源'], ['message', '结果']]} />
  </section>
}
