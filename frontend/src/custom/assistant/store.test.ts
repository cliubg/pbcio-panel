// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

vi.mock('@/lib/uiPrefs', () => ({ hydrateUiPrefs: () => Promise.resolve(), setUiPref: vi.fn() }))

let requests: Array<{ messages: Array<Record<string, unknown>>; context?: Record<string, unknown> }>
let replies: Array<Array<Record<string, unknown>>>
let decisionResponses: Response[]

beforeEach(() => {
  vi.resetModules()
  vi.useFakeTimers()
  localStorage.clear()
  requests = []
  replies = []
  decisionResponses = []
  vi.stubGlobal('fetch', vi.fn(async (url, init) => {
    if (String(url).includes('/actions/')) {
      return decisionResponses.shift() ?? new Response('{}', { status: 500 })
    }
    if (url === '/api/custom/assistant/chat') {
      requests.push(JSON.parse(init.body))
      return new Response((replies.shift() ?? []).map(e => JSON.stringify(e)).join('\n'))
    }
    return new Response(JSON.stringify({ sessions: [], activeId: '' }))
  }))
})
afterEach(() => { vi.clearAllTimers(); vi.useRealTimers(); vi.unstubAllGlobals() })

async function createAwaitingAction(store: typeof import('./store')): Promise<string> {
  const callId = 'action-001'
  replies.push([
    {
      type: 'tool_call',
      call_id: callId,
      name: 'research_favorite',
      args: { symbol: 'AAPL.US' },
    },
    {
      type: 'action_confirm',
      call_id: callId,
      name: 'research_favorite',
      action_id: 'research_favorite',
      label: '修改跨市场关注',
      risk: '将更新关注列表',
      confirmation: 'user_preference',
      idempotency: 'resource_set',
      preview_required: true,
      readback_tool: 'research_status',
      readback_args: { symbol: 'AAPL.US' },
      receipt_target: '/research/stocks?tab=stock&symbol=AAPL.US',
      intent_id: 'intent-001',
      expires_in: 120,
    },
    { type: 'done' },
  ])
  store.sendMessage('加入关注')
  await vi.waitFor(() => expect(store.activeSession()?.messages.some(message => message.role === 'assistant' && message.streaming)).toBe(false))
  return callId
}

it('retains the question selection and actual data generation after a page switch', async () => {
  replies.push([{ type: 'research_snapshot', generation: 7 }, { type: 'delta', content: '完成' }, { type: 'done' }])
  const store = await import('./store')
  store.setPageContext({ page: '美股财报', symbol: 'AAPL.US', currency: 'USD', report_period: '2026-09-26', generation: 1 })
  store.sendMessage('分析这个报告')
  store.setPageContext({ page: '另一家公司', symbol: 'TSM.US', currency: 'TWD' })
  await vi.waitFor(() => expect(store.activeSession()?.messages.some(m => m.role === 'assistant' && m.streaming)).toBe(false))
  expect(requests[0].context).toMatchObject({ symbol: 'AAPL.US', currency: 'USD' })
  const question = store.activeSession()?.messages.find(message => message.role === 'user')
  expect(question?.role === 'user' && question.context).toMatchObject({ symbol: 'AAPL.US', currency: 'USD', generation: 7 })
  replies.push([{ type: 'done' }]); store.retryLast()
  await vi.waitFor(() => expect(requests).toHaveLength(2))
  expect(requests[1].context).toMatchObject({ symbol: 'AAPL.US', currency: 'USD', generation: 7 })
})

it('serializes page_id and action_ids into the frozen question context', async () => {
  replies.push([{ type: 'done' }])
  const store = await import('./store')
  store.setPageContext({
    page: '资产研究 / 股票 / AAPL.US',
    symbol: 'AAPL.US',
    page_id: 'asset.stock.detail',
    action_ids: ['research_favorite', 'research_reminder'],
  })
  store.sendMessage('分析当前对象')
  await vi.waitFor(() => expect(requests).toHaveLength(1))
  expect(requests[0].context).toMatchObject({
    page_id: 'asset.stock.detail',
    action_ids: ['research_favorite', 'research_reminder'],
  })
})

it('uses GET without context and falls back to GET when POST is unavailable', async () => {
  const calls: Array<{ url: string; method: string }> = []
  vi.stubGlobal('fetch', vi.fn(async (url, init) => {
    const method = String(init?.method || 'GET')
    calls.push({ url: String(url), method })
    if (url === '/api/custom/assistant/suggests' && method === 'POST') {
      return new Response('{}', { status: 405 })
    }
    return new Response(JSON.stringify({ suggests: [{ id: 'legacy', label: '旧版', prompt: '旧版问题' }] }))
  }))
  const client = await import('./client')
  const direct = await client.fetchAssistantSuggests()
  const fallback = await client.fetchAssistantSuggests({
    page: '回测',
    page_id: 'strategy.library',
    action_ids: ['research_quant_run'],
  })

  expect(direct[0].id).toBe('legacy')
  expect(fallback[0].id).toBe('legacy')
  expect(calls).toEqual([
    { url: '/api/custom/assistant/suggests', method: 'GET' },
    { url: '/api/custom/assistant/suggests', method: 'POST' },
    { url: '/api/custom/assistant/suggests', method: 'GET' },
  ])
})

it('stores action receipt metadata from confirmation and tool results', async () => {
  replies.push([
    {
      type: 'action_confirm',
      call_id: 'action-meta',
      name: 'research_favorite',
      action_id: 'research_favorite',
      action_label: '修改跨市场关注',
      label: '修改跨市场关注',
      risk: '将更新关注列表',
      confirmation: 'user_preference',
      idempotency: 'resource_set',
      preview_required: true,
      readback_tool: 'research_status',
      readback_args: { symbol: 'AAPL.US' },
      receipt_target: '/research/stocks?tab=stock&symbol=AAPL.US',
      intent_id: 'intent-meta',
      expires_in: 120,
    },
    {
      type: 'tool_result',
      call_id: 'action-meta',
      name: 'research_favorite',
      action_id: 'research_favorite',
      resource_id: 'AAPL.US',
      idempotency: 'resource_set',
      readback_tool: 'research_status',
      readback_args: { symbol: 'AAPL.US' },
      receipt_target: '/research/stocks?tab=stock&symbol=AAPL.US',
      ok: true,
      summary: '已更新关注',
      elapsed_ms: 12,
    },
    { type: 'done' },
  ])
  const store = await import('./store')
  store.sendMessage('加入关注')
  await vi.waitFor(() => expect(store.activeSession()?.messages.some(message => message.role === 'assistant' && message.streaming)).toBe(false))

  const receipt = store.getAssistantSnapshot().lastActionReceipt
  expect(receipt).toMatchObject({
    actionId: 'research_favorite',
    label: '修改跨市场关注',
    resourceId: 'AAPL.US',
    idempotency: 'resource_set',
    previewRequired: true,
    readbackTool: 'research_status',
    receiptTarget: '/research/stocks?tab=stock&symbol=AAPL.US',
    status: 'ok',
    decisionMessage: '已更新关注',
  })
  expect(receipt?.decisionMessage).not.toContain('等待工具执行')
})

it('keeps the server action label for an auto-approved result without confirmation', async () => {
  replies.push([
    {
      type: 'tool_result',
      call_id: 'auto-approved',
      name: 'research_favorite',
      action_id: 'research_favorite',
      action_label: '修改跨市场关注',
      resource_id: 'AAPL.US',
      idempotency: 'resource_set',
      readback_tool: 'research_status',
      readback_args: { symbol: 'AAPL.US' },
      receipt_target: '/research/stocks?tab=stock&symbol=AAPL.US',
      ok: true,
      summary: '已更新关注',
      elapsed_ms: 10,
    },
    { type: 'done' },
  ])
  const store = await import('./store')
  store.sendMessage('加入关注')
  await vi.waitFor(() => expect(store.activeSession()?.messages.some(message => message.role === 'assistant' && message.streaming)).toBe(false))

  expect(store.getAssistantSnapshot().lastActionReceipt?.label).toBe('修改跨市场关注')
})

it('turns the latest confirmed receipt to failed without losing preview metadata', async () => {
  replies.push([
    {
      type: 'action_confirm',
      call_id: 'action-failed',
      name: 'research_favorite',
      action_id: 'research_favorite',
      action_label: '修改跨市场关注',
      label: '修改跨市场关注',
      risk: '将更新关注列表',
      confirmation: 'user_preference',
      idempotency: 'resource_set',
      preview_required: true,
      readback_tool: 'research_status',
      readback_args: { symbol: 'AAPL.US' },
      receipt_target: '/research/stocks?tab=stock&symbol=AAPL.US',
      expires_in: 120,
    },
    {
      type: 'tool_result',
      call_id: 'action-failed',
      name: 'research_favorite',
      ok: false,
      action_status: 'failed',
      summary: '失败: 关注写入失败',
      elapsed_ms: 8,
    },
    { type: 'done' },
  ])
  const store = await import('./store')
  store.sendMessage('加入关注')
  await vi.waitFor(() => expect(store.activeSession()?.messages.some(message => message.role === 'assistant' && message.streaming)).toBe(false))

  expect(store.getAssistantSnapshot().lastActionReceipt).toMatchObject({
    status: 'failed',
    actionLabel: '修改跨市场关注',
    previewRequired: true,
    idempotency: 'resource_set',
    readbackTool: 'research_status',
    receiptTarget: '/research/stocks?tab=stock&symbol=AAPL.US',
    decisionMessage: '失败: 关注写入失败',
  })
  expect(store.getAssistantSnapshot().lastActionReceipt?.decisionMessage).not.toContain('等待工具执行')
})

it('turns the footprint and latest receipt to expired after confirmation timeout', async () => {
  const callId = 'action-timeout'
  replies.push([
    {
      type: 'tool_call',
      call_id: callId,
      name: 'research_favorite',
      args: { symbol: 'AAPL.US' },
    },
    {
      type: 'action_confirm',
      call_id: callId,
      name: 'research_favorite',
      action_id: 'research_favorite',
      action_label: '修改跨市场关注',
      label: '修改跨市场关注',
      risk: '将更新关注列表',
      confirmation: 'user_preference',
      idempotency: 'resource_set',
      preview_required: true,
      readback_tool: 'research_status',
      readback_args: { symbol: 'AAPL.US' },
      receipt_target: '/research/stocks?tab=stock&symbol=AAPL.US',
      expires_in: 120,
    },
    {
      type: 'tool_result',
      call_id: callId,
      name: 'research_favorite',
      action_id: 'research_favorite',
      action_label: '修改跨市场关注',
      action_status: 'expired',
      resource_id: 'AAPL.US',
      ok: false,
      summary: '失败: 确认超时(120 秒未确认), 未执行。',
      elapsed_ms: 120000,
    },
    { type: 'done' },
  ])
  const store = await import('./store')
  store.sendMessage('加入关注')
  await vi.waitFor(() => expect(store.activeSession()?.messages.some(
    message => message.role === 'assistant' && message.streaming,
  )).toBe(false))

  const call = store.activeSession()?.messages
    .flatMap(message => message.role === 'footprint' ? message.calls : [])
    .find(item => item.callId === callId)
  const receipt = store.getAssistantSnapshot().lastActionReceipt
  expect(call?.status).toBe('expired')
  expect(receipt).toMatchObject({
    status: 'expired',
    decisionKind: 'expired',
    actionLabel: '修改跨市场关注',
    resourceId: 'AAPL.US',
    previewRequired: true,
    idempotency: 'resource_set',
    readbackTool: 'research_status',
    readbackArgs: { symbol: 'AAPL.US' },
    receiptTarget: '/research/stocks?tab=stock&symbol=AAPL.US',
    decisionMessage: '失败: 确认超时(120 秒未确认), 未执行。',
  })
})

it.each([
  {
    expectedStatus: 'ok',
    actionStatus: 'completed',
    toolOk: true,
    summary: '已更新关注',
  },
  {
    expectedStatus: 'failed',
    actionStatus: 'failed',
    toolOk: false,
    summary: '失败: 关注写入失败',
  },
] as const)('confirmed $expectedStatus receipt uses terminal tool summary', async ({
  expectedStatus,
  actionStatus,
  toolOk,
  summary,
}) => {
  const store = await import('./store')
  const callId = await createAwaitingAction(store)
  decisionResponses.push(new Response(JSON.stringify({
    ok: true,
    call_id: callId,
    decision: 'approved',
  }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
  await store.decideAction(callId, true)
  expect(store.getAssistantSnapshot().lastActionReceipt?.decisionMessage).toContain('等待工具执行')
  expect(store.activeSession()?.messages
    .flatMap(message => message.role === 'footprint' ? message.calls : [])
    .find(call => call.callId === callId)?.decision?.kind).toBe('approved')

  replies.push([{
    type: 'tool_result',
    call_id: callId,
    name: 'research_favorite',
    action_id: 'research_favorite',
    action_status: actionStatus,
    ok: toolOk,
    summary,
    elapsed_ms: 8,
  }, { type: 'done' }])
  store.sendMessage('继续')
  await vi.waitFor(() => expect(store.activeSession()?.messages.some(
    message => message.role === 'assistant' && message.streaming,
  )).toBe(false))

  const receipt = store.getAssistantSnapshot().lastActionReceipt
  expect(receipt?.status).toBe(expectedStatus)
  expect(receipt?.decisionKind).toBe('approved')
  expect(receipt?.decisionMessage).toBe(summary)
  expect(receipt?.decisionMessage).not.toContain('等待工具执行')
})

it.each([
  ['duplicate', 200, { ok: true, call_id: 'action-001', decision: 'approved', duplicate: true }, 'duplicate'],
  ['expired', 404, { detail: '确认请求不存在或已过期' }, 'expired'],
  ['conflict', 409, { detail: '该确认请求已作出相反决定' }, 'conflict'],
  ['failed', 500, { detail: '服务失败' }, 'failed'],
] as const)('keeps %s decisions distinct', async (_name, status, body, expected) => {
  const store = await import('./store')
  const callId = await createAwaitingAction(store)
  decisionResponses.push(new Response(JSON.stringify(body), { status }))

  await store.decideAction(callId, true)

  const receipt = store.getAssistantSnapshot().lastActionReceipt
  const call = store.activeSession()?.messages
    .flatMap(message => message.role === 'footprint' ? message.calls : [])
    .find(item => item.callId === callId)
  expect(receipt?.status).toBe(expected)
  expect(receipt?.decisionKind).toBe(expected)
  expect(receipt?.decisionMessage).toBeTruthy()
  expect(call?.status).toBe(expected)
})

it.each(['模型推理', ''])('preserves reasoning across tools, reload, and the next question (%s)', async reasoning => {
  replies.push([
    { type: 'delta', content: '查询中' },
    { type: 'assistant_context', reasoning_content: reasoning, reasoning_context: 'profile' },
    { type: 'tool_call', call_id: 'one', name: 'list_strategies', args: {} },
    { type: 'tool_result', call_id: 'one', name: 'list_strategies', ok: true, summary: 'ok', elapsed_ms: 1 },
    { type: 'delta', content: '完成' },
    { type: 'assistant_context', reasoning_content: reasoning + '最终', reasoning_context: 'profile' },
    { type: 'done' },
  ])
  let store = await import('./store')
  store.sendMessage('查询策略')
  await vi.waitFor(() => expect(store.activeSession()?.messages.some(m => m.role === 'assistant' && m.streaming)).toBe(false))
  const saved = JSON.parse(localStorage.getItem('assistant.sessions.v1')!)
  const answers = saved.sessions[0].messages.filter((m: { role: string }) => m.role === 'assistant')
  expect(answers.map((m: { reasoningContent: string }) => m.reasoningContent)).toEqual([reasoning, reasoning + '最终'])
  expect(answers.map((m: { content: string }) => m.content)).toEqual(['查询中', '完成'])

  vi.clearAllTimers()
  vi.resetModules()
  store = await import('./store')
  replies.push([{ type: 'delta', content: '继续回答' }, { type: 'done' }])
  store.sendMessage('继续解释')
  await vi.waitFor(() => expect(requests).toHaveLength(2))
  expect(requests[1].messages).toEqual([
    { role: 'user', content: '查询策略' },
    { role: 'assistant', content: '查询中', reasoning_content: reasoning, reasoning_context: 'profile' },
    { role: 'assistant', content: '完成', reasoning_content: reasoning + '最终', reasoning_context: 'profile' },
    { role: 'user', content: '继续解释' },
  ])
})

it('keeps plain-model and old-session history compatible', async () => {
  localStorage.setItem('assistant.sessions.v1', JSON.stringify({ activeId: 'old', sessions: [{
    id: 'old', title: '旧会话', createdAt: 1, messages: [
      { id: 'u', role: 'user', content: '旧问题', ts: 1 },
      { id: 'a', role: 'assistant', content: '旧回答', ts: 2, streaming: false },
    ],
  }] }))
  replies.push([{ type: 'delta', content: '新回答' }, { type: 'done' }])
  const store = await import('./store')
  store.sendMessage('继续')
  await vi.waitFor(() => expect(requests).toHaveLength(1))
  expect(requests[0].messages).toEqual([
    { role: 'user', content: '旧问题' }, { role: 'assistant', content: '旧回答' },
    { role: 'user', content: '继续' },
  ])
})
