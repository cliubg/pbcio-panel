const FIELDS = [
  ['raw_record_count', '原始披露'],
  ['missing_unit_nav_rows', '未披露单位净值'],
  ['unregistered_fund_shares', '目录未匹配'],
  ['ambiguous_fund_shares', '份额待核实'],
  ['resolved_fund_level_conflicts', '已按份额核对'],
  ['missing_disclosed_share_nav', '份额净值缺失'],
  ['conflicting_nav_shares', '同日净值冲突'],
  ['invalid_nav_rows', '净值格式异常'],
] as const

export function FundNavReceipt({ metadata }: { metadata: unknown }) {
  if (!metadata || typeof metadata !== 'object' || !('raw_record_count' in metadata)) return null
  const counts = metadata as Record<string, unknown>
  return <dl aria-label="净值披露核对" className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-secondary">
    {FIELDS.map(([field, label]) => {
      const count = counts[field]
      return typeof count === 'number' && (count > 0 || field === 'raw_record_count')
        ? <div className="flex items-baseline gap-2" key={field}><dt>{label}</dt><dd className="tabular-nums">{count.toLocaleString('zh-CN')}</dd></div>
        : null
    })}
  </dl>
}
