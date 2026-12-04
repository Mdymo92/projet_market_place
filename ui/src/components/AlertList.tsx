import { ALERT_LABELS, type AlertCount, bySeverity } from '../lib/alerts'
import { formatDateTime, formatTime } from '../lib/format'
import type { Alert } from '../lib/types'
import type { StreamStatus } from '../hooks/useAlerts'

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

/** One line for alerts that come by the dozen (abandoned carts): how many arrived live, and the last one. */
export function AlertCountLine({ label, count }: { label: string; count: AlertCount | undefined }) {
  if (!count?.last) return null
  return (
    <p className="alert-count">
      <strong>{label}</strong> : {count.live.toLocaleString('fr-FR')} en direct depuis l'ouverture de la page. Dernier à{' '}
      <time dateTime={count.last.at} title={formatDateTime(count.last.at)}>
        {formatTime(count.last.at)}
      </time>{' '}
      : {count.last.message}
    </p>
  )
}

/** Critical alerts first, then warnings, then info; newest first inside each level. */
export function AlertList({ alerts, liveIds }: { alerts: Alert[]; liveIds: ReadonlySet<string> }) {
  return (
    <ul className="alerts">
      {bySeverity(alerts).map((alert) => (
        <li key={alert.alert_id} className={`alert alert-${alert.severity} ${liveIds.has(alert.alert_id) ? 'alert-new' : ''}`}>
          <span className="alert-icon" title={SEVERITY[alert.severity].label} aria-label={SEVERITY[alert.severity].label}>
            {SEVERITY[alert.severity].icon}
          </span>
          <div className="alert-body">
            <div className="alert-top">
              <strong>{ALERT_LABELS[alert.type] ?? alert.type}</strong>
              <time dateTime={alert.at} title={formatDateTime(alert.at)}>
                {formatTime(alert.at)}
              </time>
            </div>
            <p>{alert.message}</p>
            {alert.latency_ms != null && (
              <span className="muted small">détectée en {(alert.latency_ms / 1000).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} s</span>
            )}
          </div>
        </li>
      ))}
    </ul>
  )
}
