import { describe, expect, it } from 'vitest'
import { formatDuration, ordersPath, sagaDetailText, sagaDurationMs, sagaGapsMs, sagaStages } from './orders'
import type { OrderStatus, SagaStep } from './types'

const at = (s: number) => new Date(Date.UTC(2026, 11, 6, 12, 0, s)).toISOString()
const step = (name: SagaStep['step'], outcome: SagaStep['outcome'], s = 1): SagaStep => ({ step: name, outcome, detail: null, at: at(s) })
const states = (status: OrderStatus, saga: SagaStep[]) => sagaStages({ status, saga }).map((s) => `${s.step}:${s.state}`)

describe('sagaStages', () => {
  it('paid order: three steps ok, no compensation', () => {
    expect(states('paid', [step('reserve_stock', 'ok'), step('pay', 'ok'), step('confirm', 'ok')])).toEqual([
      'reserve_stock:ok',
      'pay:ok',
      'confirm:ok',
    ])
  })

  it('payment refused: stock released, never confirmed', () => {
    expect(states('payment_failed', [step('reserve_stock', 'ok'), step('pay', 'failed'), step('release_stock', 'compensated')])).toEqual([
      'reserve_stock:ok',
      'pay:failed',
      'release_stock:compensated',
      'confirm:skipped',
    ])
  })

  it('not enough stock: cancelled at the first step', () => {
    expect(states('cancelled', [step('reserve_stock', 'failed')])).toEqual(['reserve_stock:failed', 'pay:skipped', 'confirm:skipped'])
  })

  it('payment service down: the order waits and will be resumed', () => {
    expect(states('pending', [step('reserve_stock', 'ok'), step('pay', 'failed')])).toEqual(['reserve_stock:ok', 'pay:retrying', 'confirm:todo'])
  })

  it('resumed Saga: the last outcome of a step wins, every line is kept', () => {
    const stages = sagaStages({ status: 'paid', saga: [step('reserve_stock', 'ok'), step('pay', 'failed', 2), step('pay', 'ok', 20), step('confirm', 'ok', 21)] })
    expect(stages[1]).toMatchObject({ step: 'pay', state: 'ok' })
    expect(stages[1].entries).toHaveLength(2)
  })
})

describe('saga duration', () => {
  it('from the order to its last step', () => {
    expect(sagaDurationMs({ created_at: at(0), saga: [step('reserve_stock', 'ok', 1), step('confirm', 'ok', 3)] })).toBe(3000)
    expect(sagaDurationMs({ created_at: at(0), saga: [] })).toBeNull()
  })
  it('gap of each line: since the order, then since the line before', () => {
    const ms = (n: number) => new Date(Date.UTC(2026, 11, 6, 12, 0, 0, n)).toISOString()
    const saga: SagaStep[] = [
      { step: 'reserve_stock', outcome: 'ok', at: ms(38) },
      { step: 'pay', outcome: 'ok', at: ms(112) },
      { step: 'confirm', outcome: 'ok', at: ms(151) },
    ]
    const gaps = sagaGapsMs({ created_at: ms(0), saga })
    expect(saga.map((s) => gaps.get(s))).toEqual([38, 74, 39])
  })
  it('formats ms, s and min', () => {
    expect(formatDuration(240)).toBe('240 ms')
    expect(formatDuration(1500)).toBe('1,5 s')
    expect(formatDuration(75_000)).toBe('1 min 15 s')
  })
})

describe('ordersPath', () => {
  it('keeps only the filters set, and a numeric customer id', () => {
    expect(ordersPath({ status: '', customerId: '' }, 50)).toBe('/v1/orders?limit=50')
    expect(ordersPath({ status: 'paid', customerId: ' 36 ' }, 20, '2026-12-06T10:00:00Z')).toBe(
      '/v1/orders?limit=20&status=paid&customer_id=36&before=2026-12-06T10%3A00%3A00Z',
    )
    expect(ordersPath({ status: '', customerId: 'abc' }, 50)).toBe('/v1/orders?limit=50')
  })
})

describe('Saga details in French', () => {
  const name = (id: number) => (id === 42 ? 'Logitech G Pro X' : `Produit ${id}`)

  it('translates each line the orders service writes', () => {
    expect(sagaDetailText('stock committed, order paid')).toBe('stock confirmé, commande payée')
    expect(sagaDetailText('reserved stock put back')).toBe('stock réservé remis en rayon')
    expect(sagaDetailText('payment 812: 2999 cents')).toMatch(/^paiement n° 812 : 29,99\s€$/)
    expect(sagaDetailText('payment 813 refused: amount_above_limit')).toBe('paiement n° 813 refusé : montant au-dessus de 200 €')
    expect(sagaDetailText('stock service unavailable (ConnectError), the Saga will be resumed')).toBe(
      'service du stock indisponible (ConnectError), la Saga reprendra automatiquement',
    )
    expect(sagaDetailText('not enough stock for product 42: asked 5, available 2', name)).toBe(
      'stock insuffisant pour Logitech G Pro X : 5 demandé(s), 2 disponible(s)',
    )
  })

  it('names the products of a reservation', () => {
    expect(sagaDetailText('2 x product 42 in warehouse 3, 1 x product 7 in warehouse 1', name)).toBe(
      '2 × Logitech G Pro X (entrepôt 3), 1 × Produit 7 (entrepôt 1)',
    )
    expect(sagaDetailText('1 x product 42 in warehouse 3 (already reserved, replayed)', name)).toBe(
      '1 × Logitech G Pro X (entrepôt 3) (déjà réservé, rejoué)',
    )
  })

  it('keeps a text it does not know', () => {
    expect(sagaDetailText('something new')).toBe('something new')
    expect(sagaDetailText(null)).toBe('')
  })
})
