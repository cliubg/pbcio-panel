/**
 * 应用更新检查 — 单例 store (useSyncExternalStore)。
 *
 * 侧栏左下角版本号徽标与 设置→系统 的「检查更新」共用同一状态与网络请求。
 * 静默检查结果按天缓存 localStorage (GitHub 未认证 API 限额 60 次/时):
 * 同一版本 24h 内只发一次真实请求; 手动检查 (force) 绕过缓存立即刷新。
 * 检查失败不落缓存, 下次启动仍会重试, 但单次会话只静默检查一次。
 * 使用期间每小时静默复检一次 (silent+force): 新版本发布后最长 1 小时亮 NEW;
 * 复检失败不打掉已亮的 found 状态。
 */
import { useCallback, useEffect, useSyncExternalStore } from 'react'
import { useVersion } from '@/lib/useSharedQueries'

const UPDATE_REPOSITORIES = { tsp: 'shy3130/tick-stock-panel', pbcio: 'cliubg/pbcio-panel' } as const
export const PBCIO_REPOSITORY_URL = `https://github.com/${UPDATE_REPOSITORIES.pbcio}`
export const PBCIO_RELEASES_URL = `${PBCIO_REPOSITORY_URL}/releases`
type UpdateProduct = keyof typeof UPDATE_REPOSITORIES
const CACHE_KEY = 'update_check_cache'
const CACHE_TTL_MS = 24 * 60 * 60 * 1000

export type UpdateStatus = 'idle' | 'checking' | 'latest' | 'found' | 'unpublished' | 'error'

export interface UpdateInfo {
  latest: string
  url: string
}

interface UpdateState {
  status: UpdateStatus
  info: UpdateInfo | null
  checkedAt: number
}

const idle: UpdateState = { status: 'idle', info: null, checkedAt: 0 }
const state: Record<UpdateProduct, UpdateState> = { tsp: idle, pbcio: idle }
const listeners = new Set<() => void>()

function setState(product: UpdateProduct, next: Partial<UpdateState>): void {
  state[product] = { ...state[product], ...next }
  listeners.forEach((fn) => fn())
}

function subscribe(fn: () => void): () => void {
  listeners.add(fn)
  return () => {
    listeners.delete(fn)
  }
}

export function getUpdateState(product: UpdateProduct = 'tsp'): UpdateState {
  return state[product]
}

/** 语义版本比较: a<b → -1, 相等 → 0, a>b → 1; 无法解析按 0.0.0 处理 */
export function compareVersion(a: string, b: string): number {
  const parse = (v: string) =>
    (v.trim().replace(/^v/i, '').match(/\d+/g) ?? []).slice(0, 3).map(Number)
  const pa = parse(a)
  const pb = parse(b)
  for (let i = 0; i < 3; i++) {
    const d = (pa[i] ?? 0) - (pb[i] ?? 0)
    if (d !== 0) return Math.sign(d)
  }
  const prerelease = (version: string) => /^v?\d+\.\d+\.\d+-/i.test(version.trim())
  return Number(prerelease(b)) - Number(prerelease(a))
}

interface CacheBlob {
  current: string
  latest: string
  url: string
  found: boolean
  checkedAt: number
}

function cacheKey(product: UpdateProduct): string {
  return product === 'tsp' ? CACHE_KEY : `${CACHE_KEY}:${product}`
}

function readCache(product: UpdateProduct): CacheBlob | null {
  try {
    const raw = localStorage.getItem(cacheKey(product))
    if (!raw) return null
    const v = JSON.parse(raw) as Partial<CacheBlob>
    if (
      typeof v.current !== 'string' ||
      typeof v.latest !== 'string' ||
      typeof v.url !== 'string' ||
      typeof v.found !== 'boolean' ||
      typeof v.checkedAt !== 'number'
    ) {
      return null
    }
    return v as CacheBlob
  } catch {
    return null
  }
}

function writeCache(product: UpdateProduct, blob: CacheBlob): void {
  try {
    localStorage.setItem(cacheKey(product), JSON.stringify(blob))
  } catch {
    // 隐私模式/存储满: 只影响下次启动多一次请求, 可忽略
  }
}

// 优先 api.github.com (官方带 CORS, 浏览器可直连; 未认证限额 60 次/时);
// latest.json 清单 (release.yml 产物) 作兜底 — API 限流或字段变动时仍可取到版本号。
async function fetchLatest(product: UpdateProduct): Promise<UpdateInfo | null> {
  const repository = UPDATE_REPOSITORIES[product]
  let latest = ''
  let url = `https://github.com/${repository}/releases/latest`
  const r = await fetch(`https://api.github.com/repos/${repository}/releases/latest`, {
    cache: 'no-store',
  })
  if (product === 'pbcio' && r.status === 404) return null
  if (r.ok) {
    const rel = await r.json()
    latest = String(rel.tag_name ?? '')
    url = rel.html_url || url
  }
  if (!latest) {
    const m = await fetch(
      `https://github.com/${repository}/releases/latest/download/latest.json`,
      { cache: 'no-store' },
    )
    if (m.ok) {
      const manifest = await m.json()
      latest = String(manifest.tag ?? '')
      url = manifest.notes_url || url
    }
  }
  if (!latest) throw new Error('no release info')
  return { latest, url }
}

const inFlight = new Set<UpdateProduct>()

export async function checkForUpdate(
  current: string,
  opts: { force?: boolean; silent?: boolean; product?: UpdateProduct } = {},
): Promise<void> {
  const product = opts.product ?? 'tsp'
  const cur = current.trim()
  if (!cur || inFlight.has(product)) return
  if (!opts.force) {
    const c = readCache(product)
    if (c && c.current === cur && Date.now() - c.checkedAt < CACHE_TTL_MS) {
      setState(product, {
        status: c.found ? 'found' : 'latest',
        info: { latest: c.latest, url: c.url },
        checkedAt: c.checkedAt,
      })
      return
    }
  }
  inFlight.add(product)
  if (!opts.silent) setState(product, { status: 'checking' })
  const checkedAt = Date.now()
  try {
    const info = await fetchLatest(product)
    if (info === null) {
      setState(product, { status: 'unpublished', info: null, checkedAt })
      return
    }
    const found = compareVersion(cur, info.latest) < 0
    setState(product, { status: found ? 'found' : 'latest', info, checkedAt })
    writeCache(product, { current: cur, latest: info.latest, url: info.url, found, checkedAt })
  } catch {
    // 不落缓存: 下次启动重试 (静默检查每次会话最多一次, 不会打爆限额)。
    // 每小时复检 (silent) 失败时若已亮 NEW, 保留 found 不降级为 error。
    if (!(opts.silent && state[product].status === 'found')) {
      setState(product, { status: 'error', info: null, checkedAt })
    }
  } finally {
    inFlight.delete(product)
  }
}

const autoChecked = new Map<UpdateProduct, string>()
const hourlyStarted = new Set<UpdateProduct>()

/** 每小时静默复检间隔 (ms)。 */
const HOURLY_MS = 60 * 60 * 1000

/**
 * 侧栏与设置页共用的更新检查 hook。
 * 版本号就绪后自动做一次静默检查 (每次会话最多一次);
 * 此后每小时静默复检 (silent+force 绕过 24h 缓存, 捕捉使用期间发布的新版本);
 * `check` 为手动入口, 绕过缓存立即刷新。
 */
export function useUpdateCheck({ product = 'tsp', productVersion = '' }: { product?: UpdateProduct; productVersion?: string } = {}): {
  status: UpdateStatus
  info: UpdateInfo | null
  checkedAt: number
  check: () => void
} {
  const snapshot = useCallback(() => getUpdateState(product), [product])
  const s = useSyncExternalStore(subscribe, snapshot)
  const { data: versionData } = useVersion()
  const current = (product === 'pbcio' ? productVersion : versionData?.version ?? '').trim()
  useEffect(() => {
    if (!current || autoChecked.get(product) === current) return
    autoChecked.set(product, current)
    void checkForUpdate(current, { product })
  }, [current, product])
  // 每小时复检: 模块级单例 (Layout 常驻持有; 多消费者不重复起定时器)
  useEffect(() => {
    if (!current || hourlyStarted.has(product)) return
    hourlyStarted.add(product)
    const id = setInterval(() => {
      void checkForUpdate(current, { force: true, silent: true, product })
    }, HOURLY_MS)
    return () => { clearInterval(id); hourlyStarted.delete(product) }
  }, [current, product])
  const check = useCallback(() => {
    void checkForUpdate(current, { force: true, product })
  }, [current, product])
  return { status: s.status, info: s.info, checkedAt: s.checkedAt, check }
}
