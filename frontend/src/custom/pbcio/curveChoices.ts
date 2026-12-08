import type { ResearchRow } from '@/lib/pbcioTypes'

export function formatCurveTerm(years: number) {
  if (!Number.isFinite(years) || years <= 0) return '—'
  const months = Math.round(years * 24) / 2
  if (years < 1 && months > 0 && Math.abs(years * 12 - months) < 1e-6) return months + ' 个月'
  return Number(years.toFixed(4)) + ' 年'
}

export const canonicalCurve = (symbol: string) => symbol === 'CDB.CN' ? 'CFETS_CDB.CN' : symbol
export function curveCompiler(symbol: string, rows: ResearchRow[]) {
  return String(rows.find(row => row.symbol === symbol)?.source || (symbol.startsWith('CFETS_') ? 'chinamoney' : symbol === 'UST.US' ? 'treasury' : 'chinabond'))
}
export function isCurve(row: ResearchRow) {
  return row.type === 'yield' && ['chinabond', 'chinamoney', 'treasury'].includes(String(row.source)) && !/浮动|点差/.test(String(row.name))
}
export function curveFamily(symbol: string, rows: ResearchRow[]) {
  const row = rows.find(item => item.symbol === symbol)
  return row ? String(row.name).replace(/[（(](?:AAA|AA|A|BBB)[+-]?[）)]/g, '') : symbol.replace(/_(AAA|AA_PLUS|AA)\.CN$/, '')
}
