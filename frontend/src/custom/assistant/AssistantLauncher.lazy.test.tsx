// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'
import { AssistantLauncher } from './AssistantLauncher'
import { setPageContext } from './store'

const state = vi.hoisted(() => ({ open: false, load: vi.fn() }))
vi.mock('./store', () => ({
  useAssistantStore: () => ({ open: state.open }),
  setPageContext: vi.fn(), closeAssistant: vi.fn(), toggleAssistant: vi.fn(),
}))
vi.mock('./ui/AssistantFloatingButton', () => ({ AssistantFloatingButton: () => <button>助手</button> }))
vi.mock('./ui/AssistantDrawer', () => {
  state.load()
  return { AssistantDrawer: () => <span>{state.open ? '打开' : '关闭动画'}</span> }
})

it.each([['/market-dashboard', '市场看板'], ['/paper', '模拟盘'], ['/research/engines', '引擎研究']])('reports the retained %s page to the assistant', async (pathname, page) => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const container = document.createElement('div')
  const root = createRoot(container)
  state.open = false
  try {
    await act(async () => root.render(<AssistantLauncher collapsed={false} pathname={pathname} />))
    expect(setPageContext).toHaveBeenLastCalledWith({ page })
  } finally {
    act(() => root.unmount())
  }
})

it('首次打开才加载抽屉，关闭后保留组件以完成退出动画', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const container = document.createElement('div')
  const root = createRoot(container)
  const render = () => act(async () => root.render(<AssistantLauncher collapsed={false} pathname="/" />))
  try {
    await render()
    expect(state.load).not.toHaveBeenCalled()
    expect(container.textContent).toBe('助手')
    state.open = true
    await render()
    expect(state.load).toHaveBeenCalledTimes(1)
    expect(container.textContent).toContain('打开')
    state.open = false
    await render()
    expect(container.textContent).toContain('关闭动画')
  } finally {
    act(() => root.unmount())
  }
})
