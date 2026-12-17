import { ALERT_LABELS, type AlertCount, type AlertNames, alertText, byDate, bySeverity } from '../lib/alerts'
import { productNamesQuery } from '../lib/catalog'
import { formatDateTime, formatDayTime, formatTime } from '../lib/format'
import type { Alert, WarehouseLine } from '../lib/types'
import type { StreamStatus } from '../hooks/useAlerts'
import { useApi, useGraphql } from '../hooks/useApi'

const SEVERITY: Record<Alert['severity'], { icon: string; label: string }> = {
  critical: { icon: '⛔', label: 'Critique' },
  warning: { icon: '⚠️', label: 'Attention' },
  info: { icon: 'ℹ️', label: 'Info' },
}

const STATUS: Record<StreamStatus, string> = {
  connecting: 'Connexion…',
  live: 'En direct',
  reconnecting: 'Reconnexion…',
  forbidden: 'Non autorisé',
}

export function StreamBadge({ status }: { status: StreamStatus }) {
  return (
    <span className={`stream-badge stream-${status}`} aria-live="polite">
      <span className="stream-dot" aria-hidden /> {STATUS[status]}
    </span>
  )
}

/** Une ligne pour les alertes qui arrivent par dizaines (paniers abandonnés) : combien sont arrivées en direct, et la dernière. */
export function AlertCountLine({ label, count }: { label: string; count: AlertCount | undefined }) {
  if (!count?.last) return null
  return (
    <p className="alert-count">
      <strong>{label}</strong> : {count.live.toLocaleString('fr-FR')} en direct depuis l'ouverture de la page. Dernier à{' '}
      <time dateTime={count.last.at} title={formatDateTime(count.last.at)}>
        {formatTime(count.last.at)}
      </time>{' '}
      : {alertText(count.last)}
    </p>
  )
}

/** Noms des produits (catalogue) et des entrepôts (API Stock) des alertes de stock listées. */
function useAlertNames(alerts: Alert[]): AlertNames {
  const ids = alerts.filter((a) => a.type === 'low_stock').map((a) => Number(a.context?.product_id))
  const products = useGraphql<Record<string, { name: string } | null>>(productNamesQuery(ids))
  const needWarehouses = alerts.some((a) => a.type === 'low_stock' || a.type === 'warehouse_saturation')
  const warehouses = useApi<WarehouseLine[]>(needWarehouses ? '/v1/dashboard/warehouses' : null)
  return {
    product: (id) => products.data?.[`p${id}`]?.name,
    warehouse: (id) => warehouses.data?.find((w) => w.warehouse_id === id)?.warehouse,
  }
}

/**
 * ordre "severity" : alertes critiques d'abord, puis avertissements, puis info ; les plus récentes d'abord dans chaque niveau.
 * ordre "date" : les plus récentes d'abord. Chaque ligne montre son jour et son heure en heure française.
 */
export function AlertList({ alerts, liveIds, order = 'severity' }: { alerts: Alert[]; liveIds: ReadonlySet<string>; order?: 'severity' | 'date' }) {
  const names = useAlertNames(alerts)
  return (
    <ul className="alerts">
      {(order === 'date' ? byDate(alerts) : bySeverity(alerts)).map((alert) => (
        <li key={alert.alert_id} className={`alert alert-${alert.severity} ${liveIds.has(alert.alert_id) ? 'alert-new' : ''}`}>
          <span className="alert-icon" title={SEVERITY[alert.severity].label} aria-label={SEVERITY[alert.severity].label}>
            {SEVERITY[alert.severity].icon}
          </span>
          <div className="alert-body">
            <div className="alert-top">
              <strong>{ALERT_LABELS[alert.type] ?? alert.type}</strong>
              <time dateTime={alert.at} title={formatDateTime(alert.at)}>
                {formatDayTime(alert.at)}
              </time>
            </div>
            <p>{alertText(alert, names)}</p>
            {alert.latency_ms != null && (
              <span className="muted small">détectée en {(alert.latency_ms / 1000).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} s</span>
            )}
          </div>
        </li>
      ))}
    </ul>
  )
}
