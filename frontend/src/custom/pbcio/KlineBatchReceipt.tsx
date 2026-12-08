import { Records } from './ui'

type MissingBar = { symbol: string; message?: string }

export function KlineBatchReceipt({ metadata, showDetails = false }: { metadata: unknown; showDetails?: boolean }) {
  const receipt = metadata as {
    requested_symbols?: number
    returned_symbols?: number
    upstream_requests?: number
    latest_trade_dates?: Partial<Record<'US' | 'HK', string>>
    failed_symbols?: MissingBar[]
  } | undefined
  if (typeof receipt?.upstream_requests !== 'number' ||
      typeof receipt.requested_symbols !== 'number' || typeof receipt.returned_symbols !== 'number') return null
  const missing = receipt.failed_symbols ?? []
  const dates = [
    receipt.latest_trade_dates?.US && '美股至 ' + receipt.latest_trade_dates.US,
    receipt.latest_trade_dates?.HK && '港股至 ' + receipt.latest_trade_dates.HK,
  ].filter(Boolean)
  return <div className="space-y-2 text-xs text-secondary" aria-label="日线同步回执">
    <p>来源返回 {receipt.returned_symbols} / {receipt.requested_symbols} 个标的 · 查询 {receipt.upstream_requests} 批</p>
    {dates.length > 0 && <p>{dates.join(' · ')}</p>}
    {showDetails && missing.length > 0 && <Records
      rows={missing.map(row => ({ ...row, message: row.message || '该来源暂未提供日线' }))}
      columns={[['symbol', '未返回的标的'], ['message', '原因']]}
    />}
  </div>
}
