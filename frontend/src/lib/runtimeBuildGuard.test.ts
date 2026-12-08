/** @vitest-environment jsdom */
import { beforeEach, describe, expect, it } from 'vitest'
import {
  consumeBuildReloadAttempt,
  frontendBuildIdFromDocument,
  runtimeBuildChanged,
} from './runtimeBuildGuard'

describe('runtime build guard', () => {
  beforeEach(() => {
    document.head.innerHTML = ''
    window.sessionStorage.clear()
  })

  it('reads the build identity injected into the no-store document', () => {
    document.head.innerHTML = '<meta name="pbcio-build-id" content=" abc123 ">'
    expect(frontendBuildIdFromDocument()).toBe('abc123')
  })

  it('does not refresh for the same build or development identities', () => {
    expect(runtimeBuildChanged('abc123', 'abc123')).toBe(false)
    expect(runtimeBuildChanged('source-development', 'abc123')).toBe(false)
    expect(runtimeBuildChanged('', 'abc123')).toBe(false)
    expect(runtimeBuildChanged('abc123', 'def456')).toBe(true)
  })

  it('allows one refresh attempt for each observed build pair', () => {
    expect(consumeBuildReloadAttempt('abc123', 'def456')).toBe(true)
    expect(consumeBuildReloadAttempt('abc123', 'def456')).toBe(false)
    expect(consumeBuildReloadAttempt('abc123', 'ghi789')).toBe(true)
  })
})
