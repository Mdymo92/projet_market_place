import type { Alert, AlertType } from './types'

/**
 * Add alerts to a list: an alert_id already there is dropped (the history and the live stream overlap,
 * and Kafka can deliver one twice on replay), the result is newest first and capped at `max`.
 */
export function mergeAlerts(current: Alert[], incoming: Alert[], max = 50): Alert[] {
  const seen = new Set(current.map((alert) => alert.alert_id))
  const added = incoming.filter((alert) => {
    if (seen.has(alert.alert_id)) return false
    seen.add(alert.alert_id)
    return true
  })
  if (added.length === 0) return current
  return [...added, ...current].sort((a, b) => Date.parse(b.at) - Date.parse(a.at)).slice(0, max)
}

/** Parse the `data:` of an `event: alert`; null if it is not an alert of the wanted types. */
export function parseAlert(data: string, types?: readonly AlertType[]): Alert | null {
  try {
    const alert = JSON.parse(data) as Alert
    if (typeof alert.alert_id !== 'string' || typeof alert.type !== 'string') return null
    if (types && !types.includes(alert.type)) return null
    return alert
  } catch {
    return null
  }
}

const SEVERITY_RANK: Record<Alert['severity'], number> = { critical: 0, warning: 1, info: 2 }

/** For display: critical first, then warning, then info; newest first inside each level. */
export function bySeverity(alerts: readonly Alert[]): Alert[] {
  return [...alerts].sort(
    (a, b) => SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] || Date.parse(b.at) - Date.parse(a.at),
  )
}

/** Alerts that are counted instead of listed (one line for many): how many arrived live, and the newest. */
export interface AlertCount {
  live: number
  last?: Alert
}

/** Count one alert: `live` only grows for alerts received on the stream, `last` keeps the newest. */
export function countAlert(current: AlertCount | undefined, alert: Alert, live: boolean): AlertCount {
  const count = current ?? { live: 0 }
  const newer = !count.last || Date.parse(alert.at) >= Date.parse(count.last.at)
  if (count.last?.alert_id === alert.alert_id) return count
  return { live: count.live + (live ? 1 : 0), last: newer ? alert : count.last }
}

export const ALERT_LABELS: Record<AlertType, string> = {
  low_stock: 'Stock bas',
  payment_failure: 'Échecs de paiement',
  order_spike: 'Pic de commandes',
  abandoned_cart: 'Panier abandonné',
  warehouse_saturation: 'Entrepôt saturé',
}

/** Next wait before reconnecting the stream: doubles from `base`, at most 30 s. */
export function backoff(attempt: number, base = 1000): number {
  return Math.min(30_000, base * 2 ** attempt)
}

/** For display: newest first (the logistics tab reads its alerts as a log). */
export function byDate(alerts: readonly Alert[]): Alert[] {
  return [...alerts].sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
}

/** Names the alert text can use: products from the catalog, warehouses from the Stock API. */
export interface AlertNames {
  product?: (id: number) => string | undefined
  warehouse?: (id: number) => string | undefined
}

const pct = (rate: number) => Math.round(rate * 100).toLocaleString('fr-FR')

function num(value: unknown): number | undefined {
  const n = typeof value === 'number' ? value : typeof value === 'string' && value.trim() !== '' ? Number(value) : NaN
  return Number.isFinite(n) ? n : undefined
}

// alerts written before the messages were in French (they stay in the lake): same facts, French words
const LEGACY: [RegExp, (...m: string[]) => string][] = [
  [/^(.+) is (\d+) % full$/, (name, p) => `${name} est plein à ${p} %`],
  [/^Customer (\d+) left (\d+) product\(s\) in the cart$/, (c, n) => `Le client ${c} a laissé ${n} produit(s) dans son panier`],
  [/^(\d+) checkouts and orders in one minute \(threshold (\d+)\)$/, (n, t) => `${n} passages en caisse et commandes en une minute (seuil ${t})`],
  [/^(\d+) % of payments failed in one minute \((\d+) of (\d+)\)$/, (p, f, n) => `${p} % des paiements ont échoué en une minute (${f} sur ${n})`],
  [/^Product (\d+): (-?\d+) left in warehouse (\d+)$/, (p, q, w) => `Produit ${p} : plus que ${q} en stock dans l'entrepôt ${w}`],
]

/**
 * The text of an alert in French, with the product and warehouse names when they are known.
 * Stock and warehouse alerts are rebuilt from their context (ids, quantities); the others keep the
 * message of spark-alerts, translated if it is an old English one.
 */
export function alertText(alert: Alert, names: AlertNames = {}): string {
  const ctx = alert.context ?? {}
  const warehouseId = num(ctx.warehouse_id)
  const warehouse = warehouseId === undefined ? undefined : names.warehouse?.(warehouseId)
  if (alert.type === 'low_stock') {
    const productId = num(ctx.product_id)
    const left = num(ctx.quantity_after)
    if (productId !== undefined && left !== undefined) {
      const product = names.product?.(productId) ?? `Produit ${productId}`
      const where = `l'entrepôt ${warehouse ?? warehouseId ?? '?'}`
      if (left <= 0) return `${product} : rupture de stock dans ${where}`
      return `${product} : plus que ${left} unité${left > 1 ? 's' : ''} en stock dans ${where}`
    }
  }
  if (alert.type === 'warehouse_saturation') {
    const rate = num(ctx.fill_rate)
    const name = warehouse ?? /^(.+?) (?:is|est plein à) \d+ %/.exec(alert.message)?.[1]
    if (rate !== undefined && name) return `${name} est plein à ${pct(rate)} %`
  }
  for (const [pattern, french] of LEGACY) {
    const m = pattern.exec(alert.message)
    if (m) return french(...m.slice(1))
  }
  return alert.message
}
