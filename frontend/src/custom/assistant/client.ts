import type { SnapshotPriceBasis } from '@/lib/engineJobTypes'

/**
 * AI 助手自包含 HTTP 客户端 — NDJSON 流式解析 + 状态/快捷指令查询。
 *
 * 解耦取舍: 项目约定核心页面统一走 `lib/api.ts`, 但扩展模块以"不修改核心
 * 文件"为更高优先级, 故在此内建同款约定的最小客户端(同源 fetch + 统一
 * 错误文案), 不复用也不修改 api.ts。协议与后端 `app/custom/assistant/__init__.py`
 * 的注释一一对应; 未知事件类型(如 ping)静默忽略。
 */

export interface AssistantStatus {
  configured: boolean
  provider: string
  model: string
  supports_tools: boolean
}

export interface QuickSuggest {
  id: string
  label: string
  prompt: string
  /** 分组标题 — 空会话页按组分区展示 */
  group?: string
  action_id?: string
  intent_kind?: 'guide' | 'analysis' | 'compare' | 'data_health' | 'action'
  analysis_level?: 'L1' | 'L2' | 'L3' | 'L4' | 'n/a'
  available?: boolean
}

export interface AssistantDecisionResult {
  ok: boolean
  call_id: string
  decision: 'approved' | 'denied'
  duplicate: boolean
}

export class AssistantDecisionError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly kind: 'expired' | 'conflict' | 'failed',
  ) {
    super(message)
    this.name = 'AssistantDecisionError'
  }
}

/** 工具附带的可绘图数据 — 来自工具真实返回, 非模型生成(结果可核对)。 */
export type AssistantChart =
  | {
      kind: 'daily_kline'
      symbol: string
      name?: string
      /** [date, open, high, low, close, volume] 按日期升序, 后端封顶 120 根 */
      points: [string, number, number, number, number, number][]
    }
  | {
      kind: 'intraday'
      symbol: string
      name?: string
      /** 昨收基准价(反推值), 用于画基准虚线与涨跌着色 */
      prev_close?: number
      /** [HH:MM, price, volume] 按时间升序, 后端封顶 240 点 */
      points: [string, number, number][]
    }

export interface EngineResearchSelection {
  view: 'jobs' | 'job' | 'snapshot' | 'schedules'
  job_id?: string
  node_id?: string
  snapshot_id?: string
  schedule_id?: string
  price_basis?: SnapshotPriceBasis
}

export type AssistantReference =
  | { kind: 'engine_job'; job_id: string; node_id: string }
  | { kind: 'snapshot_backtest'; job_id: string; node_id: string; snapshot_id: string; price_basis?: SnapshotPriceBasis }
  | { kind: 'backtest_evidence'; run_id: string }

export type AssistantEvent =
  | { type: 'research_snapshot'; generation: number }
  | { type: 'notice'; message: string }
  | { type: 'tool_call'; call_id: string; name: string; args: Record<string, unknown> }
  | { type: 'tool_result'; call_id: string; name: string; ok: boolean; summary: string; elapsed_ms: number; charts?: AssistantChart[]; reference?: AssistantReference; action_id?: string; action_label?: string; action_status?: 'completed' | 'failed' | 'expired' | 'denied'; resource_id?: string; preview_required?: boolean; readback_tool?: string; readback_args?: Record<string, unknown>; receipt_target?: string; idempotency?: string }
  | { type: 'action_confirm'; call_id: string; name: string; label: string; risk: string; expires_in: number; action_id?: string; action_label?: string; confirmation?: 'user_preference' | 'always'; idempotency?: string; preview_required?: boolean; readback_tool?: string; readback_args?: Record<string, unknown>; receipt_target?: string; intent_id?: string }
  | { type: 'rounds_confirm'; call_id: string; reached: number; expires_in: number }
  | { type: 'delta'; content: string }
  | { type: 'assistant_context'; reasoning_content: string; reasoning_context: string }
  | { type: 'error'; kind: string; message: string; hint?: string }
  | { type: 'done' }
  | { type: 'ping' }

export interface ChatHistoryMessage {
  role: 'user' | 'assistant'
  content: string
  reasoning_content?: string
  reasoning_context?: string
}

export interface AssistantContext {
  page?: string
  symbol?: string
  domain?: string
  market?: string
  asset_type?: string
  symbols?: string[]
  start_date?: string
  end_date?: string
  report_period?: string
  currency?: string
  dataset?: string
  filters?: Record<string, string | number | boolean>
  generation?: number
  engine_research?: EngineResearchSelection
  page_id?: string | null
  action_ids?: string[] | null
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init)
  if (!res.ok) throw new Error(`AI 助手接口请求失败: ${res.status}`)
  return res.json() as Promise<T>
}

export function fetchAssistantStatus(): Promise<AssistantStatus> {
  return requestJson<AssistantStatus>('/api/custom/assistant/status')
}

function legacySuggests(): Promise<QuickSuggest[]> {
  return requestJson<{ suggests: QuickSuggest[] }>('/api/custom/assistant/suggests')
    .then(body => body.suggests)
}

export async function fetchAssistantSuggests(context?: AssistantContext): Promise<QuickSuggest[]> {
  if (!context) return legacySuggests()
  const res = await fetch('/api/custom/assistant/suggests', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ context: context ?? null }),
  })
  if (res.status === 404 || res.status === 405) return legacySuggests()
  if (!res.ok) throw new Error(`AI 助手接口请求失败: ${res.status}`)
  const body = await res.json() as { suggests: QuickSuggest[] }
  return body.suggests
}

/** 动作工具确认卡回调: approve=false 拒绝执行(后端超时同样视为拒绝)。 */
export async function decideAssistantAction(callId: string, approve: boolean): Promise<AssistantDecisionResult> {
  const res = await fetch(`/api/custom/assistant/actions/${callId}/decision`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ approve }),
  })
  let body: Partial<AssistantDecisionResult> & { detail?: string; message?: string } = {}
  try {
    body = await res.json() as Partial<AssistantDecisionResult> & { detail?: string; message?: string }
  } catch { /* 非 JSON 错误响应使用状态码文案 */ }
  if (!res.ok) {
    const kind = res.status === 404 ? 'expired' : res.status === 409 ? 'conflict' : 'failed'
    throw new AssistantDecisionError(
      body.detail || body.message || `确认请求失败: ${res.status}`,
      res.status,
      kind,
    )
  }
  return {
    ok: Boolean(body.ok),
    call_id: String(body.call_id || callId),
    decision: body.decision === 'denied' ? 'denied' : 'approved',
    duplicate: Boolean(body.duplicate),
  }
}

/** 对话主入口: POST NDJSON, 逐行 yield 事件; signal 支持中断。 */
export async function* assistantChatStream(
  body: { messages: ChatHistoryMessage[]; context?: AssistantContext },
  signal?: AbortSignal,
): AsyncGenerator<AssistantEvent> {
  const res = await fetch('/api/custom/assistant/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok) {
    let detail = ''
    try {
      const parsed = JSON.parse(await res.text()) as { detail?: string; message?: string }
      detail = parsed.detail ?? parsed.message ?? ''
    } catch { /* 忽略解析失败, 走状态码文案 */ }
    throw new Error(detail || `AI 助手请求失败: ${res.status}`)
  }
  if (!res.body) throw new Error('响应无 body')

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buf += decoder.decode(value, { stream: true })
    const lines = buf.split('\n')
    buf = lines.pop() ?? ''
    for (const line of lines) {
      const event = parseEventLine(line)
      if (event) yield event
    }
  }
  const tail = parseEventLine(buf)
  if (tail) yield tail
}

function parseEventLine(line: string): AssistantEvent | null {
  const text = line.trim()
  if (!text) return null
  try {
    return JSON.parse(text) as AssistantEvent
  } catch {
    return null
  }
}
