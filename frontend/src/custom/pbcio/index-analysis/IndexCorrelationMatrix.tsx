import type { IndexCrossSection } from '@/lib/pbcioTypes'
import { Metrics, Notice } from '../ui'

function corr(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return value.toFixed(2)
}

function pairLabel(pair?: { left: { name: string }; right: { name: string }; correlation: number; samples: number }): string {
  return pair ? `${pair.left.name} × ${pair.right.name}` : '—'
}

function cellStyle(value: number | null | undefined, diagonal: boolean): { backgroundColor?: string; color?: string } {
  if (diagonal) return { backgroundColor: 'hsl(var(--elevated))' }
  if (typeof value !== 'number' || !Number.isFinite(value)) return {}
  const alpha = 0.08 + Math.min(0.46, Math.abs(value) * 0.46)
  return { backgroundColor: value >= 0 ? `rgba(220, 38, 38, ${alpha})` : `rgba(37, 99, 235, ${alpha})` }
}

export function IndexCorrelationMatrix({ data }: { data?: IndexCrossSection['correlation'] }) {
  if (!data || !data.available) {
    return <div className="rounded-lg border border-border p-3">
      <h4 className="text-xs font-medium text-foreground">指数相关性矩阵</h4>
      <Notice empty={data?.reason || '当前批次没有足够的共同收益日形成相关性矩阵'} />
    </div>
  }
  const symbols = data.symbols ?? []
  const matrix = data.matrix ?? []
  if (symbols.length < 2) return null
  return (
    <section className="space-y-3 rounded-lg border border-border p-3" aria-label="指数相关性矩阵">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="text-xs font-medium text-foreground">指数相关性矩阵</h4>
          <p className="mt-1 text-[10px] leading-4 text-secondary">按两者共同已发布交易日的日收益计算相关性；每对使用自己的共同日期，样本不足保留为空。</p>
        </div>
        <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">最少 {data.minimum_observations ?? 20} 个收益日</span>
      </div>
      <Metrics items={[
        { label: '平均两两相关', value: corr(data.average_pairwise), note: '当前批次有效组合' },
        {
          label: '相关性最高',
          value: corr(data.highest_pair?.correlation),
          note: data.highest_pair ? `${pairLabel(data.highest_pair)} · ${data.highest_pair.samples} 日` : '—',
        },
        {
          label: '相关性最低',
          value: corr(data.lowest_pair?.correlation),
          note: data.lowest_pair ? `${pairLabel(data.lowest_pair)} · ${data.lowest_pair.samples} 日` : '—',
        },
      ]} />
      <div className="overflow-x-auto">
        <table className="min-w-max border-separate border-spacing-1" aria-label="指数相关性热力矩阵">
          <thead>
            <tr>
              <th className="sticky left-0 z-10 min-w-28 bg-surface pr-2 text-left text-[9px] font-medium text-muted">指数</th>
              {symbols.map(item => <th key={item.symbol} className="w-14 text-center text-[8px] font-medium text-muted"
                title={`${item.name} · ${item.symbol}`}>{item.symbol.replace(/\..*$/, '')}</th>)}
            </tr>
          </thead>
          <tbody>
            {symbols.map((rowItem, rowIndex) => <tr key={rowItem.symbol}>
              <th className="sticky left-0 z-10 min-w-28 bg-surface pr-2 text-left text-[9px] font-medium text-secondary"
                title={`${rowItem.name} · ${rowItem.symbol}`}>{rowItem.name}</th>
              {symbols.map((columnItem, columnIndex) => {
                const cell = matrix[rowIndex]?.[columnIndex]
                const value = cell?.correlation
                const diagonal = rowIndex === columnIndex
                return <td key={columnItem.symbol} className="p-0">
                  <div className="flex h-8 w-14 items-center justify-center rounded border border-border/40 font-mono text-[9px] font-medium text-foreground"
                    style={cellStyle(value, diagonal)}
                    title={`${rowItem.name} × ${columnItem.name} · 相关系数 ${corr(value)} · 共同收益日 ${cell?.samples ?? '—'}`}>
                    {corr(value)}
                  </div>
                </td>
              })}
            </tr>)}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-[10px] text-muted">
        <span className="inline-flex items-center gap-1"><span className="h-2.5 w-4 rounded-sm bg-[rgba(37,99,235,0.55)]" />负相关</span>
        <span className="inline-flex items-center gap-1"><span className="h-2.5 w-4 rounded-sm bg-elevated" />接近 0</span>
        <span className="inline-flex items-center gap-1"><span className="h-2.5 w-4 rounded-sm bg-[rgba(220,38,38,0.55)]" />正相关</span>
        <span>颜色越深表示绝对值越大</span>
      </div>
      {data.note && <p className="text-[10px] leading-4 text-muted">{data.note}</p>}
    </section>
  )
}
