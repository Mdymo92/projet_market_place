import { describe, expect, it } from 'vitest'
import { formatCents, todayInParis } from './format'

describe('format', () => {
  it('turns integer cents into euros', () => {
    expect(formatCents(123456).replace(/\s/g, ' ')).toBe('1 234,56 €')
    expect(formatCents(null)).toBe('–')
  })

  it('gives the French day, not the UTC one', () => {
    // 23:30 UTC on 3 December is already 4 December in Paris (UTC+1)
    expect(todayInParis(new Date('2026-12-03T23:30:00Z'))).toBe('2026-12-04')
  })
})
