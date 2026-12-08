import type { ResearchRow } from '@/lib/pbcioTypes'
import { Link } from 'react-router-dom'
import { PagedRecords, Records } from './ui'

const FIELDS = [
  ['raw_record_count', '原始披露'],
  ['missing_unit_nav_rows', '未披露单位净值'],
  ['fund_level_companion_nav_rows', '同公告已有份额净值的基金层记录'],
  ['money_market_without_unit_nav_rows', '货币基金披露记录'],
  ['unresolved_unit_nav_rows', '单位净值待核记录'],
  ['unregistered_fund_shares', '目录未匹配'],
  ['ambiguous_fund_shares', '份额待核实'],
  ['verified_nav_registrations', '登记已核验'],
  ['linked_nav_channels', '场内外共用净值'],
  ['unverified_nav_channels', '渠道登记待核'],
  ['resolved_fund_level_conflicts', '已按份额核对'],
  ['missing_disclosed_share_nav', '份额净值缺失'],
  ['conflicting_nav_shares', '同日净值冲突'],
  ['invalid_nav_rows', '净值格式异常'],
] as const

const YIELD_FIELDS = [
  ['raw_record_count', '原始披露'],
  ['missing_yield_fields', '未披露收益'],
  ['unregistered_fund_shares', '目录未匹配'],
  ['ambiguous_fund_shares', '份额待核实'],
  ['conflicting_yield_shares', '同日收益冲突'],
  ['invalid_yield_shares', '收益格式或口径异常'],
  ['converted_income_rows', '每百份或每百万份已换算'],
  ['shared_code_class_rows', '同码份额已分别发布'],
  ['unverified_yield_share', '披露份额待核'],
] as const

const NOTICE_FIELDS = [
  ['raw_record_count', '源方公告数'],
  ['unmatched_product_codes', '待核基金主代码数'],
] as const

export function FundNavReceipt({ metadata }: { metadata: unknown }) {
  if (!metadata || typeof metadata !== 'object') return null
  const counts = metadata as Record<string, unknown>
  const reference = counts.fund_directory_refresh as {status?: string; catalog_date?: string; rows?: number; job_id?: string} | undefined
  const directory = reference && <p className="text-xs text-secondary">
    扶摇公募目录 {reference.status === 'refreshed' ? '已刷新' : reference.status === 'reused' ? '已沿用归档' : '待刷新'}
    {reference.catalog_date && ' · 北京时间 ' + reference.catalog_date}
    {typeof reference.rows === 'number' && ' · ' + reference.rows.toLocaleString('zh-CN') + ' 个目录记录'}
    {reference.job_id && <Link className="ml-2 text-accent underline" to={'/research/tasks?job=' + encodeURIComponent(reference.job_id)}>目录更新回执</Link>}
  </p>
  if (typeof counts.valuation_plan_start === 'string') {
    const dayCount = (field: string) => Array.isArray(counts[field]) ? counts[field].length : 0
    return <section aria-label="估值日核对计划" className="space-y-1 text-xs text-secondary">
      <p>估值日 {counts.valuation_plan_start} 至 {String(counts.valuation_plan_end)}</p>
      <p>沿用已发布日期 {dayCount('valuation_dates_published')} 日 · 沿用无原始披露回执 {dayCount('valuation_dates_no_disclosures')} 日 · 本轮待核 {dayCount('valuation_dates_queued')} 日</p>
      {directory}
    </section>
  }
  if (typeof counts.manager_products_without_summary === 'number' && counts.manager_products_without_summary > 0) {
    const pending = Array.isArray(counts.failed_symbols) ? counts.failed_symbols as ResearchRow[] : []
    return <details className="space-y-2">
      <summary className="cursor-pointer text-xs text-secondary">有经理变更但缺历史概要（{counts.manager_products_without_summary} 只）</summary>
      <Records rows={pending} columns={[['symbol', '基金代码'], ['message', '下一步']]} />
    </details>
  }
  if (!('raw_record_count' in counts)) return directory || null
  const yields = counts.observation_kind === 'fund_yield_date'
  const notices = typeof counts.first_notice_date === 'string'
  const unlinked = Array.isArray(counts.unlinked_fund_notices) ? counts.unlinked_fund_notices as ResearchRow[] : []
  const pendingShares = Array.isArray(counts.failed_symbols) ? counts.failed_symbols as ResearchRow[] : []
  return <>{directory}<dl aria-label={notices ? '基金公告核对' : yields ? '收益披露核对' : '净值披露核对'} className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-secondary">
    {notices && <div className="flex items-baseline gap-2"><dt>公告送出日</dt><dd>{String(counts.first_notice_date)} 至 {String(counts.last_notice_date)}</dd></div>}
    {(notices ? NOTICE_FIELDS : yields ? YIELD_FIELDS : FIELDS).map(([field, label]) => {
      const count = counts[field]
      return typeof count === 'number' && (count > 0 || field === 'raw_record_count')
        ? <div className="flex items-baseline gap-2" key={field}><dt>{label}</dt><dd className="tabular-nums">{count.toLocaleString('zh-CN')}</dd></div>
        : null
    })}
  </dl>{counts.money_market_disclosure_check === 'unavailable' && <p className="text-xs text-secondary">
    货币基金披露筛选暂不可用，未确认的单位净值仍待核。
  </p>}{notices && unlinked.length > 0 && <details className="space-y-2">
    <summary className="cursor-pointer text-xs text-secondary">查看待匹配公告（{unlinked.length} 份）</summary>
    <Records rows={unlinked} columns={[['source_product_code', '基金主代码'], ['announcement_date', '公告送出日'], ['title', '名称'], ['source_url', '原文']]} />
  </details>}{!notices && pendingShares.length > 0 && <details className="space-y-2">
    <summary className="cursor-pointer text-xs text-secondary">查看待核份额（{pendingShares.length} 项）</summary>
    <PagedRecords title="待核份额"
      rows={pendingShares} columns={[['symbol', '基金份额代码'], ['message', '待核原因']]} />
  </details>}</>
}
