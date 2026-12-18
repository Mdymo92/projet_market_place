// L'unique client HTTP de l'application. Chaque appel va à Kong, avec le JWT dans l'en-tête Authorization.
// Sur un 401, il essaie le refresh token une fois, puis renvoie l'utilisateur à la page de login.
import { SseParser, type SseEvent } from './lib/sse'
import { getSession, sessionFromTokens, setSession } from './lib/session'
import type { TokenPair } from './lib/types'

export const API_URL: string = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function errorOf(response: Response): Promise<ApiError> {
  let detail = response.statusText
  try {
    const body = (await response.json()) as { detail?: unknown; message?: unknown }
    // FastAPI répond { detail }, Kong répond { message }
    const text = body.detail ?? body.message
    if (typeof text === 'string') detail = text
  } catch {
    // pas du JSON : garder le texte du statut
  }
  return new ApiError(response.status, detail || `HTTP ${response.status}`)
}

export async function login(email: string, password: string): Promise<void> {
  const response = await fetch(`${API_URL}/v1/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })
  if (!response.ok) throw await errorOf(response)
  const tokens = (await response.json()) as TokenPair
  setSession(sessionFromTokens(email, tokens.access_token, tokens.refresh_token))
}

/** Inscription client (POST /v1/auth/register, public) : la réponse contient les tokens, donc le client est connecté. */
export async function register(name: string, email: string, password: string): Promise<void> {
  const response = await fetch(`${API_URL}/v1/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, email, password }),
  })
  if (!response.ok) throw await errorOf(response)
  const tokens = (await response.json()) as TokenPair
  setSession(sessionFromTokens(email, tokens.access_token, tokens.refresh_token))
}

export function logout(): void {
  setSession(null)
}

// plusieurs appels peuvent recevoir un 401 en même temps : ils partagent un seul refresh
let refreshing: Promise<boolean> | null = null

async function refresh(): Promise<boolean> {
  const session = getSession()
  if (!session?.refreshToken) return false
  refreshing ??= (async () => {
    try {
      const response = await fetch(`${API_URL}/v1/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: session.refreshToken }),
      })
      if (!response.ok) return false
      const tokens = (await response.json()) as TokenPair
      setSession(sessionFromTokens(session.email, tokens.access_token, tokens.refresh_token))
      return true
    } catch {
      return false
    } finally {
      refreshing = null
    }
  })()
  return refreshing
}

/** fetch() via Kong avec le token ; un 401 fait un refresh une fois, un deuxième 401 déconnecte. */
export async function authFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const send = () => {
    const headers = new Headers(init.headers)
    const token = getSession()?.accessToken
    if (token) headers.set('Authorization', `Bearer ${token}`)
    return fetch(`${API_URL}${path}`, { ...init, headers })
  }
  let response = await send()
  if (response.status === 401 && (await refresh())) response = await send()
  if (response.status === 401) logout()
  return response
}

export async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await authFetch(path, { signal, headers: { Accept: 'application/json' } })
  if (!response.ok) throw await errorOf(response)
  return (await response.json()) as T
}

/** POST d'un corps JSON. Renvoie la réponse parsée et son statut (201 créé, 200 rejoué grâce à une Idempotency-Key). */
export async function postJson<T>(path: string, body: unknown, headers: Record<string, string> = {}): Promise<{ status: number; data: T }> {
  const response = await authFetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...headers },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw await errorOf(response)
  return { status: response.status, data: (await response.json()) as T }
}

/** Une erreur GraphQL du catalogue : `code` est errors[].extensions.code (FORBIDDEN, NOT_FOUND, BAD_USER_INPUT...). */
export class GraphqlError extends ApiError {
  readonly code: string
  constructor(code: string, message: string) {
    // FORBIDDEN est affiché comme un 403 REST par <ErrorText>
    super(code === 'FORBIDDEN' ? 403 : code === 'UNAUTHENTICATED' ? 401 : 200, message)
    this.code = code
  }
}

/** POST /graphql (service catalogue). GraphQL répond 200 avec `errors` : la première est levée en GraphqlError. */
export async function graphql<T>(query: string, variables: Record<string, unknown> = {}, signal?: AbortSignal): Promise<T> {
  const response = await authFetch('/graphql', {
    method: 'POST',
    signal,
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ query, variables }),
  })
  if (!response.ok) throw await errorOf(response)
  const body = (await response.json()) as { data?: T; errors?: { message: string; extensions?: { code?: string } }[] }
  const first = body.errors?.[0]
  if (first) throw new GraphqlError(first.extensions?.code ?? 'INTERNAL_SERVER_ERROR', first.message)
  return body.data as T
}

/**
 * Lit une route Server-Sent Events jusqu'à sa fin ou jusqu'à ce que `signal` l'interrompe. Se résout quand le serveur ferme le flux ;
 * renvoie le délai `retry:` demandé par le serveur, s'il y en a un.
 */
export async function readSse(
  path: string,
  handlers: { onOpen?: () => void; onEvent: (event: SseEvent) => void },
  signal: AbortSignal,
): Promise<number | undefined> {
  const response = await authFetch(path, { signal, headers: { Accept: 'text/event-stream' } })
  if (!response.ok) throw await errorOf(response)
  if (!response.body) throw new ApiError(0, 'stream without body')
  handlers.onOpen?.()
  const parser = new SseParser()
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) return parser.retryMs
      parser.push(value).forEach(handlers.onEvent)
    }
  } finally {
    reader.releaseLock()
  }
}
