import { useEffect, useRef, useSyncExternalStore } from 'react'
import { useLocation } from 'react-router-dom'
import type { AssistantContext } from '@/custom/assistant/client'

export interface ResearchContext extends AssistantContext {
  route: string
}

let current: ResearchContext | null = null
const listeners = new Set<() => void>()
const pageContexts = new Map<symbol, { context: ResearchContext; priority: number; order: number }>()
let contextOrder = 0

export function setResearchContext(value: ResearchContext | null) {
  current = value
  listeners.forEach(listener => listener())
}

export function getResearchContext() { return current }

export function subscribeResearchContext(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function useResearchContext() {
  return useSyncExternalStore(subscribeResearchContext, getResearchContext, getResearchContext)
}

function publishPageContext() {
  const selected = [...pageContexts.values()].sort((a, b) => b.priority - a.priority || b.order - a.order)[0]
  setResearchContext(selected?.context ?? null)
}

export function usePageContext(context: AssistantContext, enabled = true, priority = 1) {
  const { pathname } = useLocation()
  const owner = useRef(Symbol('page-context'))
  const serialized = JSON.stringify(context)
  useEffect(() => {
    if (!enabled) return
    const key = owner.current
    pageContexts.set(key, {
      context: { ...JSON.parse(serialized), route: pathname },
      priority, order: ++contextOrder,
    })
    publishPageContext()
    return () => { pageContexts.delete(key); publishPageContext() }
  }, [serialized, pathname, enabled, priority])
}
