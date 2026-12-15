// Tab 2, Commandes: labels and the reading of an order's Saga trace (contracts/openapi/orders.yaml).
// The orders service writes one line per step outcome in orders.saga_log; a step can have several lines
// (stock service down -> "failed", then "ok" once the Saga is resumed).
import { formatCents } from './format'
import type { OrderDetail, OrderStatus, SagaStep, SagaStepName } from './types'

export const STATUS_LABELS: Record<OrderStatus, string> = {
  pending: 'En attente',
  paid: 'Payée',
  preparing: 'En préparation',
  payment_failed: 'Paiement refusé',
  delivered: 'Livrée',
  cancelled: 'Annulée',
}

export const STATUS_TONE: Record<OrderStatus, 'good' | 'warning' | 'critical' | 'neutral'> = {
  pending: 'warning',
  paid: 'good',
  preparing: 'good',
  delivered: 'good',
  payment_failed: 'critical',
  cancelled: 'critical',
}

export const STEP_LABELS: Record<SagaStepName, string> = {
  reserve_stock: 'Réservation du stock',
  pay: 'Paiement',
  release_stock: 'Libération du stock (compensation)',
  confirm: 'Confirmation',
}

export const OUTCOME_LABELS: Record<SagaStep['outcome'], string> = { ok: 'réussi', failed: 'échec', compensated: 'compensé' }

/**
 * ok, failed, compensated: last outcome written for the step.
 * retrying: the step failed because a service was down, the order is still pending and will be resumed.
 * todo: not reached yet on a pending order. skipped: not run, the Saga ended before (stock missing, payment refused).
 */
export type StageState = 'ok' | 'failed' | 'compensated' | 'retrying' | 'todo' | 'skipped'

export interface SagaStage {
  step: SagaStepName
  state: StageState
  entries: SagaStep[]
}

/** The stages of the Saga in their order, with the state of each, from the trace of one order. */
export function sagaStages(order: Pick<OrderDetail, 'status' | 'saga'>): SagaStage[] {
  const steps: SagaStepName[] = ['reserve_stock', 'pay']
  const compensated = order.saga.some((s) => s.step === 'release_stock') || order.status === 'payment_failed'
  if (compensated) steps.push('release_stock')
  steps.push('confirm')

  return steps.map((step) => {
    const entries = order.saga.filter((s) => s.step === step)
    const last = entries.at(-1)
    let state: StageState
    if (!last) state = order.status === 'pending' ? 'todo' : 'skipped'
    else if (last.outcome === 'failed' && order.status === 'pending') state = 'retrying'
    else state = last.outcome
    return { step, state, entries }
  })
}

/** Time from the order to the last step of its Saga, in ms (null without a trace). */
export function sagaDurationMs(order: Pick<OrderDetail, 'created_at' | 'saga'>): number | null {
  const last = order.saga.at(-1)
  if (!last) return null
  return Math.max(0, Date.parse(last.at) - Date.parse(order.created_at))
}

/** For each line of the trace, the ms since the line before it (the first one: since the order was created). */
export function sagaGapsMs(order: Pick<OrderDetail, 'created_at' | 'saga'>): Map<SagaStep, number> {
  const gaps = new Map<SagaStep, number>()
  let previous = Date.parse(order.created_at)
  for (const s of order.saga) {
    const t = Date.parse(s.at)
    gaps.set(s, Math.max(0, t - previous))
    previous = t
  }
  return gaps
}

const SERVICE_FR: Record<string, string> = { stock: 'du stock', payment: 'de paiement', catalog: 'catalogue' }
const REFUSAL_FR: Record<string, string> = { amount_above_limit: 'montant au-dessus de 200 €' }

/**
 * The detail of a Saga line in French. The orders service writes it in English (orders.saga_log, kept as is
 * for the logs and old orders); `productName` gives the name of a product id when the catalog is loaded.
 */
export function sagaDetailText(detail: string | null | undefined, productName: (id: number) => string = (id) => `produit ${id}`): string {
  if (!detail) return ''
  let m: RegExpExecArray | null
  if ((m = /^(\w+) service unavailable \((\w+)\), the Saga will be resumed$/.exec(detail)))
    return `service ${SERVICE_FR[m[1]] ?? m[1]} indisponible (${m[2]}), la Saga reprendra automatiquement`
  if (detail === 'stock committed, order paid') return 'stock confirmé, commande payée'
  if (detail === 'reserved stock put back') return 'stock réservé remis en rayon'
  if ((m = /^payment (\d+): (\d+) cents$/.exec(detail))) return `paiement n° ${m[1]} : ${formatCents(Number(m[2]))}`
  if ((m = /^payment (\d+) refused: (.*)$/.exec(detail))) return `paiement n° ${m[1]} refusé : ${REFUSAL_FR[m[2]] ?? m[2]}`
  if ((m = /^not enough stock for product (\d+): asked (\d+), available (\d+)$/.exec(detail)))
    return `stock insuffisant pour ${productName(Number(m[1]))} : ${m[2]} demandé(s), ${m[3]} disponible(s)`
  if (detail === 'not enough stock') return 'stock insuffisant'
  // "2 x product 42 in warehouse 3, 1 x product 7 in warehouse 1 (already reserved, replayed)"
  const replayed = detail.endsWith(' (already reserved, replayed)')
  const lines = (replayed ? detail.slice(0, -' (already reserved, replayed)'.length) : detail).split(', ')
  const parsed = lines.map((l) => /^(\d+) x product (\d+) in warehouse (\d+)$/.exec(l))
  if (parsed.every((p) => p !== null)) {
    const text = parsed.map((p) => `${p![1]} × ${productName(Number(p![2]))} (entrepôt ${p![3]})`).join(', ')
    return replayed ? `${text} (déjà réservé, rejoué)` : text
  }
  return detail
}

export function formatDuration(ms: number | null): string {
  if (ms == null) return '–'
  if (ms < 1000) return `${Math.round(ms)} ms`
  if (ms < 60_000) return `${(ms / 1000).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} s`
  return `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`
}

export interface OrderFilters {
  status: OrderStatus | ''
  customerId: string
}

/** GET /v1/orders with its filters; `before` is the cursor (created_at of the last order shown). */
export function ordersPath(filters: OrderFilters, limit: number, before?: string): string {
  const q = new URLSearchParams({ limit: String(limit) })
  if (filters.status) q.set('status', filters.status)
  const customer = filters.customerId.trim()
  if (/^\d+$/.test(customer)) q.set('customer_id', customer)
  if (before) q.set('before', before)
  return `/v1/orders?${q}`
}

/** A new Idempotency-Key for each order form: a double click or a retry sends the same key, so one order. */
export function newIdempotencyKey(): string {
  return `ui-${crypto.randomUUID()}`
}
