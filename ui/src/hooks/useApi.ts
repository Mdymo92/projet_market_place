import { useCallback, useEffect, useRef, useState } from 'react'
import { getJson, graphql } from '../api'

export interface ApiState<T> {
  data: T | undefined
  error: Error | undefined
  loading: boolean
  reload: () => void
}

/**
 * Charge des données avec `fetcher` (clé null = ignorer). Recharge quand la clé change et toutes les `refreshMs` si donné ;
 * les dernières données de la même clé restent à l'écran pendant un rechargement. La clé dit ce qui est demandé : le fetcher
 * du dernier rendu est utilisé, mais seule une nouvelle clé (ou reload) lance une nouvelle requête.
 */
export function useQuery<T>(key: string | null, fetcher: (signal: AbortSignal) => Promise<T>, refreshMs?: number): ApiState<T> {
  // les réponses sont gardées avec leur clé : après un changement de clé (un autre jour), les anciens chiffres ne sont pas montrés
  const [result, setResult] = useState<{ key: string; data?: T; error?: Error }>()
  const [tick, setTick] = useState(0)
  // la requête (clé + tick) dont la réponse est arrivée en dernier : chargement tant qu'elle diffère de la requête courante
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
        // un rechargement en échec garde à l'écran les derniers chiffres de la même clé, avec l'erreur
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

/** GET d'une route REST de l'API (chemin null = ignorer). */
export function useApi<T>(path: string | null, refreshMs?: number): ApiState<T> {
  return useQuery<T>(path, (signal) => getJson<T>(path ?? '', signal), refreshMs)
}

/** Une requête GraphQL du catalogue ; rechargée quand la requête ou ses variables changent. */
export function useGraphql<T>(query: string | null, variables: Record<string, unknown> = {}, refreshMs?: number): ApiState<T> {
  const key = query === null ? null : `${query}|${JSON.stringify(variables)}`
  return useQuery<T>(key, (signal) => graphql<T>(query ?? '', variables, signal), refreshMs)
}
