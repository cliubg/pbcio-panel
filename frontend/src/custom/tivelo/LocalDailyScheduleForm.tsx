import { useState, type FormEvent } from 'react'
import { useMutation } from '@tanstack/react-query'
import { api } from '@/lib/api'
import type { LocalDailyScheduleRecord, LocalDailyScheduleRequest } from '@/lib/engineJobTypes'
import { SnapshotSymbols } from './SnapshotForm'
import { Button, ErrorNotice, inputClass } from './ui'

export function LocalDailyScheduleForm({ onSaved, onCancel }: {
  onSaved: (schedule: LocalDailyScheduleRecord) => void
  onCancel: () => void
}) {
  const [name, setName] = useState('')
  const [symbols, setSymbols] = useState<Record<string, string>>({})
  const [days, setDays] = useState('180')
  const [selectionError, setSelectionError] = useState('')
  const create = useMutation({
    mutationFn: (request: LocalDailyScheduleRequest) => api.createLocalDailySchedule(request),
    onSuccess: onSaved,
  })

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const codes = Object.keys(symbols).sort()
    if (!codes.length) {
      setSelectionError('请搜索并添加至少一只股票。')
      return
    }
    create.mutate({ schedule_key: name.trim(), symbols: codes, window_days: Number(days) })
  }

  return <form onSubmit={save} aria-label="创建日K快照计划" className="w-full max-w-3xl space-y-3 p-3 sm:px-4">
    <header className="border-b border-border pb-2.5">
      <h2 className="text-[16px] font-semibold">创建日K快照计划</h2>
      <p className="mt-1 text-sm text-secondary">启用后随本地日K归档生成滚动快照，供回测使用。</p>
    </header>
    <fieldset disabled={create.isPending} className="min-w-0 space-y-3">
      <label className="block text-sm font-medium">
        <span className="mb-1.5 block">计划名称</span>
        <input className={inputClass} value={name} onChange={event => setName(event.target.value)} required maxLength={80} />
      </label>
      <SnapshotSymbols selected={symbols} setSelected={setSymbols} error={selectionError}
        onEdit={() => { setSelectionError(''); create.reset() }} />
      <label className="block text-sm font-medium">
        <span className="mb-1.5 block">快照窗口（自然日）</span>
        <input className={inputClass} type="number" value={days} onChange={event => setDays(event.target.value)}
          required min={1} max={3660} />
      </label>
    </fieldset>
    {create.error && <ErrorNotice error={create.error} />}
    <div className="flex justify-end gap-2 border-t border-border pt-2.5">
      <Button variant="quiet" disabled={create.isPending} onClick={onCancel}>取消</Button>
      <Button variant="primary" type="submit" disabled={create.isPending || !name.trim()}>保存为暂停计划</Button>
    </div>
  </form>
}
