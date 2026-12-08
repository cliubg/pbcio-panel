import { compareByDefaultNav, defaultNavIndex } from './navOrder'

export type NavPage = { type: 'page'; id: string }
export type NavGroup = { type: 'group'; id: string; label: string; children: NavNode[] }
export type NavNode = NavPage | NavGroup
export type NavLayout = { v: 1; items: NavNode[] }

export const canonicalNavId = (id: string) => id.startsWith('/') ? id : `/analysis/${id}`
export const navPageIds = (node: NavNode): string[] => node.type === 'group' ? node.children.flatMap(navPageIds) : [node.id]

export type NavRecord = { node: NavNode; parentId: string | null; depth: number; ancestors: string[]; labels: string[] }
export function navRecords(layout: NavLayout): NavRecord[] {
  const output: NavRecord[] = []
  const visit = (nodes: NavNode[], ancestors: string[], labels: string[]) => {
    for (const node of nodes) {
      output.push({ node, parentId: ancestors.at(-1) ?? null, depth: ancestors.length, ancestors, labels })
      if (node.type === 'group') visit(node.children, [...ancestors, node.id], [...labels, node.label])
    }
  }
  visit(layout.items, [], [])
  return output
}

export function navGroupPath(layout: NavLayout, path: string): string[] {
  return navRecords(layout).filter(({ node }) => node.type === 'page' && (path === node.id || (node.id !== '/' && path.startsWith(node.id + '/'))))
    .sort((a, b) => b.node.id.length - a.node.id.length)[0]?.ancestors ?? []
}

export function mapNavLayout(layout: NavLayout, transform: (node: NavNode) => NavNode): NavLayout {
  const visit = (nodes: NavNode[]): NavNode[] => nodes.map(node => transform(node.type === 'group' ? { ...node, children: visit(node.children) } : { ...node }))
  return { ...layout, items: visit(layout.items) }
}

/** 保留离线插件引用，运行时显隐另行过滤；新页面补在顶层。 */
export function resolveNavLayout(
  layout: NavLayout | null | undefined, entries: readonly { id: string }[], legacyOrder: readonly string[] = [],
): NavLayout {
  // 设置由侧栏底部固定入口承载，兼容忽略旧布局里的可移动引用。
  const seen = new Set<string>(['/', '/settings'])
  const items: NavNode[] = []
  if (layout?.v === 1 && Array.isArray(layout.items)) {
    const groups = new Set<string>()
    const normalize = (nodes: NavNode[], depth = 0): NavNode[] => nodes.flatMap<NavNode>(node => {
      if (node.type === 'group') {
        const children = normalize(node.children, depth + 1)
        if (depth >= 2 || groups.has(node.id)) return children
        groups.add(node.id)
        return [{ ...node, children }]
      } else if (!seen.has(node.id)) {
        seen.add(node.id)
        return [{ ...node }]
      }
      return []
    })
    items.push(...normalize(layout.items))
  } else {
    for (const raw of legacyOrder) {
      const id = canonicalNavId(raw)
      if (seen.has(id)) continue
      seen.add(id)
      items.push({ type: 'page', id })
    }
  }
  const missing = entries.filter(x => !seen.has(x.id)).sort((a, b) => compareByDefaultNav(a.id, b.id))
  for (const entry of missing) {
    if (seen.has(entry.id)) continue
    const node: NavPage = { type: 'page', id: entry.id }
    // 已分组时只在顶层追加；旧平铺配置沿用默认位置补齐规则。
    const di = defaultNavIndex(entry.id)
    let anchor = -1
    if (!layout && Number.isFinite(di)) {
      for (let i = di - 1; i >= 0 && anchor < 0; i--) {
        anchor = items.findIndex(x => x.type === 'page' && defaultNavIndex(x.id) === i)
      }
    }
    if (anchor >= 0) items.splice(anchor + 1, 0, node)
    else items.push(node)
    seen.add(entry.id)
  }
  return { v: 1, items: [{ type: 'page', id: '/' }, ...items] }
}

export function visibleNavLayout(
  layout: NavLayout, entries: readonly { id: string; visible?: boolean }[], hidden: readonly string[],
): NavLayout {
  const hiddenIds = new Set(hidden.map(canonicalNavId))
  hiddenIds.delete('/')
  const visibleIds = new Set(entries.filter(x => x.visible !== false && !hiddenIds.has(x.id)).map(x => x.id))
  const visible = (nodes: NavNode[]): NavNode[] => nodes.flatMap<NavNode>(node => {
    if (node.type === 'page') {
      return visibleIds.has(node.id) ? [node] : []
    } else {
      const children = visible(node.children)
      return children.length || node.children.length === 0 ? [{ ...node, children }] : []
    }
  })
  return { v: 1, items: visible(layout.items) }
}

export function moveNavPage(layout: NavLayout, id: string, groupId: string | null, beforeId?: string): NavLayout {
  if (navRecords(layout).find(x => x.node.id === id)?.node.type !== 'page') return layout
  return moveNavNode(layout, id, groupId, beforeId)
}

export function moveNavNode(layout: NavLayout, id: string, groupId: string | null, beforeId?: string): NavLayout {
  const records = navRecords(layout)
  const current = records.find(x => x.node.id === id)
  if (id === '/' || !current) return layout
  const target = records.find(x => x.node.id === groupId)
  if (groupId !== null && (!target || target.node.type !== 'group' || groupId === id || target.ancestors.includes(id))) return layout
  const remove = (nodes: NavNode[]): NavNode[] => nodes.filter(x => x.id !== id).map(node => node.type === 'group' ? { ...node, children: remove(node.children) } : { ...node })
  const result: NavLayout = { ...layout, items: remove(layout.items) }
  const moving = mapNavLayout({ v: 1, items: [current.node] }, node => node).items[0]
  if (groupId === null) {
    const index = beforeId ? result.items.findIndex(x => x.id === beforeId) : -1
    result.items.splice(index >= 0 ? Math.max(1, index) : result.items.length, 0, moving)
  } else {
    const group = navRecords(result).find(x => x.node.id === groupId)!.node as NavGroup
    const index = beforeId ? group.children.findIndex(x => x.id === beforeId) : -1
    group.children.splice(index >= 0 ? index : group.children.length, 0, moving)
  }
  if (navRecords(result).some(x => x.depth > 2 || (x.node.type === 'group' && x.depth > 1))) return layout
  return result
}

export function dissolveNavGroup(layout: NavLayout, id: string): NavLayout {
  const visit = (nodes: NavNode[]): NavNode[] => nodes.flatMap<NavNode>(node => node.type !== 'group' ? [node]
    : node.id === id ? node.children : [{ ...node, children: visit(node.children) }])
  return { v: 1, items: visit(layout.items) }
}
