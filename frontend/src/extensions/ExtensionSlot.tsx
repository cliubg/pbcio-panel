import type { ComponentType } from 'react'
import type { FrontendSlotContextMap, FrontendSlotName } from './types'
import { getFrontendSlotRegistrations } from './registry'
import { ExtensionBoundary } from './ExtensionBoundary'

type Props<K extends FrontendSlotName> = {
  name: K
  context: FrontendSlotContextMap[K]
  compact?: boolean
  extensionId?: string
}

export function ExtensionSlot<K extends FrontendSlotName>({ name, context, compact, extensionId }: Props<K>) {
  const registrations = getFrontendSlotRegistrations(name).filter(item => !extensionId || item.extensionId === extensionId)
  if (registrations.length === 0) return null
  return registrations.map(registration => {
    // Registrations were selected by this exact slot name; preserve the context correlation.
    const SlotComponent = registration.component as ComponentType<FrontendSlotContextMap[K]>
    return (
      <ExtensionBoundary
        key={`${registration.extensionId}:${registration.id}`}
        extensionId={registration.extensionId}
        compact={compact}
      >
        <SlotComponent {...context} />
      </ExtensionBoundary>
    )
  })
}
