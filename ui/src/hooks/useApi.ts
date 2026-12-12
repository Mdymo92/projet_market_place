import { useCallback, useEffect, useRef, useState } from 'react'
import { getJson, graphql } from '../api'

export interface ApiState<T> {
  data: T | undefined
  error: Error | undefined
  loading: boolean
  reload: () => void
}

/**
 * Load data with `fetcher` (null key = skip). Refetches when the key changes and every `refreshMs` if given;
 * the last data of the same key stays on screen while a refresh runs. The key says what is asked: the fetcher
 * of the latest render is used, but only a new key (or reload) starts a new request.
 */
export function useQuery<T>(key: string | null, fetcher: (signal: AbortSignal) => Promise<T>, refreshMs?: number): ApiState<T> {
  // answers are kept with their key: after a change of key (another day) the old figures are not shown
  const [result, setResult] = useState<{ key: string; data?: T; error?: Error }>()
  const [tick, setTick] = useState(0)
  // the request (key + tick) whose answer arrived last: loading while it differs from the current one
  const [doneKey, setDoneKey] = useState<string>()
  const fetcherRef = useRef(fetcher)
  useEffect(() => {
    fetcherRef.current = fetcher
  })
  const requestKey = `${key}#${tick}`
  const reload = useCallback(() => setTick((n) => n + 1), [])

  useEffect(() => {
    if (key === null) return
    const controller = new AbortController()
    fetcherRef
      .current(controller.signal)
      .then((body) => setResult({ key, data: body }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        const error = err instanceof Error ? err : new Error(String(err))
        // a failed refresh keeps the last figures of the same key on screen, with the error
        setResult((last) => ({ key, data: last?.key === key ? last.data : undefined, error }))
      })
      .finally(() => {
        if (!controller.signal.aborted) setDoneKey(`${key}#${tick}`)
      })
    return () => controller.abort()
  }, [key, tick])

  useEffect(() => {
    if (key === null || !refreshMs) return
    const timer = window.setInterval(reload, refreshMs)
    return () => window.clearInterval(timer)
  }, [key, refreshMs, reload])

  const current = result?.key === key ? result : undefined
  return { data: current?.data, error: current?.error, loading: key !== null && doneKey !== requestKey, reload }
}

/** GET a REST route of the API (null path = skip). */
export function useApi<T>(path: string | null, refreshMs?: number): ApiState<T> {
  return useQuery<T>(path, (signal) => getJson<T>(path ?? '', signal), refreshMs)
}

/** A GraphQL query of the catalog; refetched when the query or its variables change. */
export function useGraphql<T>(query: string | null, variables: Record<string, unknown> = {}, refreshMs?: number): ApiState<T> {
  const key = query === null ? null : `${query}|${JSON.stringify(variables)}`
  return useQuery<T>(key, (signal) => graphql<T>(query ?? '', variables, signal), refreshMs)
}
