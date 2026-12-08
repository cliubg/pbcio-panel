import type { IndexMonthlyReturns } from '@/lib/pbcioTypes'
import { Metrics, Notice } from '../ui'
import { MonthlySeasonality } from './MonthlySeasonality'

const MONTHS = ['1月', '2月', '3月', '4月', '5月', '6月', '7月', '8月', '9月', '10月', '11月', '12月']

function fmt(value: number | null | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(digits)}%` : '—'
}

function signed(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(digits)}%`
}

function monthLabel(value?: { year: number; month: number; return_pct: number }): string {
  if (!value) return '—'
  return `${value.year}年${value.month}月 · ${signed(value.return_pct)}`
}

function cellStyle(value: number, maxAbs: number): { backgroundColor: string } {
  const intensity = 0.18 + Math.min(0.62, Math.abs(value) / Math.max(1, maxAbs) * 0.62)
  return { backgroundColor: `hsl(var(--${value >= 0 ? 'bull' : 'bear'}) / ${intensity.toFixed(2)})` }
}

export function MonthlyReturnHeatmap({ result }: { result?: IndexMonthlyReturns }) {
  if (!result) return null
  if (!result.available) {
    return <section className="rounded-lg border border-border p-3" aria-label="指数月度收益分析">
      <h3 className="text-xs font-medium text-foreground">月度收益热力图</h3>
      <Notice empty={result.reason || '月度收益数据不足'} />
    </section>
  }
  const years = result.years ?? []
  const values = years.flatMap(year => year.months).flatMap(value =>
    typeof value === 'number' && Number.isFinite(value) ? [value] : [])
  const maxAbs = Math.max(0, ...values.map(Math.abs))
  return (
    <div className="space-y-3">
      <section className="space-y-3 rounded-lg border border-border p-3" aria-label="指数月度收益分析">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h3 className="text-xs font-medium text-foreground">月度收益热力图</h3>
            <p className="mt-1 text-[10px] leading-4 text-secondary">按每月最后一个已发布收盘计算；颜色越深表示绝对涨跌幅越大，缺失月份保留为空。</p>
          </div>
          <span className="rounded-full bg-elevated px-2 py-1 text-[10px] text-secondary">截至 {result.as_of || '—'}</span>
        </div>

        <Metrics items={[
          { label: '近三年累计', value: signed(result.total_return_pct), note: `${result.samples ?? 0} 个可计算月份` },
          { label: '上涨月份', value: fmt(result.positive_month_pct, 1), note: '按有连续上月收盘的月份计算' },
          { label: '最好月份', value: signed(result.best_month?.return_pct), note: monthLabel(result.best_month) },
          { label: '最差月份', value: signed(result.worst_month?.return_pct), note: monthLabel(result.worst_month) },
        ]} />

        <div className="overflow-x-auto">
          <table className="min-w-[760px] w-full border-separate border-spacing-1" aria-label="指数月度收益热力图">
            <thead>
              <tr>
                <th className="w-14 text-left text-[10px] font-medium text-muted">年份</th>
                {MONTHS.map(month => <th key={month} className="text-center text-[10px] font-medium text-muted">{month}</th>)}
                <th className="w-16 text-center text-[10px] font-medium text-muted">年度/年内</th>
              </tr>
            </thead>
            <tbody>
              {years.map(year => (
                <tr key={year.year}>
                  <th className="text-left font-mono text-[11px] font-medium text-secondary">{year.year}</th>
                  {year.months.map((value, index) => (
                    <td key={MONTHS[index]} className="p-0">
                      {typeof value === 'number' && Number.isFinite(value) ? (
                        <div
                          title={`${year.year}年${index + 1}月 ${signed(value)}${year.observed_months !== 12 ? ' · 仅已发布月份' : ''}`}
                          style={cellStyle(value, maxAbs)}
                          className={`flex h-8 items-center justify-center rounded border border-border/40 font-mono text-[9px] font-medium ${value > 0 ? 'text-bull' : value < 0 ? 'text-bear' : 'text-muted'}`}>
                          {signed(value, 1)}
                        </div>
                      ) : <div className="flex h-8 items-center justify-center rounded border border-border/30 bg-elevated/20 text-[9px] text-muted">—</div>}
                    </td>
                  ))}
                  <td className={`text-center font-mono text-[10px] font-medium ${typeof year.annual_return_pct !== 'number' || year.annual_return_pct === 0 ? 'text-muted' : year.annual_return_pct < 0 ? 'text-bear' : 'text-bull'}`}>
                    {signed(year.annual_return_pct)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-[10px] text-muted">
          <span className="inline-flex items-center gap-1"><span className="h-2.5 w-4 rounded-sm" style={{ backgroundColor: 'hsl(var(--bull) / 0.55)' }} />上涨</span>
          <span className="inline-flex items-center gap-1"><span className="h-2.5 w-4 rounded-sm" style={{ backgroundColor: 'hsl(var(--bear) / 0.55)' }} />下跌</span>
          <span>缺少连续上月收盘的月份不计算、不前值填充</span>
        </div>
        {result.note && <p className="text-[10px] leading-4 text-muted">{result.note}</p>}
      </section>
      <MonthlySeasonality result={result} />
    </div>
  )
}
