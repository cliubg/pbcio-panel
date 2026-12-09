// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

vi.mock('@/lib/uiPrefs', () => ({ hydrateUiPrefs: () => Promise.resolve(), setUiPref: vi.fn() }))

let requests: Array<{ messages: Array<Record<string, unknown>>; context?: Record<string, unknown> }>
let replies: Array<Array<Record<string, unknown>>>

beforeEach(() => {
  vi.resetModules()
  vi.useFakeTimers()
  localStorage.clear()
  requests = []
  replies = []
  vi.stubGlobal('fetch', vi.fn(async (url, init) => {
    if (url === '/api/custom/assistant/chat') {
      requests.push(JSON.parse(init.body))
      return new Response((replies.shift() ?? []).map(e => JSON.stringify(e)).join('\n'))
    }
    return new Response(JSON.stringify({ sessions: [], activeId: '' }))
  }))
})
afterEach(() => { vi.clearAllTimers(); vi.useRealTimers(); vi.unstubAllGlobals() })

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
