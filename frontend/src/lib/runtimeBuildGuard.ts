const BUILD_META_SELECTOR = 'meta[name="pbcio-build-id"]'
const RELOAD_ATTEMPT_PREFIX = 'pbcio-build-refresh:'

type StorageLike = Pick<Storage, 'getItem' | 'setItem'>

function normalizeBuildId(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

export function frontendBuildIdFromDocument(doc: Document = document): string {
  return normalizeBuildId(doc.querySelector<HTMLMetaElement>(BUILD_META_SELECTOR)?.content)
}

export function runtimeBuildChanged(frontendBuildId: string, backendBuildId: string): boolean {
  const frontend = normalizeBuildId(frontendBuildId)
  const backend = normalizeBuildId(backendBuildId)
  return Boolean(frontend && backend && frontend !== 'source-development' && backend !== 'source-development' && frontend !== backend)
}

export function consumeBuildReloadAttempt(
  frontendBuildId: string,
  backendBuildId: string,
  storage: StorageLike = window.sessionStorage,
): boolean {
  if (!runtimeBuildChanged(frontendBuildId, backendBuildId)) return false
  const key = `${RELOAD_ATTEMPT_PREFIX}${frontendBuildId}:${backendBuildId}`
  try {
    if (storage.getItem(key) === '1') return false
    storage.setItem(key, '1')
  } catch {
    // 隐私模式可能禁止 sessionStorage；此时仍允许本次刷新，避免旧构建长期驻留。
  }
  return true
}

/**
 * 同一个本地后台可能在窗口未关闭时升级。索引 HTML 为 no-store 并携带后台
 * 构建身份；当前运行的前端发现身份变化后主动刷新一次，防止旧标签页继续执行
 * 升级前的前端逻辑。相同的前后端构建不会触发刷新。
 */
export function installRuntimeBuildGuard(): () => void {
  const frontendBuildId = frontendBuildIdFromDocument()
  if (!frontendBuildId || frontendBuildId === 'source-development') return () => undefined

  let checking = false
  const check = async () => {
    if (checking) return
    checking = true
    try {
      const response = await fetch('/api/custom/pbcio/runtime', {
        cache: 'no-store',
        headers: { Accept: 'application/json' },
      })
      if (!response.ok) return
      const runtime = await response.json() as { build_id?: unknown }
      const backendBuildId = normalizeBuildId(runtime.build_id)
      if (consumeBuildReloadAttempt(frontendBuildId, backendBuildId)) window.location.reload()
    } catch {
      // 版本检查不能阻断页面；下一轮聚焦或定时检查会再试。
    } finally {
      checking = false
    }
  }

  void check()
  const timer = window.setInterval(() => void check(), 60_000)
  window.addEventListener('focus', check)
  return () => {
    window.clearInterval(timer)
    window.removeEventListener('focus', check)
  }
}
