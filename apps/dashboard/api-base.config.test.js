/**
 * Tests for the build-time API base decision.
 *
 * These exist because a single mistyped character in a hosting-dashboard
 * variable took production login down, and every other check passed while it
 * did: CI was green, the bundle built cleanly, and the backend health endpoint
 * returned 200 -- all of them using the correct hostname. Only the compiled
 * bundle held the wrong one.
 */
import { describe, expect, it } from 'vitest'
import { CANONICAL_API, INTENTIONAL_FLAG, resolveBuildApiBase } from './api-base.config.js'

// The exact hostname of the live service. Pinned as a literal so a typo in the
// source constant fails here rather than in production: 'fii' is two i's, and
// 'fli' (lowercase L) is a different, non-existent service.
const CANONICAL = 'https://growguide-api-9fii.onrender.com'
const TYPO = 'https://growguide-api-9fli.onrender.com'

describe('canonical API constant', () => {
  it('is the verified production hostname, character for character', () => {
    expect(CANONICAL_API).toBe(CANONICAL)
  })

  it('is not the mistyped variant that caused the outage', () => {
    expect(CANONICAL_API).not.toBe(TYPO)
    // The two differ only here, which is why review missed it.
    expect(CANONICAL_API).toContain('9fii')
    expect(CANONICAL_API).not.toContain('9fli')
  })
})

describe('resolveBuildApiBase', () => {
  it('compiles no base when nothing is configured, leaving the runtime fallback', () => {
    const { apiBase, warning } = resolveBuildApiBase({})
    expect(apiBase).toBe('')
    expect(warning).toBeNull()
  })

  it('accepts the canonical API without complaint', () => {
    const { apiBase, warning, source } = resolveBuildApiBase({
      VITE_API_BASE_URL: CANONICAL,
    })
    expect(apiBase).toBe(CANONICAL)
    expect(warning).toBeNull()
    expect(source).toBe('matches-canonical')
  })

  it('tolerates a trailing slash rather than treating it as a mismatch', () => {
    const { apiBase, source } = resolveBuildApiBase({
      VITE_API_BASE_URL: `${CANONICAL}/`,
    })
    expect(apiBase).toBe(CANONICAL)
    expect(source).toBe('matches-canonical')
  })

  it('REJECTS the mistyped hostname and falls back to the canonical host', () => {
    // The regression this file exists for.
    const { apiBase, warning, source } = resolveBuildApiBase({
      VITE_API_BASE_URL: TYPO,
    })
    expect(apiBase).toBe('')
    expect(source).toBe('rejected-mismatch')
    expect(warning).toContain(TYPO)
    expect(warning).toContain(CANONICAL)
  })

  it('rejects any unannounced divergence, not just this one typo', () => {
    const { apiBase, source } = resolveBuildApiBase({
      VITE_API_BASE_URL: 'https://some-other-api.example.test',
    })
    expect(apiBase).toBe('')
    expect(source).toBe('rejected-mismatch')
  })

  it('still allows a deliberate repoint when the intent is declared', () => {
    // Flexibility is preserved; it just has to be stated, which a typo never is.
    const { apiBase, source, warning } = resolveBuildApiBase({
      VITE_API_BASE_URL: 'https://staging-api.example.test',
      [INTENTIONAL_FLAG]: 'true',
    })
    expect(apiBase).toBe('https://staging-api.example.test')
    expect(source).toBe('intentional-override')
    expect(warning).toContain('because')
  })

  it('does not accept a flag value other than exactly "true"', () => {
    for (const value of ['1', 'yes', 'TRUE', '']) {
      const { source } = resolveBuildApiBase({
        VITE_API_BASE_URL: TYPO,
        [INTENTIONAL_FLAG]: value,
      })
      expect(source).toBe('rejected-mismatch')
    }
  })
})
