import { useEffect } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { ResearchRow } from '@/lib/pbcioTypes'
import { Button, ComparisonChart, DateRange, actionError, inputClass, initialDates, LineChart, Notice, Records, ResearchHeader, Tabs, displayValue, useSelection } from './ui'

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
  const symbol = params.get('symbol') || ''
  const start = params.get('start') || defaults.start
  const end = params.get('end') || defaults.end
  const view = params.get('view') || 'profile'
  const benchmark = params.get('benchmark') || '000300.SH'
  const offset = Number(params.get('offset') || 0)
  const query = { q, asset_type: 'fund', category, operation, investment, market: 'CN', offset, limit: 40 }
  const catalog = useQuery({ queryKey: QK.pbcioCatalog(query), queryFn: () => api.pbcioCatalog(query) })
  const qc = useQueryClient()
  const selectedQuery = { symbol }
  const identityQuery = { q: symbol, asset_type: 'fund', limit: 5 }
  const identity = useQuery({ queryKey: QK.pbcioCatalog(identityQuery), queryFn: () => api.pbcioCatalog(identityQuery), enabled: !!symbol })
  const peerQuery = { q: symbol.split('.')[0], asset_type: 'fund', limit: 20 }
  const sameCode = useQuery({ queryKey: QK.pbcioCatalog(peerQuery), queryFn: () => api.pbcioCatalog(peerQuery), enabled: !!symbol })
  const profile = useQuery({ queryKey: QK.pbcioObservations('fund_profiles', selectedQuery), queryFn: () => api.pbcioObservations('fund_profiles', selectedQuery), enabled: !!symbol })
  const managers = useQuery({ queryKey: QK.pbcioObservations('fund_managers', selectedQuery), queryFn: () => api.pbcioObservations('fund_managers', selectedQuery), enabled: !!symbol })
  const navQuery = { symbol, start_date: start, end_date: end }
  const nav = useQuery({ queryKey: QK.pbcioObservations('fund_nav', navQuery), queryFn: () => api.pbcioObservations('fund_nav', navQuery), enabled: !!symbol && view === 'nav', refetchInterval: 60000 })
  const performance = useQuery({ queryKey: ['pbcio', 'fundPerformance', symbol, benchmark, start, end], queryFn: () => api.pbcioFundPerformance(symbol, benchmark, start, end), enabled: !!symbol && view === 'nav' })
  const dividends = useQuery({ queryKey: QK.pbcioObservations('fund_dividends', selectedQuery), queryFn: () => api.pbcioObservations('fund_dividends', selectedQuery), enabled: !!symbol && view === 'dividends' })
  const extraDataset = DATASETS[view] || 'fund_profiles'
  const extraQuery = { symbol }
  const extra = useQuery({ queryKey: QK.pbcioObservations(extraDataset, extraQuery), queryFn: () => api.pbcioObservations(extraDataset, extraQuery), enabled: !!symbol && ['holdings', 'assets', 'filings'].includes(view), refetchInterval: 15000 })
  const classification = useQuery({ queryKey: QK.pbcioObservations('fund_classifications', selectedQuery), queryFn: () => api.pbcioObservations('fund_classifications', selectedQuery), enabled: !!symbol })
  const sync = useMutation({
    mutationFn: () => api.pbcioSync(['holdings', 'assets', 'filings'].includes(view) ? extra.data?.source || 'eastmoney' : view === 'nav' ? nav.data?.source || 'tushare' : view === 'managers' ? managers.data?.source || 'tushare' : profile.data?.source || 'tushare', extraDataset, { symbol, start_date: start, end_date: end, ...(view === 'filings' ? { category: 'manager' } : {}) }, 0),
    onSuccess: () => qc.invalidateQueries({ queryKey: QK.pbcioRoot }), onError: actionError,
  })
  const syncJob = useQuery({ queryKey: ['pbcio', 'fundSync', sync.data?.job?.id], queryFn: () => api.pbcioJob(sync.data!.job!.id), enabled: !!sync.data?.job?.id,
    refetchInterval: query => ['queued', 'running'].includes(query.state.data?.job.status || 'queued') ? 3000 : false })
  useEffect(() => {
    if (syncJob.data?.job.status === 'succeeded') void qc.invalidateQueries({ queryKey: QK.pbcioRoot })
  }, [syncJob.data?.job.id, syncJob.data?.job.status, qc])
  const latest = profile.data?.rows.at(-1)
  const known = identity.data?.items.find(item => item.symbol === symbol) || catalog.data?.items.find(item => item.symbol === symbol)
  const currentManagers = (managers.data?.rows ?? []).filter(row =>
    (!row.begin_date || String(row.begin_date) <= defaults.end) && (!row.end_date || String(row.end_date) >= defaults.end),
  )
  const historicalManagers = (managers.data?.rows ?? []).filter(row => !currentManagers.includes(row))
    .sort((a, b) => String(b.begin_date ?? '').localeCompare(String(a.begin_date ?? '')))
  const managerColumns = [['name', '基金经理'], ['begin_date', '任职日'], ['end_date', '离任日'], ['announcement_date', '公告日']] as const
  const fields = [{ label: '细分类', value: classification.data?.rows.at(-1)?.category ?? known?.category }, ...PROFILE_FIELDS.map(([key, label]) => ({ label, value: latest?.[key] ?? known?.[key] }))]
  const navRows: ResearchRow[] = (nav.data?.rows ?? []).map(row => ({ ...row, value: row.unit_nav ?? row.net_asset_value ?? row.nav ?? row.value }))
  return <>
    <ResearchHeader title="公募基金" path={'资产研究 / 公募基金' + (symbol ? ' / ' + symbol : '')} context={{
      domain: '资产研究', asset_type: 'fund', market: 'CN', symbol, start_date: start, end_date: end,
      dataset: extraDataset,
      filters: { category, operation, investment, view, benchmark_symbol: benchmark, manager_as_of: defaults.end, source: ['holdings', 'assets', 'filings'].includes(view) ? extra.data?.source || 'eastmoney' : view === 'nav' ? nav.data?.source || 'tushare' : view === 'managers' ? managers.data?.source || 'tushare' : profile.data?.source || 'tushare' },
    }} />
    <div className="space-y-5 p-4 md:p-6">
      <div className="flex flex-wrap gap-3">
        <input aria-label="搜索公募基金或经理" className={inputClass} placeholder="基金代码、名称、经理或管理公司" value={q} onChange={event => update({ q: event.target.value, offset: '' })} />
        <label className="text-sm">分类 <select value={category} className={inputClass} onChange={event => update({ category: event.target.value, offset: '', symbol: '' })}>
          <option value="">全部</option>{(catalog.data?.categories ?? ['股票型', '混合型', '债券型', '货币市场型', 'FOF', 'REITs']).map(value => <option key={value}>{value}</option>)}
        </select></label>
        <label className="text-sm">运作类型 <select className={inputClass} value={operation} onChange={event => update({ operation: event.target.value, offset: '', symbol: '' })}><option value="">全部</option><option>ETF</option><option>LOF</option></select></label>
        <label className="text-sm">投资维度 <select className={inputClass} value={investment} onChange={event => update({ investment: event.target.value, offset: '', symbol: '' })}><option value="">全部</option><option>QDII</option></select></label>
      </div>
      <div className="grid gap-5 xl:grid-cols-[minmax(260px,33%)_minmax(0,1fr)]">
        <section className="min-w-0 space-y-3">
          <div className="text-xs text-secondary">已登记 {catalog.data?.total ?? 0} 项档案</div>
          <Notice error={catalog.error} loading={catalog.isLoading} />
          <div className="max-h-[50vh] overflow-y-auto"><Records rows={catalog.data?.items ?? []} columns={[['name', '名称'], ['symbol', '份额代码'], ['category', '细分类']]} onSelect={row => update({ symbol: String(row.symbol) })} /></div>
          <div className="flex gap-2">
            <button type="button" className="text-sm text-accent disabled:opacity-40" disabled={!offset} onClick={() => update({ offset: String(Math.max(0, offset - 40)) })}>上一页</button>
            <button type="button" className="text-sm text-accent disabled:opacity-40" disabled={offset + 40 >= (catalog.data?.total ?? 0)} onClick={() => update({ offset: String(offset + 40) })}>下一页</button>
          </div>
        </section>
        <section className="min-w-0 space-y-4">
          {!symbol ? <Notice empty="选择基金份额，查看分类、基金经理、产品档案和净值。" /> : <>
            <h2 className="text-lg font-semibold">{String(latest?.name ?? known?.name ?? symbol)}</h2>
            <div className="text-sm text-secondary">现任基金经理 {[...new Set(currentManagers.map(row => String(row.manager_name ?? row.name ?? '')))].join('、') || '任职记录待同步'}</div>
            <Tabs value={view} choices={[['profile', '基金档案'], ['nav', '净值'], ['managers', '基金经理'], ['dividends', '分红'], ['holdings', '披露持仓'], ['assets', '披露规模'], ['filings', '人事公告原文']]} onChange={value => update({ view: value })} />
            <div className="flex flex-wrap items-center gap-3 text-xs text-secondary">
              <Button disabled={sync.isPending || ['queued', 'running'].includes(syncJob.data?.job.status || '')} onClick={() => sync.mutate()}>同步当前资料</Button>
              {syncJob.data && <span role="status">任务 {syncJob.data.job.status}{syncJob.data.job.error ? ' · ' + syncJob.data.job.error : ''}</span>}
            </div>
            <Notice error={profile.error ?? managers.error} loading={profile.isLoading} />
            {view === 'profile' && <Records rows={fields} columns={[['label', '项目'], ['value', '资料']]} />}
            {view === 'profile' && (sameCode.data?.items.filter(row => row.symbol !== symbol).length || 0) > 0 && <section className="space-y-2"><h3 className="text-sm font-medium">同码其他登记档案</h3><p className="text-xs text-secondary">按相同六位代码列作参考；通道或转型关系尚需原披露核实，各记录净值与费用保持独立。</p><Records rows={sameCode.data?.items.filter(row => row.symbol !== symbol) ?? []} columns={[['name', '名称'], ['symbol', '登记代码'], ['fund_market', '登记市场']]} onSelect={row => update({ symbol: String(row.symbol) })} /></section>}
            {view === 'managers' && <>
              <h3 className="text-sm font-medium">现任经理与任期</h3>
              <Records rows={currentManagers} columns={managerColumns} />
              <ManagerProfiles rows={currentManagers} />
              <details className="space-y-3 rounded-lg border border-border p-3"><summary className="cursor-pointer text-sm font-medium">历任经理与任期（{historicalManagers.length} 条）</summary><Records rows={historicalManagers} columns={managerColumns} /><ManagerProfiles rows={historicalManagers} /></details>
            </>}
            {view === 'nav' && <>
              <DateRange start={start} end={end} onChange={update} />
              <Notice error={nav.error} loading={nav.isLoading} empty={!nav.isLoading && !navRows.length ? '该份额和区间尚无已发布净值。' : undefined} />
              <LineChart rows={navRows} scope={symbol + '-nav'} unit="基金份额净值（按披露币种）" />
              <label className="text-sm">比较参考指数 <select className={inputClass} value={benchmark} onChange={event => update({ benchmark: event.target.value })}><option value="000300.SH">沪深300</option><option value="000905.SH">中证500</option><option value="000852.SH">中证1000</option><option value="000001.SH">上证综指</option></select></label>
              <Notice error={performance.error} loading={performance.isLoading} empty={performance.data?.reason} />
              {performance.data && <><ComparisonChart series={performance.data.series} scope={symbol + benchmark + '-comparison'} /><p className="text-xs text-secondary">{performance.data.basis} · 产品正式业绩基准见基金档案。{performance.data.missing_adjusted_nav ? ' 缺复权值 ' + performance.data.missing_adjusted_nav + ' 日。' : ''}</p></>}
              <p className="text-xs text-secondary">累计净值为原始披露字段。此图展示单位净值，收益比较需匹配分红及复权因子。</p>
              <Records rows={navRows.slice(-20).reverse()} columns={[['date', '净值日'], ['unit_nav', '单位净值'], ['accum_nav', '累计净值'], ['announcement_date', '公告日'], ['currency', '币种'], ['source', '来源']]} />
            </>}
            {view === 'dividends' && <><Notice error={dividends.error} loading={dividends.isLoading} />
              <p className="text-xs text-secondary">金额按源披露的每份单位，未报告原币时保留空值，不默认换成人民币。</p>
              <Records rows={[...(dividends.data?.rows ?? [])].sort((a, b) => String(b.ex_date).localeCompare(String(a.ex_date)))} columns={[['announcement_date', '公告日'], ['ex_date', '除息日'], ['cash_per_share', '源每份分红'], ['cash_currency', '原币'], ['distribution_status', '实施进度'], ['pay_date', '派息日']]} /></>}
            {['holdings', 'assets', 'filings'].includes(view) && <>
              <Notice error={extra.error} loading={extra.isLoading} empty={!extra.isLoading && !extra.data?.rows.length ? '当前份额资料尚未发布，可同步当前资料。' : undefined} />
              {view === 'holdings' && <><p className="text-xs text-secondary">按所选来源的公开报告期列示持仓，分母口径逐行标注；东方财富来源为公开十大股票。</p><Records rows={[...(extra.data?.rows ?? [])].sort((a, b) => String(b.period_end).localeCompare(String(a.period_end)) || Number(b.weight_nav_ratio || 0) - Number(a.weight_nav_ratio || 0)).map(row => ({ ...row, weight_pct: typeof row.weight_nav_ratio === 'number' ? (row.weight_nav_ratio * 100).toFixed(2) + '%' : typeof row.weight_stock_assets_ratio === 'number' ? (row.weight_stock_assets_ratio * 100).toFixed(2) + '%' : '—', weight_basis: typeof row.weight_nav_ratio === 'number' ? '占净值' : typeof row.weight_stock_assets_ratio === 'number' ? '占股票资产' : '未核' }))} columns={[['period_end', '报告期'], ['holding_name', '证券'], ['holding_code', '代码'], ['weight_pct', '权重'], ['weight_basis', '分母口径'], ['holding_shares', '股数'], ['market_value', '市值（元）']]} /></>}
              {view === 'assets' && <Records rows={extra.data?.rows ?? []} columns={[['period_end', '报告期'], ['net_asset', '披露净资产（元）'], ['currency', '币种'], ['source_url', '来源']]} />}
              {view === 'filings' && <><p className="text-xs text-secondary">以下为本基金的人事公告，现任和历任经理以任职表为准。</p><Records rows={[...(extra.data?.rows ?? [])].sort((a, b) => String(b.announcement_date).localeCompare(String(a.announcement_date)))} columns={[['announcement_date', '公告日'], ['title', '公告'], ['source_url', '原文']]} /></>}
            </>}
          </>}
        </section>
      </div>
    </div>
  </>
}

function ManagerProfiles({ rows }: { rows: ResearchRow[] }) {
  const profiles = [...new Map(rows.map(row => [String(row.name) + String(row.resume), row])).values()]
  return <>{profiles.map((row, index) => <div key={index} className="space-y-1 text-sm"><h3 className="font-medium">{displayValue(row.name)}</h3><p className="text-secondary">{displayValue(row.resume)}</p></div>)}</>
}
