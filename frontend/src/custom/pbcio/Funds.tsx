import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { ResearchRow } from '@/lib/pbcioTypes'
import { Button, CatalogEntries, CatalogLayout, ComparisonChart, DateRange, Metrics, actionError, inputClass, initialDates, LineChart, Notice, Records, ResearchHeader, Tabs, displayValue, formatNumber, signedNumber, useSelection } from './ui'

const PROFILE_FIELDS: readonly (readonly [string, string])[] = [
  ['name', '基金名称'], ['symbol', '份额代码'], ['fund_type', '投资类型'], ['invest_type', '投资风格'],
  ['management', '基金管理人'], ['custodian', '基金托管人'], ['inception_date', '成立日'], ['operation_type', '运作类型'],
  ['benchmark', '业绩比较基准'], ['m_fee', '管理费（%）'], ['c_fee', '托管费（%）'],
  ['fund_market', '登记市场（E场内/O场外）'], ['status', '源报存续状态'], ['source', '来源'],
]

const DATASETS: Record<string, string> = { profile: 'fund_profiles', nav: 'fund_nav', managers: 'fund_managers', dividends: 'fund_dividends', holdings: 'fund_holdings', assets: 'fund_assets', filings: 'fund_filings' }

export function Funds() {
  const { params, update } = useSelection()
  const defaults = initialDates()
  const q = params.get('q') || ''
  const category = params.get('category') || ''
  const operation = params.get('operation') || ''
  const investment = params.get('investment') || ''
  const investType = params.get('invest_type') || ''
  const symbol = params.get('symbol') || ''
  const start = params.get('start') || defaults.start
  const end = params.get('end') || defaults.end
  const view = params.get('view') || 'profile'
  const benchmark = params.get('benchmark') || '000300.SH'
  const offset = Number(params.get('offset') || 0)
  const query = { q, asset_type: 'fund', category, operation, investment, invest_type: investType, market: 'CN', offset, limit: 40 }
  const catalog = useQuery({ queryKey: QK.pbcioCatalog(query), queryFn: () => api.pbcioCatalog(query) })
  const qc = useQueryClient()
  const selectedQuery = { symbol }
  const identityQuery = { q: symbol, asset_type: 'fund', limit: 5 }
  const identity = useQuery({ queryKey: QK.pbcioCatalog(identityQuery), queryFn: () => api.pbcioCatalog(identityQuery), enabled: !!symbol })
  const peerQuery = { q: symbol.split('.')[0], asset_type: 'fund', limit: 20 }
  const sameCode = useQuery({ queryKey: QK.pbcioCatalog(peerQuery), queryFn: () => api.pbcioCatalog(peerQuery), enabled: !!symbol })
  const profile = useQuery({ queryKey: QK.pbcioObservations('fund_profiles', selectedQuery), queryFn: () => api.pbcioObservations('fund_profiles', selectedQuery), enabled: !!symbol })
  const managers = useQuery({ queryKey: QK.pbcioObservations('fund_managers', selectedQuery), queryFn: () => api.pbcioObservations('fund_managers', selectedQuery), enabled: !!symbol })
  const classification = useQuery({ queryKey: QK.pbcioObservations('fund_classifications', selectedQuery), queryFn: () => api.pbcioObservations('fund_classifications', selectedQuery), enabled: !!symbol })
  const latest = profile.data?.rows.at(-1)
  const known = identity.data?.items.find(item => item.symbol === symbol) || catalog.data?.items.find(item => item.symbol === symbol)
  const fineClass = classification.data?.rows.at(-1)
  const registeredType = String(fineClass?.category || known?.category || latest?.fund_type || '')
  const moneyMarket = registeredType.includes('货币')
  const navQuery = { symbol, start_date: start, end_date: end }
  const nav = useQuery({ queryKey: QK.pbcioObservations('fund_nav', navQuery), queryFn: () => api.pbcioObservations('fund_nav', navQuery), enabled: !!symbol && view === 'nav', refetchInterval: 60000 })
  const earnings = useQuery({ queryKey: QK.pbcioObservations('fund_money_yield', navQuery), queryFn: () => api.pbcioObservations('fund_money_yield', navQuery),
    enabled: !!symbol && view === 'nav' && (moneyMarket || !registeredType || registeredType === '待分类'), refetchInterval: 60000 })
  const yields = earnings.data?.rows ?? []
  const shareClasses = new Map(yields.filter(row => row.source_share_class).map(row =>
    [String(row.source_share_class), String(row.source_share_name || row.source_share_class)]))
  const requestedShare = params.get('share_class') || ''
  const shareClass = shareClasses.has(requestedShare) ? requestedShare : shareClasses.size === 1 ? [...shareClasses.keys()][0] : ''
  const earningsRows = shareClasses.size ? yields.filter(row => row.source_share_class === shareClass) : yields
  const convertedIncome = earningsRows.some(row => row.source_income_shares === 100 || row.source_income_shares === 1000000)
  const incomeHeading = convertedIncome ? '折算每万份已实现收益' : '每万份已实现收益'
  const showEarnings = moneyMarket || yields.length > 0
  const chooseNavSource = view === 'nav' && !showEarnings && Boolean(nav.data?.reason && !nav.data.source)
  const compareNav = !showEarnings || Boolean(nav.data?.rows.length)
  const performance = useQuery({ queryKey: ['pbcio', 'fundPerformance', symbol, benchmark, start, end], queryFn: () => api.pbcioFundPerformance(symbol, benchmark, start, end), enabled: !!symbol && view === 'nav' && compareNav })
  const dividends = useQuery({ queryKey: QK.pbcioObservations('fund_dividends', selectedQuery), queryFn: () => api.pbcioObservations('fund_dividends', selectedQuery), enabled: !!symbol && view === 'dividends' })
  const extraDataset = view === 'nav' && showEarnings ? 'fund_money_yield' : DATASETS[view] || 'fund_profiles'
  const extraQuery = { symbol, ...(view === 'filings' ? { start_date: start, end_date: end } : {}) }
  const extra = useQuery({ queryKey: QK.pbcioObservations(extraDataset, extraQuery), queryFn: () => api.pbcioObservations(extraDataset, extraQuery), enabled: !!symbol && ['holdings', 'assets', 'filings'].includes(view), refetchInterval: 15000 })
  const navSource = showEarnings ? earnings.data?.source || 'csrc_eid' : nav.data?.source || ''
  const sync = useMutation({
    mutationFn: () => api.pbcioSync(['holdings', 'assets', 'filings'].includes(view) ? extra.data?.source || 'eastmoney' : view === 'nav' ? navSource || 'tushare' : view === 'managers' ? managers.data?.source || 'tushare' : profile.data?.source || 'tushare', extraDataset, {
      symbol,
      ...(['nav', 'dividends', 'filings'].includes(view) ? { start_date: start, end_date: end } : {}),
      ...(view === 'holdings' && holdingPeriod ? { period_end: holdingPeriod } : {}),
      ...(view === 'filings' && extra.data?.source !== 'csrc_eid' ? { category: 'manager' } : {}),
    }, 0),
    onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioRoot }), onError: actionError,
  })
  const syncJob = useQuery({ queryKey: ['pbcio', 'fundSync', sync.data?.job?.id], queryFn: () => api.pbcioJob(sync.data!.job!.id), enabled: !!sync.data?.job?.id,
    refetchInterval: query => ['queued', 'running'].includes(query.state.data?.job.status || 'queued') ? 3000 : false })
  useEffect(() => {
    if (['succeeded', 'partial'].includes(syncJob.data?.job.status || '')) void qc.invalidateQueries({ queryKey: QK.pbcioRoot })
  }, [syncJob.data?.job.id, syncJob.data?.job.status, qc])
  const currentManagers = (managers.data?.rows ?? []).filter(row => row.appointment_state === 'current')
  const historicalManagers = (managers.data?.rows ?? []).filter(row => row.appointment_state === 'historical')
    .sort((a, b) => String(b.begin_date ?? '').localeCompare(String(a.begin_date ?? '')))
  const otherManagers = (managers.data?.rows ?? []).filter(row => row.appointment_state === 'unverified' || row.appointment_state === 'upcoming')
  const managerNames = Array.isArray(managers.data?.summary.current_managers)
    ? managers.data.summary.current_managers.join('、') : [...new Set(currentManagers.map(row => String(row.manager_name ?? row.name ?? '')))].join('、')
  const managerColumns = [['name', '基金经理'], ['begin_date', '任职日'], ['end_date', '离任日'], ['announcement_date', '公告日'], ['source_url', '来源']] as const
  const managerDates = {
    begin_date: (row: ResearchRow) => <span className="whitespace-nowrap">{row.appointment_start_status === 'unverified' ? '待核实' : displayValue(row.begin_date)}</span>,
    end_date: (row: ResearchRow) => <span className="whitespace-nowrap">{displayValue(row.end_date)}</span>,
    announcement_date: (row: ResearchRow) => <span className="whitespace-nowrap">{displayValue(row.announcement_date)}</span>,
  }
  const reportedOperation = ['ETF', 'LOF', '开放式', '封闭式', '契约型开放式', '契约型封闭式'].includes(String(latest?.operation_type)) ? latest?.operation_type : undefined
  const fields = [
    { label: fineClass || known?.classification_status === 'detailed_published' ? '细分类' : '登记类别',
      value: fineClass?.category ?? known?.category },
    ...PROFILE_FIELDS.map(([key, label]) => ({
      label,
      value: key === 'operation_type' ? known ? known.operation_type : reportedOperation
        : key === 'invest_type' && latest?.classification_basis === 'wind_investment_type_secondary' ? known?.invest_type
        : latest?.[key] ?? known?.[key],
    })),
  ]
  const navRows: ResearchRow[] = (nav.data?.rows ?? []).map(row => ({ ...row, value: row.unit_nav ?? row.net_asset_value ?? row.nav ?? row.value }))
  const linkedNav = navRows.filter(row => !!row.nav_canonical_symbol).at(-1)
  const navEvidence = linkedNav?.nav_registration_evidence as ResearchRow | undefined
  const navEvidenceUrl = String(navEvidence?.evidence_url ?? '')
  const holdingPeriods = [...new Set((extra.data?.rows ?? []).map(row => String(row.period_end || '')).filter(Boolean))].sort().reverse()
  const holdingPeriod = params.get('report_period') || holdingPeriods[0] || ''
  const holdingRows = (extra.data?.rows ?? []).filter(row => String(row.period_end || '') === holdingPeriod)
  const holdingSummary = ((extra.data?.summary.by_period || {}) as Record<string, ResearchRow>)[holdingPeriod] || {}
  return <>
    <ResearchHeader title="公募基金" path={'资产研究 / 公募基金' + (symbol ? ' / ' + symbol : '')} context={{
      page_id: 'asset.fund.research', action_ids: [],
      domain: '资产研究', asset_type: 'fund', market: 'CN', symbol, start_date: start, end_date: end,
      dataset: extraDataset,
      report_period: view === 'holdings' ? holdingPeriod : '',
      filters: { category, operation, investment, invest_type: investType, view, period_end: view === 'holdings' ? holdingPeriod : '', benchmark_symbol: benchmark, manager_as_of: defaults.end, source: ['holdings', 'assets', 'filings'].includes(view) ? extra.data?.source || 'eastmoney' : view === 'nav' ? navSource : view === 'managers' ? managers.data?.source || '' : profile.data?.source || 'tushare',
        ...(view === 'nav' && shareClass ? { source_share_class: shareClass } : {}) },
    }} />
    <div className="pbcio-body space-y-5">
      <div className="pbcio-controls">
        <input aria-label="搜索公募基金或经理" className={inputClass} placeholder="基金代码、名称、经理或管理公司" value={q} onChange={event => update({ q: event.target.value, offset: '' })} />
        <label className="text-sm">分类 <select value={category} className={inputClass} onChange={event => update({ category: event.target.value, offset: '', symbol: '' })}>
          <option value="">全部</option>{(catalog.data?.categories ?? ['股票型', '混合型', '债券型', '货币市场型', 'FOF', 'REITs']).map(value => <option key={value}>{value}</option>)}
        </select></label>
        <label className="text-sm">投资方式（源报） <select aria-label="投资方式（源报）" className={inputClass} value={investType} onChange={event => update({ invest_type: event.target.value, offset: '', symbol: '', report_period: '' })}><option value="">全部</option>{(catalog.data?.investment_types ?? []).map(value => <option key={value}>{value}</option>)}</select></label>
        <label className="text-sm">运作类型 <select className={inputClass} value={operation} onChange={event => update({ operation: event.target.value, offset: '', symbol: '' })}><option value="">全部</option><option>ETF</option><option>LOF</option></select></label>
        <label className="text-sm">投资维度 <select className={inputClass} value={investment} onChange={event => update({ investment: event.target.value, offset: '', symbol: '' })}><option value="">全部</option><option>QDII</option></select></label>
      </div>
      <CatalogLayout selected={symbol} onClear={() => update({ symbol: '', view: '' })} catalog={<section className="min-w-0 space-y-3">
          <div className="text-xs text-secondary">已登记 {catalog.data?.total ?? 0} 项档案</div>
          <Notice error={catalog.error} loading={catalog.isLoading} empty={!catalog.isLoading && !catalog.data?.items.length ? '当前筛选没有匹配份额，可调整分类、经理或关键词。' : undefined} />
          {symbol ? <CatalogEntries rows={catalog.data?.items ?? []} symbol={symbol} onSelect={row => update({ symbol: String(row.symbol), report_period: '', share_class: '' })} /> : <div className="pbcio-directory-full"><Records rows={catalog.data?.items ?? []} columns={[['name', '名称'], ['symbol', '份额代码'], ['category', '细分类']]} onSelect={row => update({ symbol: String(row.symbol), report_period: '', share_class: '' })} /></div>}
          <div className="flex gap-2">
            <button type="button" className="text-sm text-accent disabled:opacity-40" disabled={!offset} onClick={() => update({ offset: String(Math.max(0, offset - 40)) })}>上一页</button>
            <button type="button" className="text-sm text-accent disabled:opacity-40" disabled={offset + 40 >= (catalog.data?.total ?? 0)} onClick={() => update({ offset: String(offset + 40) })}>下一页</button>
          </div>
        </section>}>
        <section className="min-w-0 space-y-4">
          {!symbol ? <Notice empty="选择基金份额，查看分类、基金经理、产品档案和净值。" /> : <>
            <h2 className="text-lg font-semibold">{String(latest?.name ?? known?.name ?? symbol)}</h2>
            <div className="text-sm text-secondary">现任基金经理 {managerNames || (managers.data?.reason ? '读取来源待选择' : '任职记录待核实')}</div>
            {managers.data?.reason && <p className="text-xs text-secondary">{managers.data.reason}</p>}
            <Tabs value={view} choices={[['profile', '基金档案'], ['nav', showEarnings ? '净值与收益' : '净值'], ['managers', '基金经理'], ['dividends', '分红'], ['holdings', '披露持仓'], ['assets', '披露规模'], ['filings', '基金公告']]} onChange={value => update({ view: value })} />
            <div className="flex flex-wrap items-center gap-3 text-xs text-secondary">
              <Button disabled={chooseNavSource || sync.isPending || ['queued', 'running'].includes(syncJob.data?.job.status || '')} onClick={() => sync.mutate()}>同步当前资料</Button>
              {chooseNavSource && <Link className="text-accent underline" to={'/research/sources?' + new URLSearchParams({ dataset: 'fund_nav', symbol })}>选择净值来源</Link>}
              {view === 'nav' && nav.data?.source && <Link className="text-accent underline" to={'/research/sources?' + new URLSearchParams({ source: nav.data.source, dataset: 'fund_nav', symbol })}>管理净值来源</Link>}
              {view === 'filings' && <Link className="text-accent underline" to={'/research/sources?' + new URLSearchParams({ source: 'csrc_eid', dataset: 'fund_filings', symbol, start_date: start, end_date: end })}>管理证监会公告来源</Link>}
              {(view === 'profile' || view === 'managers') && <Link className="text-accent underline" to={'/research/sources?' + new URLSearchParams({ source: 'csrc_eid', dataset: extraDataset, symbol })}>从官方概要补资料</Link>}
              {syncJob.data && <span role="status">任务 {syncJob.data.job.status}{syncJob.data.job.error ? ' · ' + syncJob.data.job.error : ''}</span>}
            </div>
            <Notice error={profile.error ?? managers.error} loading={profile.isLoading} />
            {view === 'profile' && latest?.source === 'csrc_eid' && <p className="text-xs text-secondary">
              概要送出日 {displayValue(latest.announcement_date)} · 原文基金类型 {displayValue(latest.fund_type)}
              {typeof latest.source_fund_subtype === 'string' && ' · 原文细分 ' + latest.source_fund_subtype}
              {typeof latest.source_url === 'string' && <> · <a href={latest.source_url} target="_blank" rel="noreferrer" className="text-accent underline">查看原概要</a></>}
            </p>}
            {view === 'profile' && <><dl className="pbcio-profile-grid">{fields.filter(field => !['基金名称', '来源'].includes(field.label)).map(field => <div key={field.label} className={field.label === '业绩比较基准' ? 'pbcio-profile-wide' : ''}><dt>{field.label}</dt><dd>{field.label === '登记市场（E场内/O场外）' ? ({ E: '场内登记（E）', O: '场外登记（O）' } as Record<string, string>)[String(field.value)] || displayValue(field.value) : displayValue(field.value)}</dd></div>)}</dl><p className="text-xs text-secondary">档案来源 {String(profile.data?.source || known?.source || '待发布')}{fineClass?.classification_provider ? ' · 分类来源 ' + String(fineClass.classification_provider) : ''}</p></>}
            {view === 'profile' && (sameCode.data?.items.filter(row => row.symbol !== symbol).length || 0) > 0 && <section className="space-y-2"><h3 className="text-sm font-medium">同码其他登记档案</h3><p className="text-xs text-secondary">按相同六位代码列出档案。只有登记关系已核实的同一份额才共用净值，核验范围在净值页查看。</p><Records rows={sameCode.data?.items.filter(row => row.symbol !== symbol) ?? []} columns={[['name', '名称'], ['symbol', '登记代码'], ['fund_market', '登记市场']]} onSelect={row => update({ symbol: String(row.symbol), report_period: '', share_class: '' })} /></section>}
            {view === 'managers' && <>
              <h3 className="text-sm font-medium">现任经理与任期</h3>
              {!!managers.data?.summary.as_of && <p className="text-xs text-secondary">观察日 {String(managers.data.summary.as_of)}{managers.data.source ? ' · 来源 ' + managers.data.source : ''}</p>}
              {otherManagers.some(row => row.verification_pending_date) && <p className="text-xs text-secondary">部分经理变更尚待核实，原名单暂列在下方。可在基金公告查看变更原文。</p>}
              <Records rows={currentManagers} columns={managerColumns} renderers={managerDates} />
              <ManagerProfiles rows={currentManagers} />
              <details className="space-y-3 rounded-lg border border-border p-3"><summary className="cursor-pointer text-sm font-medium">历任经理与任期（{historicalManagers.length} 条）</summary><Records rows={historicalManagers} columns={managerColumns} renderers={managerDates} /><ManagerProfiles rows={historicalManagers} /></details>
              {otherManagers.length > 0 && <details className="space-y-3 rounded-lg border border-border p-3">
                <summary className="cursor-pointer text-sm font-medium">待核实或未生效的任期（{otherManagers.length} 条）</summary>
                <Records rows={otherManagers} columns={[...managerColumns, ['appointment_state', '任期状态']]}
                  renderers={{ ...managerDates, appointment_state: row => row.appointment_state === 'upcoming' ? '未生效' : '待核实' }} />
              </details>}
            </>}
            {view === 'nav' && <>
              <DateRange start={start} end={end} onChange={update} />
              {showEarnings && <section className="space-y-3 border-b border-border pb-4" aria-label="货币基金收益">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold">货币基金收益</h3>
                  <Link className="text-xs text-accent underline" to={'/research/sources?' + new URLSearchParams({ source: navSource, dataset: 'fund_money_yield', symbol })}>管理收益来源</Link>
                </div>
                {shareClasses.size > 1 && <label className="flex flex-wrap items-center gap-2 text-sm">披露份额
                  <select value={shareClass} className={inputClass} onChange={event => update({ share_class: event.target.value })}>
                    <option value="">选择份额</option>
                    {[...shareClasses].map(([key, name]) => <option key={key} value={key}>{name}</option>)}
                  </select>
                </label>}
                {shareClasses.size === 1 && <p className="text-xs text-secondary">披露份额 {shareClasses.get(shareClass)}</p>}
                <Notice error={earnings.error} loading={earnings.isLoading} empty={!earnings.isLoading && !earningsRows.length
                  ? earnings.data?.reason || (shareClasses.size > 1 ? '请选择要查看收益的披露份额。' : '所选区间暂无已发布收益。') : undefined} />
                {earningsRows.length > 0 && <>
                  <div className="grid min-w-0 gap-4 xl:grid-cols-2">
                    <div className="min-w-0"><h4 className="mb-2 text-xs text-secondary">七日年化收益率</h4>
                      <LineChart rows={earningsRows.filter(row => typeof row.seven_day_annualized_yield === 'number').map(row => ({ ...row, value: Number(row.seven_day_annualized_yield) * 100 }))} scope={symbol + '-annualized-yield'} unit="%" /></div>
                    <div className="min-w-0"><h4 className="mb-2 text-xs text-secondary">{incomeHeading}</h4>
                      <LineChart rows={earningsRows.filter(row => typeof row.income_per_10000 === 'number')} field="income_per_10000" scope={symbol + '-income-per-10000'} unit="披露币种／万份" /></div>
                  </div>
                  <Records rows={earningsRows.slice(-20).reverse()} columns={[
                    ['date', '估值日'], ['income_per_10000', convertedIncome ? '折算每万份收益' : '每万份收益'],
                    ...(convertedIncome ? [['source_income_amount', '原披露收益']] as const : []),
                    ['seven_day_annualized_yield', '七日年化（%）'], ['currency', '币种'], ['source_url', '披露'],
                  ]} renderers={{
                    seven_day_annualized_yield: row => typeof row.seven_day_annualized_yield === 'number' ? (row.seven_day_annualized_yield * 100).toFixed(3) : '—',
                    source_income_amount: row => typeof row.source_income_amount === 'number' && typeof row.source_income_shares === 'number'
                      ? `${row.source_income_amount}／${row.source_income_shares.toLocaleString('zh-CN')}份` : '—',
                    currency: row => String(row.currency || '未披露'),
                    source_url: row => typeof row.source_url === 'string' && /^https?:\/\//.test(row.source_url)
                      ? <a className="text-accent underline" href={row.source_url} target="_blank" rel="noreferrer">基金原披露</a> : '—',
                  }} />
                </>}
              </section>}
              {showEarnings && <h3 className="text-sm font-semibold">基金份额净值</h3>}
              <Notice error={nav.error} loading={nav.isLoading} empty={!nav.isLoading && !navRows.length ? nav.data?.reason || '该份额和区间尚无已发布净值。' : undefined} />
              {linkedNav && <p className="text-xs text-secondary">
                {symbol} 与 {String(linkedNav.nav_canonical_symbol)} 共用已核验的份额净值。当前区间共 {String(nav.data?.summary.nav_registration_dates ?? '—')} 个估值日。
                {/^https?:\/\//.test(navEvidenceUrl) && <a href={navEvidenceUrl} target="_blank" rel="noreferrer" className="ml-1 text-accent underline">登记核验证据</a>}
              </p>}
              {Number(nav.data?.summary.nav_registration_conflicts ?? 0) > 0 && <p role="status" className="text-xs text-secondary">
                {String(nav.data?.summary.nav_registration_conflicts)} 个估值日的登记净值有差异，当前显示原已发布记录。
              </p>}
              {compareNav && <>
              <LineChart rows={navRows} scope={symbol + '-nav'} unit="基金份额净值（按披露币种）" />
              <label className="text-sm">比较参考指数 <select className={inputClass} value={benchmark} onChange={event => update({ benchmark: event.target.value })}><option value="000300.SH">沪深300</option><option value="000905.SH">中证500</option><option value="000852.SH">中证1000</option><option value="000001.SH">上证综指</option></select></label>
              <Notice error={performance.error} loading={performance.isLoading} empty={performance.data?.reason} />
              {performance.data?.fund_summary && <Metrics items={[
                { label: '复权净值区间变化', value: signedNumber(typeof performance.data.fund_summary.change_ratio === 'number' ? performance.data.fund_summary.change_ratio * 100 : null) + '%', note: '来源复权单位净值' },
                { label: '区间最大回撤', value: formatNumber(typeof performance.data.fund_summary.max_drawdown_ratio === 'number' ? performance.data.fund_summary.max_drawdown_ratio * 100 : null) + '%', note: '按共同有效观察日' },
                { label: '参考指数区间变化', value: signedNumber(typeof performance.data.benchmark_summary?.change_ratio === 'number' ? performance.data.benchmark_summary.change_ratio * 100 : null) + '%', note: '参考价格变化，非产品正式业绩基准' },
              ]} />}
              {performance.data && <><ComparisonChart series={performance.data.series} scope={symbol + benchmark + '-comparison'} /><p className="text-xs text-secondary">{performance.data.basis} · 产品正式业绩基准见基金档案。{performance.data.missing_adjusted_nav ? ' 缺复权值 ' + performance.data.missing_adjusted_nav + ' 日。' : ''}</p></>}
              {performance.data?.comparison_note && <p className="text-xs text-secondary">{performance.data.comparison_note}</p>}
              <p className="text-xs text-secondary">累计净值为原始披露字段。此图展示单位净值，收益比较需匹配分红及复权因子。</p>
              {nav.data?.source === 'csrc_eid' && <p className="text-xs text-secondary">披露币种和公告日期为空时保留空值。 <a href="http://eid.csrc.gov.cn/fund/disclose/index.html" target="_blank" rel="noreferrer" className="text-accent underline">查看基金电子披露原站</a></p>}
              <Records rows={navRows.slice(-20).reverse().map(row => ({ ...row, source: row.publication_source || row.source }))} columns={[
                ['date', '净值日'], ['unit_nav', '单位净值'],
                ...((navRows.some(row => row.adj_nav != null) ? [['adj_nav', '复权净值']] : []) as [string, string][]),
                ['accum_nav', '累计净值'], ['announcement_date', '公告日'], ['currency', '币种'], ['source', '来源'],
              ]} />
              </>}
            </>}
            {view === 'dividends' && <><Notice error={dividends.error} loading={dividends.isLoading} />
              <p className="text-xs text-secondary">金额按源披露的每份单位，未报告原币时保留空值，不默认换成人民币。</p>
              <Records rows={[...(dividends.data?.rows ?? [])].sort((a, b) => String(b.ex_date).localeCompare(String(a.ex_date)))} columns={[['announcement_date', '公告日'], ['ex_date', '除息日'], ['cash_per_share', '源每份分红'], ['cash_currency', '原币'], ['distribution_status', '实施进度'], ['pay_date', '派息日']]} /></>}
            {['holdings', 'assets', 'filings'].includes(view) && <>
              {view === 'filings' && <DateRange start={start} end={end} onChange={update} />}
              <Notice error={extra.error} loading={extra.isLoading} empty={!extra.isLoading && !extra.data?.rows.length ?
                (extra.data?.reason || (view === 'filings' ? '所选区间还没有已同步的公告。证监会按基金主代码索引原文。' : '当前份额资料尚未发布，可同步当前资料。')) : undefined} />
              {view === 'holdings' && <>
                <div className="pbcio-controls"><label>披露报告期 <select aria-label="披露报告期" className={inputClass} value={holdingPeriod} onChange={event => update({ report_period: event.target.value })}>{holdingPeriods.map(period => <option key={period}>{period}</option>)}</select></label></div>
                <Metrics items={[
                  { label: '已披露证券', value: String(holdingSummary.count ?? holdingRows.length) + ' 项', note: holdingPeriod },
                  ...(typeof holdingSummary.nav_weight_sum === 'number' ? [{ label: '披露权重合计／净值', value: formatNumber(holdingSummary.nav_weight_sum * 100) + '%', note: '仅合计已披露、分母为基金净值的记录' }] : []),
                  ...(typeof holdingSummary.stock_assets_weight_sum === 'number' ? [{ label: '披露权重合计／股票资产', value: formatNumber(holdingSummary.stock_assets_weight_sum * 100) + '%', note: '与净值分母分别列示' }] : []),
                ]} />
                <p className="text-xs text-secondary">按所选报告期列示公开股票持仓；东方财富为公开十大股票，不代表完整组合，不合并不同分母。</p>
                <Records rows={[...holdingRows].sort((a, b) => Number(b.weight_nav_ratio || b.weight_stock_assets_ratio || 0) - Number(a.weight_nav_ratio || a.weight_stock_assets_ratio || 0)).map(row => ({ ...row, weight_pct: typeof row.weight_nav_ratio === 'number' ? (row.weight_nav_ratio * 100).toFixed(2) + '%' : typeof row.weight_stock_assets_ratio === 'number' ? (row.weight_stock_assets_ratio * 100).toFixed(2) + '%' : '—', weight_basis: typeof row.weight_nav_ratio === 'number' ? '占净值' : typeof row.weight_stock_assets_ratio === 'number' ? '占股票资产' : '未核' }))} columns={[['holding_name', '证券'], ['holding_code', '代码'], ['weight_pct', '披露权重'], ['weight_basis', '分母'], ['holding_shares', '股数'], ['market_value', '市值（元）']]} />
              </>}
              {view === 'assets' && <Records rows={extra.data?.rows ?? []} columns={[['period_end', '报告期'], ['net_asset', '披露净资产（元）'], ['currency', '币种'], ['source_url', '来源']]} />}
              {view === 'filings' && <><p className="text-xs text-secondary">{extra.data?.source === 'csrc_eid' ? '公告日期为原文送出日。份额代码和任职日期以各公告原文为准。' : '现任和历任经理可在任职表查阅。'}</p><Records rows={[...(extra.data?.rows ?? [])].sort((a, b) => String(b.announcement_date).localeCompare(String(a.announcement_date)))} columns={[['announcement_date', '公告日'], ['title', '公告'], ['source_url', '原文']]} /></>}
            </>}
          </>}
        </section>
      </CatalogLayout>
    </div>
  </>
}

function ManagerProfiles({ rows }: { rows: ResearchRow[] }) {
  const profiles = [...new Map(rows.map(row => [String(row.name) + String(row.resume), row])).values()]
  return <>{profiles.map((row, index) => <div key={index} className="space-y-1 text-sm"><h3 className="font-medium">{displayValue(row.name)}</h3><p className="text-secondary">{displayValue(row.resume)}</p></div>)}</>
}
