import { describe, expect, it } from 'vitest'
import { formatCents, formatTimeMs, todayInParis } from './format'

describe('format', () => {
  it('turns integer cents into euros', () => {
    expect(formatCents(123456).replace(/\s/g, ' ')).toBe('1 234,56 €')
    expect(formatCents(null)).toBe('–')
  })

  it('shows the milliseconds of a time, in French time', () => {
    // the API sends microseconds (timestamptz): the browser keeps the ms
    expect(formatTimeMs('2026-12-14T13:05:56.040123+00:00')).toBe('14:05:56.040')
    expect(formatTimeMs(null)).toBe('–')
  })

  it('gives the French day, not the UTC one', () => {
    // 23:30 UTC on 3 December is already 4 December in Paris (UTC+1)
    expect(todayInParis(new Date('2026-12-03T23:30:00Z'))).toBe('2026-12-04')
  })
})
