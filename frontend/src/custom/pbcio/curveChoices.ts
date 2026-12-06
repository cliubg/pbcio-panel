import type { ResearchRow } from '@/lib/pbcioTypes'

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
