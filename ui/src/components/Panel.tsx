import type { ReactNode } from 'react'
import { ApiError, GraphqlError } from '../api'
import { frenchCode, frenchMessage } from '../lib/errors'

interface PanelProps {
  title: string
  subtitle?: ReactNode
  actions?: ReactNode
  error?: Error
  loading?: boolean
  empty?: boolean
  emptyText?: string
  children?: ReactNode
  className?: string
}

/** Une carte avec son titre et les états chargement / erreur / 403 / vide des données qu'elle contient. */
export function Panel({ title, subtitle, actions, error, loading, empty, emptyText, children, className }: PanelProps) {
  let body: ReactNode = children
  if (error && empty) body = <ErrorText error={error} />
  else if (loading && empty) body = <p className="muted">Chargement…</p>
  else if (empty) body = <p className="muted">{emptyText ?? 'Aucune donnée.'}</p>
  return (
    <section className={`panel ${className ?? ''}`}>
      <header className="panel-head">
        <div>
          <h2>{title}</h2>
          {subtitle && <p className="muted small">{subtitle}</p>}
        </div>
        {actions && <div className="panel-actions">{actions}</div>}
      </header>
      {error && !empty && <ErrorText error={error} />}
      {body}
    </section>
  )
}

export function ErrorText({ error }: { error: Error }) {
  const status = error instanceof ApiError ? error.status : 0
  const code = error instanceof GraphqlError ? error.code : undefined
  const text =
    code === 'NOT_IMPLEMENTED'
      ? `Pas encore disponible dans le service catalogue (${frenchMessage(error.message)}).`
      : code && status !== 403
        ? `${frenchCode(code)} : ${frenchMessage(error.message)}`
        : status === 403
      ? "Votre rôle ne permet pas de voir ces données."
      : status === 503
        ? 'Service momentanément indisponible, nouvel essai automatique.'
        : status === 0 || error.name === 'TypeError'
          ? 'Passerelle injoignable (Kong, http://localhost:8000).'
          : `Erreur ${status} : ${frenchMessage(error.message)}`
  return (
    <p className={`notice ${status === 403 ? 'notice-forbidden' : 'notice-error'}`} role="alert">
      {text}
    </p>
  )
}
