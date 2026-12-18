// Onglet 2, Commandes : libellés et lecture de la trace du Saga d'une commande (contracts/openapi/orders.yaml).
// Le service commandes écrit une ligne par résultat d'étape dans orders.saga_log ; une étape peut avoir plusieurs lignes
// (service stock tombé -> "failed", puis "ok" une fois le Saga repris).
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
 * ok, failed, compensated : dernier résultat écrit pour l'étape.
 * retrying : l'étape a échoué parce qu'un service était tombé, la commande est encore pending et sera reprise.
 * todo : pas encore atteinte sur une commande pending. skipped : pas lancée, le Saga s'est terminé avant (stock manquant, paiement refusé).
 */
export type StageState = 'ok' | 'failed' | 'compensated' | 'retrying' | 'todo' | 'skipped'

export interface SagaStage {
  step: SagaStepName
  state: StageState
  entries: SagaStep[]
}

/** Les étapes du Saga dans leur ordre, avec l'état de chacune, à partir de la trace d'une commande. */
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

/** Temps entre la commande et la dernière étape de son Saga, en ms (null sans trace). */
export function sagaDurationMs(order: Pick<OrderDetail, 'created_at' | 'saga'>): number | null {
  const last = order.saga.at(-1)
  if (!last) return null
  return Math.max(0, Date.parse(last.at) - Date.parse(order.created_at))
}

/** Pour chaque ligne de la trace, les ms depuis la ligne précédente (la première : depuis la création de la commande). */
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
 * Le détail d'une ligne du Saga en français. Le service commandes l'écrit en anglais (orders.saga_log, gardé tel quel
 * pour les logs et les anciennes commandes) ; `productName` donne le nom d'un id produit quand le catalogue est chargé.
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
  // "2 x produit 42 dans l'entrepôt 3, 1 x produit 7 dans l'entrepôt 1 (déjà réservé, rejoué)\"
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

/** GET /v1/orders avec ses filtres ; `before` est le curseur (created_at de la dernière commande affichée). */
export function ordersPath(filters: OrderFilters, limit: number, before?: string): string {
  const q = new URLSearchParams({ limit: String(limit) })
  if (filters.status) q.set('status', filters.status)
  const customer = filters.customerId.trim()
  if (/^\d+$/.test(customer)) q.set('customer_id', customer)
  if (before) q.set('before', before)
  return `/v1/orders?${q}`
}

/** Une nouvelle Idempotency-Key pour chaque formulaire de commande : un double clic ou une nouvelle tentative envoie la même clé, donc une seule commande. */
export function newIdempotencyKey(): string {
  return `ui-${crypto.randomUUID()}`
}
