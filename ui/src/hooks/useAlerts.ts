import { useEffect, useState } from 'react'
import { ApiError, getJson, readSse } from '../api'
import { type AlertCount, backoff, countAlert, mergeAlerts, parseAlert } from '../lib/alerts'
import type { Alert, AlertType } from '../lib/types'

export type StreamStatus = 'connecting' | 'live' | 'reconnecting' | 'forbidden'

export interface AlertsState {
  alerts: Alert[]
  status: StreamStatus
  error: Error | undefined
  /** alert_id reçus en direct depuis l'ouverture de la page (pour les mettre en évidence) */
  liveIds: ReadonlySet<string>
  /** les `countTypes` : pas dans `alerts`, seulement comptés (reçus en direct) avec la plus récente */
  counts: Partial<Record<AlertType, AlertCount>>
}

/**
 * Dernières alertes (GET /v1/dashboard/alerts) tenues à jour par le flux en direct
 * (GET /v1/dashboard/alerts/stream, Server-Sent Events). Le flux part du dernier offset Kafka,
 * donc après chaque reconnexion l'historique est relu pour combler le trou ; les doublons sont écartés par alert_id.
 * Les `countTypes` (par exemple les paniers abandonnés, nombreux chaque jour) sont comptés au lieu d'être listés, pour ne pas noyer le reste.
 */
export function useAlerts(types?: readonly AlertType[], max = 30, countTypes: readonly AlertType[] = []): AlertsState {
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [status, setStatus] = useState<StreamStatus>('connecting')
  const [error, setError] = useState<Error>()
  const [liveIds, setLiveIds] = useState<ReadonlySet<string>>(new Set())
  const [counts, setCounts] = useState<Partial<Record<AlertType, AlertCount>>>({})
  const typesKey = types?.join(',') ?? ''
  const countKey = countTypes.join(',')

  useEffect(() => {
    const counted = countKey ? (countKey.split(',') as AlertType[]) : []
    const listed = typesKey ? (typesKey.split(',') as AlertType[]) : undefined
    const wanted = listed && [...listed, ...counted]
    const count = (alert: Alert, live: boolean) =>
      setCounts((current) => ({ ...current, [alert.type]: countAlert(current[alert.type], alert, live) }))
    const controller = new AbortController()
    const { signal } = controller
    let attempt = 0

    const loadHistory = async () => {
      // la route filtre un type à la fois : un appel par type voulu
      const paths = listed
        ? listed.map((type) => `/v1/dashboard/alerts?limit=${max}&type=${type}`)
        : [`/v1/dashboard/alerts?limit=${max}`]
      // pour un type compté, seule la plus récente est utile dans l'historique
      const countPaths = counted.map((type) => `/v1/dashboard/alerts?limit=1&type=${type}`)
      const [lists, lasts] = await Promise.all([
        Promise.all(paths.map((path) => getJson<Alert[]>(path, signal))),
        Promise.all(countPaths.map((path) => getJson<Alert[]>(path, signal))),
      ])
      lasts.flat().forEach((alert) => count(alert, false))
      setAlerts((current) =>
        mergeAlerts(current, lists.flat().filter((alert) => !counted.includes(alert.type)), max),
      )
    }

    const sleep = (ms: number) =>
      new Promise<void>((resolve) => {
        const timer = window.setTimeout(resolve, ms)
        signal.addEventListener('abort', () => {
          window.clearTimeout(timer)
          resolve()
        })
      })

    const run = async () => {
      while (!signal.aborted) {
        let retryMs: number | undefined
        try {
          await loadHistory()
          setError(undefined)
          retryMs = await readSse(
            '/v1/dashboard/alerts/stream',
            {
              onOpen: () => {
                setStatus('live')
                attempt = 0
              },
              onEvent: (event) => {
                if (event.event !== 'alert') return
                const alert = parseAlert(event.data, wanted)
                if (!alert) return
                if (counted.includes(alert.type)) {
                  count(alert, true)
                  return
                }
                setAlerts((current) => mergeAlerts(current, [alert], max))
                setLiveIds((ids) => new Set(ids).add(alert.alert_id))
              },
            },
            signal,
          )
        } catch (err) {
          if (signal.aborted) return
          if (err instanceof ApiError && (err.status === 403 || err.status === 401)) {
            setStatus('forbidden')
            setError(err)
            return
          }
          setError(err instanceof Error ? err : new Error(String(err)))
        }
        if (signal.aborted) return
        setStatus('reconnecting')
        await sleep(backoff(attempt++, retryMs ?? 1000))
      }
    }

    void run()
    return () => controller.abort()
  }, [typesKey, countKey, max])

  return { alerts, status, error, liveIds, counts }
}
