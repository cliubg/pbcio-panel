import type { IndexMonthlyReturns } from '@/lib/pbcioTypes'
import { Metrics, Notice } from '../ui'

const MONTHS = ['1月', '2月', '3月', '4月', '5月', '6月', '7月', '8月', '9月', '10月', '11月', '12月']

function fmt(value: number | null | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(digits)}%` : '—'
}

function signed(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}%`
}

function pointLabel(point?: { year: number; month: number; return_pct: number } | null): string {
  return point ? `${point.year}年${point.month}月 ${signed(point.return_pct)}` : '—'
}

function SeasonalityChart({ data }: {
  data: NonNullable<NonNullable<IndexMonthlyReturns['seasonality']>['months']>
}) {
  const byMonth = new Map(data.map(item => [item.month, item]))
  const months = MONTHS.map((_, index) => byMonth.get(index + 1) ?? {
    month: index + 1, samples: 0, median_return_pct: null, mean_return_pct: null,
    positive_pct: null, best_month: null, worst_month: null,
  })
  const medians = months.flatMap(item =>
    typeof item.median_return_pct === 'number' && Number.isFinite(item.median_return_pct)
      ? [item.median_return_pct]
      : [])
  const maxAbs = Math.max(1, ...medians.map(value => Math.abs(value)))
  const width = 760
  const height = 268
  const left = 38
  const right = 14
  const top = 32
  const barHeight = 112
  const winTop = 174
  const winHeight = 48
  const plotWidth = width - left - right
  const slotWidth = plotWidth / 12
  const barWidth = slotWidth * 0.46
  const zeroY = top + barHeight / 2
  const valueY = (value: number) => zeroY - value / maxAbs * (barHeight / 2)
  return (
    <div className="rounded-lg border border-border bg-base/20 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-medium text-foreground">季节性剖面</h4>
        <span className="text-[10px] text-muted">上：月度收益中位数 · 下：上涨月份占比</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="mt-2 w-full" role="img"
        aria-label="指数月度季节性剖面">
        {[-maxAbs, 0, maxAbs].map(value => (
          <g key={value}>
            <line x1={left} x2={width - right} y1={valueY(value)} y2={valueY(value)}
              className={value === 0 ? 'stroke-muted/70' : 'stroke-border'} strokeDasharray={value === 0 ? undefined : '3 5'} />
            <text x={left - 6} y={valueY(value) + 3} textAnchor="end" className="fill-current text-[9px] text-muted">
              {value.toFixed(1)}%
            </text>
          </g>
        ))}
        <text x={left} y={14} className="fill-current text-[9px] text-muted">收益中位数</text>
        {months.map((item, index) => {
          const center = left + slotWidth * (index + 0.5)
          const value = item.median_return_pct
          const hasValue = typeof value === 'number' && Number.isFinite(value)
          const y = hasValue ? valueY(value) : zeroY
          const barY = hasValue && value >= 0 ? y : zeroY
          const barHeightValue = hasValue ? Math.max(2, Math.abs(zeroY - y)) : 0
          const color = hasValue && value >= 0 ? '#16a34a' : '#dc2626'
          const win = item.positive_pct
          const winHeightValue = typeof win === 'number' && Number.isFinite(win) ? win / 100 * winHeight : 0
          return <g key={item.month}>
            <rect x={center - barWidth / 2} y={barY} width={barWidth} height={barHeightValue} rx={3}
              fill={color} opacity={hasValue ? 0.78 : 0.15} />
            {hasValue && <text x={center} y={value >= 0 ? y - 6 : y + 12} textAnchor="middle"
              className="fill-current text-[8px] text-secondary">{signed(value, 1)}</text>}
            {typeof win === 'number' && Number.isFinite(win) && <rect x={center - barWidth / 2}
              y={winTop + winHeight - winHeightValue} width={barWidth}
              height={Math.max(1, winHeightValue)} rx={3} fill="#2563eb" opacity="0.38" />}
            <text x={center} y={height - 28} textAnchor="middle" className="fill-current text-[9px] text-secondary">{MONTHS[index]}</text>
            <text x={center} y={height - 9} textAnchor="middle" className="fill-current text-[8px] text-muted">n={item.samples}</text>
            <title>
              {MONTHS[index]} · {item.samples} 个完整月份 · 中位数 {signed(value)} · 胜率 {fmt(win, 1)} · 最佳 {pointLabel(item.best_month)} · 最差 {pointLabel(item.worst_month)}
            </title>
          </g>
        })}
        <text x={left} y={winTop - 8} className="fill-current text-[9px] text-muted">上涨月份占比</text>
        <line x1={left} x2={width - right} y1={winTop + winHeight / 2} y2={winTop + winHeight / 2}
          className="stroke-border" strokeDasharray="3 5" />
        <line x1={left} x2={width - right} y1={winTop + winHeight} y2={winTop + winHeight} className="stroke-border" />
      </svg>
    </div>
  )
}

export function MonthlySeasonality({ result }: { result?: IndexMonthlyReturns }) {
  const data = result?.seasonality
  if (!data) return null
  if (!data.available) {
    return <section className="rounded-lg border border-border p-3" aria-label="指数月度季节性">
      <h3 className="text-xs font-medium text-foreground">月度季节性</h3>
      <Notice empty={data.reason || '完整月份样本不足，暂不能形成季节性分析'} />
    </section>
  }
  const observed = (data.months ?? []).filter(item =>
    item.samples > 0 && typeof item.median_return_pct === 'number' && Number.isFinite(item.median_return_pct))
  if (!observed.length) {
    return <section className="rounded-lg border border-border p-3" aria-label="指数月度季节性">
      <h3 className="text-xs font-medium text-foreground">月度季节性</h3>
      <Notice empty="没有可用的完整月份样本" />
    </section>
  }
  const strongest = [...observed].sort((left, right) =>
    Number(right.median_return_pct) - Number(left.median_return_pct))[0]
  const weakest = [...observed].sort((left, right) =>
    Number(left.median_return_pct) - Number(right.median_return_pct))[0]
  return (
    <section className="space-y-3 rounded-lg border border-border p-3" aria-label="指数月度季节性">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-xs font-medium text-foreground">月度季节性</h3>
          <p className="mt-1 text-[10px] leading-4 text-secondary">使用全部可用完整月份，观察同月的历史中位收益和上涨月份占比；样本太少时不把单次表现当规律。</p>
        </div>
        <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">
          {data.history_start || '—'} 至 {data.history_end || '—'}
        </span>
      </div>
      <Metrics items={[
        { label: '完整月份', value: `${data.samples ?? 0} 个`, note: `覆盖 ${data.years ?? '—'} 个年份` },
        { label: '最强月中位', value: signed(strongest.median_return_pct), note: `${MONTHS[strongest.month - 1]} · 胜率 ${fmt(strongest.positive_pct, 1)}` },
        { label: '最弱月中位', value: signed(weakest.median_return_pct), note: `${MONTHS[weakest.month - 1]} · 胜率 ${fmt(weakest.positive_pct, 1)}` },
      ]} />
      <SeasonalityChart data={data.months ?? []} />
      <details className="rounded-lg border border-border p-3">
        <summary className="cursor-pointer text-xs font-medium text-foreground">月份明细与样本数</summary>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[680px] text-left text-[10px]">
            <thead className="text-muted">
              <tr>
                <th className="py-1.5">月份</th><th>样本</th><th>中位数</th><th>均值</th><th>上涨占比</th><th>最佳月份</th><th>最差月份</th>
              </tr>
            </thead>
            <tbody>
              {(data.months ?? []).map(item => <tr key={item.month} className="border-t border-border/60">
                <td className="py-1.5 font-medium text-secondary">{MONTHS[item.month - 1]}</td>
                <td>{item.samples}</td>
                <td className={Number(item.median_return_pct) < 0 ? 'text-bear' : 'text-bull'}>{signed(item.median_return_pct)}</td>
                <td className={Number(item.mean_return_pct) < 0 ? 'text-bear' : 'text-bull'}>{signed(item.mean_return_pct)}</td>
                <td>{fmt(item.positive_pct, 1)}</td>
                <td>{pointLabel(item.best_month)}</td>
                <td>{pointLabel(item.worst_month)}</td>
              </tr>)}
            </tbody>
          </table>
        </div>
      </details>
      {data.note && <p className="text-[10px] leading-4 text-muted">{data.note}</p>}
    </section>
  )
}
