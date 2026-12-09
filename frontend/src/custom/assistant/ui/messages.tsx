/**
 * AI 助手消息渲染 — 用户气泡 / 助手通栏正文 / 工具足迹卡 / 错误与提示。
 *
 * 视觉规范对齐设计语言 §6.0: 设计令牌(bg-elevated/border-border/text-*),
 * 数字等宽, 红涨绿跌语义色仅用于价格; AI 正文不用气泡(通栏 + 引导线),
 * 工具足迹可展开核对原始参数 — 结果可核对是本模块的体验铁律。
 */
import { memo, useState } from 'react'
import { motion } from 'framer-motion'
import { Link } from 'react-router-dom'
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  Loader2,
  ShieldAlert,
  Wrench,
} from 'lucide-react'
import { MarkdownRenderer } from '@/components/financials/MarkdownRenderer'
import { cn } from '@/lib/cn'
import { isEngineDigest, isEngineNode } from '@/lib/engineResearchContext'
import type { ChatMessage, ToolCallRecord } from '../store'
import type { AssistantContext, AssistantReference } from '../client'
import { closeAssistant, decideAction } from '../store'
import { DailyChartCard } from './DailyChartCard'

export const UserBubble = memo(function UserBubble({ content, context }: { content: string; context?: AssistantContext }) {
  const dateRange = context?.engine_research && context.start_date && context.end_date
    ? context.start_date + ' 至 ' + context.end_date : ''
  return (
    <div className="flex justify-end">
      <div className="max-w-[85%] rounded-card bg-elevated px-3 py-2 text-sm leading-relaxed text-foreground">
        {content}
        {context?.page && <div className="mt-2 border-t border-border/60 pt-1 text-[10px] text-secondary" aria-label="此问题的研究上下文">
          {[context.page, context.market, context.symbol, context.report_period, dateRange, context.currency,
            context.generation !== undefined ? '数据版本 ' + context.generation : ''].filter(Boolean).join(' · ')}
        </div>}
      </div>
    </div>
  )
})

export const AssistantMessage = memo(function AssistantMessage({
  content,
  streaming,
}: {
  content: string
  streaming: boolean
}) {
  return (
    <div className="border-l-2 border-accent/30 pl-3 text-sm leading-relaxed text-foreground">
      {content ? (
        <>
          <MarkdownRenderer content={content} />
          {streaming && <Cursor />}
          {!streaming && <AnswerDisclaimer />}
        </>
      ) : (
        <ThinkingDots />
      )}
    </div>
  )
})

/** 回答完成后的固定合规提示: 风险 + 数据口径。前端固定渲染, 不依赖模型自觉追加。 */
function AnswerDisclaimer() {
  return (
    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-0.5 border-t border-border/60 pt-1.5 text-[10px] leading-relaxed text-muted">
      <span className="inline-flex items-center gap-1">
        <ShieldAlert className="h-3 w-3 shrink-0" />
        风险提示: AI 生成内容仅供参考, 不构成投资建议
      </span>
      <span>数据为本地快照, 可能存在延迟或口径差异, 请以交易所官方披露为准</span>
    </div>
  )
}

function Cursor() {
  return <span className="ml-0.5 inline-block h-4 w-[7px] translate-y-[2px] animate-pulse rounded-[1px] bg-accent" />
}

function ThinkingDots() {
  return (
    <div className="flex items-center gap-1 py-1" aria-label="思考中">
      {[0, 1, 2].map(i => (
        <motion.span
          key={i}
          className="h-1.5 w-1.5 rounded-full bg-accent/60"
          animate={{ opacity: [0.25, 1, 0.25] }}
          transition={{ duration: 1.2, repeat: Infinity, delay: i * 0.18, ease: 'easeInOut' }}
        />
      ))}
    </div>
  )
}

const TOOL_LABELS: Record<string, string> = {
  list_factors: '检索因子目录',
  list_strategies: '检索策略目录',
  list_data_capabilities: '检索数据源能力',
  run_backtest: '运行策略回测',
  get_engine_research: '核对引擎任务和快照',
  get_stock_quote: '查询个股实时行情',
  get_stock_daily: '查询个股日线',
  get_stock_analysis: '个股关键价位分析',
  get_financials: '查询财务报表',
  get_watchlist: '查询自选列表',
  get_market_overview: '查询市场总览',
  get_indices: '查询指数行情',
  get_sector_rotation: '查询板块轮动',
  get_regime: '查询市场环境',
  get_abnormal: '查询异动监控',
  get_lots: '查询持仓提醒',
  list_signals: '检索信号库',
  run_strategy: '执行策略',
  get_factor_values: '查询因子排名',
  create_signal_strategy: '创建自定义信号',
  add_to_watchlist: '加入自选',
  check_data_coverage: '检查数据完整性',
  __rounds: '轮次检查点',
  list_ext_tables: '检索扩展数据表',
  query_ext_table: '读取扩展数据表',
  get_sync_status: '查询同步进度',
  sync_data: '数据补全/同步',
}

function toolLabel(name: string): string {
  return TOOL_LABELS[name] ?? name
}

function referenceLink(reference?: AssistantReference) {
  if (!reference) return null
  if (reference.kind === 'backtest_evidence') {
    return /^[0-9a-f]{10}$/.test(reference.run_id) ? {
      href: '/api/backtest/strategy/runs/' + reference.run_id + '/evidence',
      label: '查看回测证据', openInBrowser: true,
    } : null
  }
  if (!isEngineDigest(reference.job_id) || !isEngineNode(reference.node_id)) return null
  if (reference.kind === 'snapshot_backtest' && isEngineDigest(reference.snapshot_id)) {
    const query = new URLSearchParams({
      snapshotJob: reference.job_id, snapshotNode: reference.node_id, snapshotVersion: reference.snapshot_id,
    })
    if (reference.price_basis === 'hfq') query.set('snapshotBasis', reference.price_basis)
    return { href: '/backtest?' + query, label: '用此快照回测', openInBrowser: false }
  }
  if (reference.kind === 'engine_job') {
    const query = new URLSearchParams({ job: reference.job_id, node: reference.node_id })
    return { href: '/research/engines?' + query, label: '查看研究任务', openInBrowser: false }
  }
  return null
}

/** 足迹组: 工具足迹卡 + 附带可绘图数据的走势小卡(始终可见, 不藏在展开区)。 */
export const FootprintGroup = memo(function FootprintGroup({ calls }: { calls: ToolCallRecord[] }) {
  if (!calls.length) return null
  const charts = calls
    .filter(c => c.status === 'ok' && c.charts)
    .flatMap(c => c.charts!)
    // 固定 日K 左 / 分时 右: 图表顺序原本跟随工具调用顺序(分时行情往往先查),
    // 稳定排序把日K挪到最前, 其余相对顺序不变
    .sort((a, b) => Number(a.kind !== 'daily_kline') - Number(b.kind !== 'daily_kline'))
  const references = calls
    .flatMap(call => {
      const link = call.status === 'ok' ? referenceLink(call.reference) : null
      return link ? [link] : []
    })
    .filter((link, index, all) => all.findIndex(other => other.href === link.href) === index)
  if (!charts.length && !references.length) return <FootprintCard calls={calls} />
  const linkClass = 'inline-flex min-h-8 items-center rounded-btn border border-border bg-surface px-2.5 text-xs font-medium text-accent hover:bg-accent/10 focus-visible:outline focus-visible:outline-accent'
  return (
    <div className="space-y-2">
      <FootprintCard calls={calls} />
      {!!references.length && <div className="flex flex-wrap gap-2">
        {references.map(link => link.openInBrowser
          ? <a key={link.href} href={link.href} target="_blank" rel="noreferrer" className={linkClass}>{link.label}</a>
          : <Link key={link.href} to={link.href} onClick={closeAssistant} className={linkClass}>{link.label}</Link>)}
      </div>}
      {/* 两张起并排 (日K+分时同屏最常见), 避免全宽长条被横向拉扁 */}
      {!!charts.length && <div className={`grid gap-2 ${charts.length >= 2 ? 'grid-cols-2' : 'grid-cols-1'}`}>
        {charts.map((chart, i) => (
          <DailyChartCard key={`${chart.kind}-${chart.symbol}-${i}`} chart={chart} />
        ))}
      </div>}
    </div>
  )
})

const FOOTPRINT_STATUS_COPY: Partial<Record<ToolCallRecord['status'], string>> = {
  expired: '确认已过期',
  denied: '已取消',
  failed: '处理失败',
  duplicate: '重复确认',
  conflict: '决定冲突',
  error: '执行失败',
}

function footprintStatusClass(status: ToolCallRecord['status']): string {
  return status === 'duplicate' ? 'text-amber-600 dark:text-amber-400' : 'text-danger'
}

export const FootprintCard = memo(function FootprintCard({ calls }: { calls: ToolCallRecord[] }) {
  const [expanded, setExpanded] = useState(false)
  if (!calls.length) return null

  const activeStatuses = new Set(['running', 'awaiting', 'approved'])
  const done = calls.filter(c => !activeStatuses.has(c.status))
  const totalMs = done.reduce((sum, c) => sum + (c.elapsedMs ?? 0), 0)
  const running = calls.some(c => c.status === 'running' || c.status === 'approved')
  const awaiting = calls.some(c => c.status === 'awaiting')
  const active = running || awaiting
  const doneStatuses = [...new Set(done.map(call => call.status))]
    .filter(status => FOOTPRINT_STATUS_COPY[status])
  // 等待确认时强制展开: 确认卡(含待执行参数)必须直接可见, 不能藏在折叠区
  const showDetails = expanded || awaiting

  return (
    <div className="overflow-hidden rounded-card border border-border bg-base/60">
      <button
        type="button"
        onClick={() => setExpanded(v => !v)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs text-secondary transition-colors duration-150 ease-smooth hover:text-foreground"
      >
        <Wrench className="h-3.5 w-3.5 shrink-0 text-muted" />
        <span className="flex min-w-0 flex-1 flex-wrap items-center gap-x-1.5 gap-y-1">
          <span className={cn(active && 'animate-pulse')}>
            {awaiting
              ? `等待确认操作 (${done.length}/${calls.length})…`
              : running
                ? `正在调用工具 (${done.length}/${calls.length})…`
                : `已调用 ${calls.length} 个工具`}
          </span>
          {!active && done.length > 0 && (
            <span className="font-mono text-muted">
              · {totalMs >= 1000 ? `${(totalMs / 1000).toFixed(1)}s` : `${totalMs}ms`}
            </span>
          )}
          {doneStatuses.map(status => (
            <span
              key={status}
              data-tool-status={status}
              className={cn('font-medium', footprintStatusClass(status))}
            >
              · {FOOTPRINT_STATUS_COPY[status]}
            </span>
          ))}
          {awaiting && <span className="text-danger">· 需要确认</span>}
        </span>
        <ChevronDown
          className={cn('ml-auto h-3.5 w-3.5 shrink-0 text-muted transition-transform duration-150 ease-smooth', expanded && 'rotate-180')}
        />
      </button>
      {showDetails && (
        <div aria-label="工具调用详情" className="border-t border-border/60 px-3 py-2 space-y-2">
          {calls.map(call => (
            <ToolCallRow key={call.callId} call={call} />
          ))}
        </div>
      )}
    </div>
  )
})

function ToolCallRow({ call }: { call: ToolCallRecord }) {
  const hasArgs = Object.keys(call.args ?? {}).length > 0
  const statusCopy = FOOTPRINT_STATUS_COPY[call.status]
  return (
    <div className="text-xs">
      <div className="flex flex-wrap items-center gap-2">
        {call.status === 'running' || call.status === 'approved'
          ? <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-accent" />
          : call.status === 'awaiting'
            ? <ShieldAlert className="h-3.5 w-3.5 shrink-0 animate-pulse text-danger" />
            : call.status === 'ok'
              ? <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-accent" />
              : <AlertCircle className="h-3.5 w-3.5 shrink-0 text-danger" />}
        <span className="text-foreground">{toolLabel(call.name)}</span>
        {statusCopy && (
          <span
            data-tool-status={call.status}
            className={cn(
              'rounded-full bg-elevated px-1.5 py-0.5 text-[10px] font-medium',
              footprintStatusClass(call.status),
            )}
          >
            {statusCopy}
          </span>
        )}
        {call.elapsedMs !== undefined && (
          <span className="font-mono text-muted">
            {call.elapsedMs >= 1000 ? `${(call.elapsedMs / 1000).toFixed(1)}s` : `${call.elapsedMs}ms`}
          </span>
        )}
      </div>
      {call.status === 'awaiting' && call.confirm && <ConfirmCard call={call} />}
      {call.summary && (
        <div className={cn('mt-0.5 pl-5', call.status === 'error' ? 'text-danger' : 'text-secondary')}>
          {call.summary}
        </div>
      )}
      {hasArgs && (
        <details className="mt-0.5 pl-5 text-muted">
          <summary className="cursor-pointer select-none text-[11px] hover:text-secondary">参数</summary>
          <pre className="mt-1 overflow-x-auto rounded-btn bg-elevated/60 p-2 font-mono text-[11px] leading-relaxed text-secondary">
            {JSON.stringify(call.args, null, 2)}
          </pre>
        </details>
      )}
    </div>
  )
}

/**
 * 动作工具确认卡: 参数完整可见(用户确认前必须能核对待执行内容 —
 * 可核对铁律), 确认/取消 POST 决策端点; 120 秒未决策后端自动拒绝。
 */
function ConfirmCard({ call }: { call: ToolCallRecord }) {
  const confirm = call.confirm!
  const isRounds = call.name === '__rounds'
  const snapshotId = typeof call.args.snapshot_id === 'string' ? call.args.snapshot_id : undefined
  const isPinnedBacktest = call.name === 'run_backtest' && isEngineDigest(snapshotId)
  return (
    <div className="mt-1 ml-5 rounded-card border border-border bg-elevated/60 p-2">
      <div className="flex items-center gap-1.5 text-foreground">
        <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-danger" />
        <span className="font-medium">{confirm.label}{isRounds ? ' · 需要你的选择' : ' · 需要你的确认'}</span>
      </div>
      <div className="mt-1 leading-relaxed text-secondary">{confirm.risk}</div>
      {isPinnedBacktest ? <div className="mt-1.5 space-y-1 text-secondary">
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-2 gap-y-1">
          <dt>策略</dt><dd className="break-words">{String(call.args.strategy_id ?? '')}</dd>
          <dt>区间</dt><dd>{String(call.args.start ?? '')} 至 {String(call.args.end ?? '')}</dd>
          <dt>标的</dt><dd className="break-words">{Array.isArray(call.args.symbols) ? call.args.symbols.join('、') : ''}
            {typeof call.args.symbol_count === 'number' && call.args.symbol_count > 10 ? ' 等 ' + call.args.symbol_count + ' 只' : ''}</dd>
          <dt>复权方式</dt><dd>{call.args.price_basis === 'hfq' ? '后复权（快照起始日）' : '前复权（快照结束日）'}</dd>
          <dt>快照版本</dt><dd className="break-all font-mono">{snapshotId}</dd>
        </dl>
        {!!call.args.params && <details>
          <summary className="w-fit cursor-pointer">策略参数</summary>
          <pre className="max-h-24 overflow-auto font-mono">{JSON.stringify(call.args.params, null, 2)}</pre>
        </details>}
      </div> : Object.keys(call.args ?? {}).length > 0 && (
        <pre className="mt-1.5 max-h-44 overflow-auto rounded-btn bg-base/70 p-2 font-mono text-[11px] leading-relaxed text-secondary">
          {JSON.stringify(call.args, null, 2)}
        </pre>
      )}
      <div className="mt-2 flex items-center gap-2">
        <button
          type="button"
          onClick={() => { void decideAction(call.callId, true) }}
          className="cursor-pointer rounded-btn bg-accent/15 px-2.5 py-1 font-medium text-accent transition-colors duration-150 ease-smooth hover:bg-accent/25"
        >
          {isRounds ? '继续' : '确认执行'}
        </button>
        <button
          type="button"
          onClick={() => { void decideAction(call.callId, false) }}
          className="cursor-pointer rounded-btn px-2.5 py-1 text-secondary transition-colors duration-150 ease-smooth hover:bg-elevated hover:text-foreground"
        >
          {isRounds ? '停止' : '取消'}
        </button>
        <span className="text-[10px] text-muted">
          {isRounds ? '120 秒内未选择将自动停止' : '120 秒内未确认将自动取消'}
        </span>
      </div>
    </div>
  )
}

export const ErrorBubble = memo(function ErrorBubble({
  kind,
  message,
  hint,
  onRetry,
}: {
  kind: string
  message: string
  hint?: string
  onRetry?: () => void
}) {
  const title = ERROR_TITLES[kind] ?? '出错了'
  return (
    <div className="border-l-2 border-danger pl-3 text-sm">
      <div className="flex items-center gap-1.5 font-medium text-danger">
        <AlertCircle className="h-4 w-4 shrink-0" />
        {title}
      </div>
      <div className="mt-1 text-secondary">{message}</div>
      <div className="mt-1.5 flex items-center gap-3 text-xs">
        {onRetry && kind !== 'no_key' && kind !== 'provider' && (
          <button
            type="button"
            onClick={onRetry}
            className="cursor-pointer rounded-btn px-2 py-0.5 text-accent transition-colors duration-150 ease-smooth hover:bg-accent/10"
          >
            重试
          </button>
        )}
        {hint && <span className="font-mono text-muted">{hint}</span>}
      </div>
    </div>
  )
})

const ERROR_TITLES: Record<string, string> = {
  no_key: 'AI 未配置',
  provider: '当前供应商不支持工具调用',
  input_too_long: '对话过长',
  rounds: '本轮调用达到上限',
  model: 'AI 服务出错',
  timeout: 'AI 生成超时',
  network: '网络错误',
}

export const NoticeMessage = memo(function NoticeMessage({
  content,
  onRetry,
}: {
  content: string
  onRetry?: () => void
}) {
  // 无 onRetry 的 notice (服务端通知等) 保持纯文本; 中断提示传 onRetry 时
  // 渲染为可点按钮 —— 文案承诺"可点击重试", 渲染层必须兑现
  if (!onRetry) {
    return <div className="text-center text-xs text-muted">{content}</div>
  }
  return (
    <button
      type="button"
      onClick={onRetry}
      className="mx-auto block text-center text-xs text-muted hover:text-accent cursor-pointer transition-colors"
    >
      {content}
    </button>
  )
})

export function AssistantMessageView({ message, onRetry }: { message: ChatMessage; onRetry?: () => void }) {
  switch (message.role) {
    case 'user':
      return <UserBubble content={message.content} context={message.context} />
    case 'assistant':
      return <AssistantMessage content={message.content} streaming={message.streaming} />
    case 'footprint':
      return <FootprintGroup calls={message.calls} />
    case 'error':
      return <ErrorBubble kind={message.kind} message={message.message} hint={message.hint} onRetry={onRetry} />
    case 'notice':
      return <NoticeMessage content={message.content} onRetry={onRetry} />
    default:
      return null
  }
}
