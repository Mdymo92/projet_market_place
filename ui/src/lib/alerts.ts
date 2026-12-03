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
