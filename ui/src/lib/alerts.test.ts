import { describe, expect, it } from 'vitest'
import { backoff, mergeAlerts, parseAlert } from './alerts'
import type { Alert } from './types'

const alert = (id: string, at: string, type: Alert['type'] = 'low_stock'): Alert => ({
  alert_id: id,
  type,
  severity: 'warning',
  message: id,
  at,
})

describe('mergeAlerts', () => {
  it('drops an alert_id already shown (history and live stream overlap)', () => {
    const current = [alert('a', '2026-12-03T10:00:00Z')]
    const merged = mergeAlerts(current, [alert('a', '2026-12-03T10:00:00Z'), alert('b', '2026-12-03T10:01:00Z')])
    expect(merged.map((a) => a.alert_id)).toEqual(['b', 'a'])
  })

  it('drops duplicates inside the incoming batch too', () => {
    const merged = mergeAlerts([], [alert('a', '2026-12-03T10:00:00Z'), alert('a', '2026-12-03T10:00:00Z')])
    expect(merged).toHaveLength(1)
  })

  it('keeps the newest first and at most max', () => {
    const incoming = [alert('old', '2026-12-03T09:00:00Z'), alert('new', '2026-12-03T11:00:00Z'), alert('mid', '2026-12-03T10:00:00Z')]
    expect(mergeAlerts([], incoming, 2).map((a) => a.alert_id)).toEqual(['new', 'mid'])
  })

  it('returns the same list when nothing is new (no re-render)', () => {
    const current = [alert('a', '2026-12-03T10:00:00Z')]
    expect(mergeAlerts(current, [alert('a', '2026-12-03T10:00:00Z')])).toBe(current)
  })
})

describe('parseAlert', () => {
  it('keeps only the wanted types', () => {
    const data = JSON.stringify(alert('a', '2026-12-03T10:00:00Z', 'order_spike'))
    expect(parseAlert(data)?.alert_id).toBe('a')
    expect(parseAlert(data, ['low_stock', 'warehouse_saturation'])).toBeNull()
  })

  it('ignores data that is not an alert', () => {
    expect(parseAlert('not json')).toBeNull()
    expect(parseAlert('{"hello":1}')).toBeNull()
  })
})

describe('backoff', () => {
  it('doubles and stops at 30 s', () => {
    expect([0, 1, 2].map((n) => backoff(n, 3000))).toEqual([3000, 6000, 12000])
    expect(backoff(20)).toBe(30_000)
  })
})
