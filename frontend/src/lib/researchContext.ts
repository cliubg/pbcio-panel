import { useSyncExternalStore } from 'react'
import type { AssistantContext } from '@/custom/assistant/client'

export interface ResearchContext extends AssistantContext {
  route: string
}

let current: ResearchContext | null = null
const listeners = new Set<() => void>()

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
