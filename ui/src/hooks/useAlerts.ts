import { useEffect, useState } from 'react'
import { ApiError, getJson, readSse } from '../api'
import { backoff, mergeAlerts, parseAlert } from '../lib/alerts'
import type { Alert, AlertType } from '../lib/types'

export type StreamStatus = 'connecting' | 'live' | 'reconnecting' | 'forbidden'

export interface AlertsState {
  alerts: Alert[]
  status: StreamStatus
  error: Error | undefined
  /** alert_ids received live since the page opened (to highlight them) */
  liveIds: ReadonlySet<string>
}

/**
 * Latest alerts (GET /v1/dashboard/alerts) kept up to date by the live stream
 * (GET /v1/dashboard/alerts/stream, Server-Sent Events). The stream starts at the latest Kafka offset,
 * so after each reconnection the history is read again to fill the gap; duplicates are dropped by alert_id.
 */
export function useAlerts(types?: readonly AlertType[], max = 30): AlertsState {
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [status, setStatus] = useState<StreamStatus>('connecting')
  const [error, setError] = useState<Error>()
  const [liveIds, setLiveIds] = useState<ReadonlySet<string>>(new Set())
  const typesKey = types?.join(',') ?? ''

  useEffect(() => {
    const wanted = typesKey ? (typesKey.split(',') as AlertType[]) : undefined
    const controller = new AbortController()
    const { signal } = controller
    let attempt = 0

    const loadHistory = async () => {
      // the route filters one type at a time: one call per wanted type
      const paths = wanted
        ? wanted.map((type) => `/v1/dashboard/alerts?limit=${max}&type=${type}`)
        : [`/v1/dashboard/alerts?limit=${max}`]
      const lists = await Promise.all(paths.map((path) => getJson<Alert[]>(path, signal)))
      setAlerts((current) => mergeAlerts(current, lists.flat(), max))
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
  }, [typesKey, max])

  return { alerts, status, error, liveIds }
}
