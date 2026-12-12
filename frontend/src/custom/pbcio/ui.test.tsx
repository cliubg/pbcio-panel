// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { AsOfBadge, ComparisonChart, LineChart, Tabs, YieldCurveChart } from './ui'

let root: Root
let host: HTMLDivElement

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
})

it('AsOfBadge 按三级制给截止日分级并包 time 元素', async () => {
  await act(async () => root.render(<>
    <AsOfBadge date="2026-12-12" today="2026-12-12" />
    <AsOfBadge date="2026-12-09" today="2026-12-12" />
    <AsOfBadge date="2026-11-30" today="2026-12-12" />
  </>))
  const text = host.textContent || ''
  expect(text).toContain('截至 2026-12-12')
  expect(text).toContain('最新')
  expect(text).toContain('滞后 3 天')
  expect(text).toContain('陈旧')
  const times = host.querySelectorAll('time')
  expect(times.length).toBe(3)
  expect(times[0].getAttribute('datetime')).toBe('2026-12-12')
})

it('AsOfBadge 没有日期时不渲染任何内容', async () => {
  await act(async () => root.render(<AsOfBadge date={null} />))
  expect(host.querySelector('time')).toBeNull()
  expect(host.textContent).toBe('')
})

it('Tabs 用 tablist/tab/aria-selected 表达选中态', async () => {
  const onChange = vi.fn()
  await act(async () => root.render(<Tabs value="CN" choices={[['CN', '中国国债 10Y'], ['US', '美国国债 10Y']]} onChange={onChange} />))
  expect(host.querySelector('[role="tablist"]')).not.toBeNull()
  const tabs = host.querySelectorAll('[role="tab"]')
  expect(tabs.length).toBe(2)
  expect(tabs[0].getAttribute('aria-selected')).toBe('true')
  expect(tabs[1].getAttribute('aria-selected')).toBe('false')
  await act(async () => (tabs[1] as HTMLButtonElement).click())
  expect(onChange).toHaveBeenCalledWith('US')
})

it('三个图表空态复用 Notice 文案', async () => {
  await act(async () => root.render(<>
    <LineChart rows={[]} scope="沪深300" />
    <ComparisonChart series={[]} scope="跨市场对比" />
    <YieldCurveChart rows={[]} onSelect={() => {}} />
  </>))
  const text = host.textContent || ''
  expect(text).toContain('暂无沪深300数据')
  expect(text).toContain('暂无可比较数据')
  expect(text).toContain('暂无收益率曲线数据')
})
