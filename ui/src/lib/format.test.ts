import { describe, expect, it } from 'vitest'
import { formatCents, formatDateTime, formatDayTime, formatGrams, formatTimeMs, todayInParis } from './format'

describe('format', () => {
  it('turns integer cents into euros', () => {
    expect(formatCents(123456).replace(/\s/g, ' ')).toBe('1 234,56 €')
    expect(formatCents(null)).toBe('–')
  })

  it('shows the milliseconds of a time, in French time', () => {
    // l'API envoie des microsecondes (timestamptz) : le navigateur garde les ms
    expect(formatTimeMs('2026-12-14T13:05:56.040123+00:00')).toBe('14:05:56.040')
    expect(formatTimeMs(null)).toBe('–')
  })

  it('gives the French day, not the UTC one', () => {
    // 23:30 UTC le 3 décembre, c'est déjà le 4 décembre à Paris (UTC+1)
    expect(todayInParis(new Date('2026-12-03T23:30:00Z'))).toBe('2026-12-04')
  })
})

describe('dates without an offset', () => {
  it('reads them as UTC (MongoDB gives naive UTC datetimes), shown in French time', () => {
    expect(formatDateTime('2026-12-15T10:05:00')).toBe(formatDateTime('2026-12-15T10:05:00Z'))
    expect(formatDateTime('2026-12-15T10:05:00.123456')).toContain('11:05')
    expect(formatDateTime('2026-12-15T10:05:00+00:00')).toContain('11:05')
  })

  it('gives an alert its day and time', () => {
    expect(formatDayTime('2026-12-15T09:03:00Z')).toBe('15/12 10:03')
  })
})

describe('formatGrams', () => {
  it('uses a decimal comma and no useless decimals', () => {
    expect(formatGrams(121.6)).toBe('121,6 g')
    expect(formatGrams(93.5)).toBe('93,5 g')
    expect(formatGrams(76)).toBe('76 g')
    expect(formatGrams(null)).toBe('–')
  })
})
