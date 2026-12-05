import { useCallback, useEffect, useState } from 'react'
import { getJson } from '../api'

export interface ApiState<T> {
  data: T | undefined
  error: Error | undefined
  loading: boolean
  reload: () => void
}

/**
 * GET a route of the API (null path = skip). Refetches when the path changes and every `refreshMs` if given;
 * the last data of the same path stays on screen while a refresh runs.
 */
export function useApi<T>(path: string | null, refreshMs?: number): ApiState<T> {
  // answers are kept with their path: after a change of path (another day) the old figures are not shown
  const [result, setResult] = useState<{ path: string; data?: T; error?: Error }>()
  const [tick, setTick] = useState(0)
  // the request (path + tick) whose answer arrived last: loading while it differs from the current one
  const [doneKey, setDoneKey] = useState<string>()
  const key = `${path}#${tick}`
  const reload = useCallback(() => setTick((n) => n + 1), [])

  useEffect(() => {
    if (path === null) return
    const controller = new AbortController()
    getJson<T>(path, controller.signal)
      .then((body) => setResult({ path, data: body }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        const error = err instanceof Error ? err : new Error(String(err))
        // a failed refresh keeps the last figures of the same path on screen, with the error
        setResult((last) => ({ path, data: last?.path === path ? last.data : undefined, error }))
      })
      .finally(() => {
        if (!controller.signal.aborted) setDoneKey(`${path}#${tick}`)
      })
    return () => controller.abort()
  }, [path, tick])

  useEffect(() => {
    if (path === null || !refreshMs) return
    const timer = window.setInterval(reload, refreshMs)
    return () => window.clearInterval(timer)
  }, [path, refreshMs, reload])

  const current = result?.path === path ? result : undefined
  return { data: current?.data, error: current?.error, loading: path !== null && doneKey !== key, reload }
}
