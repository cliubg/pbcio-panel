const FIELDS = [
  ['raw_record_count', '原始披露'],
  ['missing_unit_nav_rows', '未披露单位净值'],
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
  if (!metadata || typeof metadata !== 'object' || !('raw_record_count' in metadata)) return null
  const counts = metadata as Record<string, unknown>
  const yields = counts.observation_kind === 'fund_yield_date'
  const notices = typeof counts.first_notice_date === 'string'
  return <dl aria-label={notices ? '基金公告核对' : yields ? '收益披露核对' : '净值披露核对'} className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-secondary">
    {notices && <div className="flex items-baseline gap-2"><dt>公告送出日</dt><dd>{String(counts.first_notice_date)} 至 {String(counts.last_notice_date)}</dd></div>}
    {(notices ? NOTICE_FIELDS : yields ? YIELD_FIELDS : FIELDS).map(([field, label]) => {
      const count = counts[field]
      return typeof count === 'number' && (count > 0 || field === 'raw_record_count')
        ? <div className="flex items-baseline gap-2" key={field}><dt>{label}</dt><dd className="tabular-nums">{count.toLocaleString('zh-CN')}</dd></div>
        : null
    })}
  </dl>
}
