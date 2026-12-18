import { describe, expect, it } from 'vitest'
import { alertText, backoff, byDate, bySeverity, countAlert, mergeAlerts, parseAlert } from './alerts'
import type { Alert } from './types'

const alert = (id: string, at: string, type: Alert['type'] = 'low_stock', severity: Alert['severity'] = 'warning'): Alert => ({
  alert_id: id,
  type,
  severity,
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

describe('bySeverity', () => {
  it('puts critical first, then warning, then info, newest first inside each level', () => {
    const list = [
      alert('cart-new', '2026-12-04T10:40:00Z', 'abandoned_cart', 'info'),
      alert('stock-old', '2026-12-04T09:00:00Z', 'low_stock', 'warning'),
      alert('spike', '2026-12-04T10:00:00Z', 'order_spike', 'critical'),
      alert('stock-new', '2026-12-04T10:30:00Z', 'low_stock', 'warning'),
    ]
    expect(bySeverity(list).map((a) => a.alert_id)).toEqual(['spike', 'stock-new', 'stock-old', 'cart-new'])
    expect(list[0].alert_id).toBe('cart-new') // l'entrée n'est pas modifiée
  })
})

describe('countAlert', () => {
  it('counts only live alerts and keeps the newest', () => {
    let count = countAlert(undefined, alert('h', '2026-12-04T09:00:00Z', 'abandoned_cart'), false)
    expect(count).toEqual({ live: 0, last: expect.objectContaining({ alert_id: 'h' }) })
    count = countAlert(count, alert('a', '2026-12-04T10:00:00Z', 'abandoned_cart'), true)
    count = countAlert(count, alert('b', '2026-12-04T10:05:00Z', 'abandoned_cart'), true)
    expect(count.live).toBe(2)
    expect(count.last?.alert_id).toBe('b')
  })

  it('does not count the same alert twice (history and stream overlap)', () => {
    const once = countAlert(undefined, alert('a', '2026-12-04T10:00:00Z', 'abandoned_cart'), true)
    expect(countAlert(once, alert('a', '2026-12-04T10:00:00Z', 'abandoned_cart'), true)).toBe(once)
  })
})

describe('alert text', () => {
  const base = { severity: 'warning', at: '2026-12-15T09:00:00Z' } as const
  const names = { product: (id: number) => (id === 42 ? 'Logitech G Pro X' : undefined), warehouse: (id: number) => (id === 3 ? 'Marseille Vitrolles' : undefined) }

  it('names the product and the warehouse of a low stock alert', () => {
    const alert = { ...base, alert_id: 'a', type: 'low_stock', message: "Produit 42 : plus que 3 en stock dans l'entrepôt 3", context: { product_id: 42, warehouse_id: 3, quantity_after: 3 } } as const
    expect(alertText(alert, names)).toBe("Logitech G Pro X : plus que 3 unités en stock dans l'entrepôt Marseille Vitrolles")
    expect(alertText(alert)).toBe("Produit 42 : plus que 3 unités en stock dans l'entrepôt 3")
  })

  it('says out of stock instead of "plus que 0", context values as text too (live stream)', () => {
    const alert = { ...base, alert_id: 'b', type: 'low_stock', message: '', context: { product_id: '42', warehouse_id: '3', quantity_after: '0' } } as const
    expect(alertText(alert, names)).toBe("Logitech G Pro X : rupture de stock dans l'entrepôt Marseille Vitrolles")
  })

  it('writes an old English saturation alert in French', () => {
    const alert = { ...base, alert_id: 'c', type: 'warehouse_saturation', message: 'Marseille Vitrolles is 93 % full', context: { warehouse_id: 3, fill_rate: 0.93 } } as const
    expect(alertText(alert)).toBe('Marseille Vitrolles est plein à 93 %')
    expect(alertText({ ...alert, context: null })).toBe('Marseille Vitrolles est plein à 93 %')
  })

  it('translates the other old English messages and keeps French ones', () => {
    const cart = { ...base, alert_id: 'd', type: 'abandoned_cart', message: 'Customer 36 left 2 product(s) in the cart' } as const
    expect(alertText(cart)).toBe('Le client 36 a laissé 2 produit(s) dans son panier')
    const spike = { ...base, alert_id: 'e', type: 'order_spike', message: '750 checkouts and orders in one minute (threshold 200)' } as const
    expect(alertText(spike)).toBe('750 passages en caisse et commandes en une minute (seuil 200)')
    expect(alertText({ ...spike, message: 'déjà en français' })).toBe('déjà en français')
  })

  it('sorts by date, newest first', () => {
    const at = (id: string, t: string) => ({ ...base, alert_id: id, type: 'low_stock', message: '', at: t }) as const
    expect(byDate([at('old', '2026-12-15T08:00:00Z'), at('new', '2026-12-15T10:00:00Z')]).map((a) => a.alert_id)).toEqual(['new', 'old'])
  })
})
