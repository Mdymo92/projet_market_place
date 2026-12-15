// The one HTTP client of the app. Every call goes to Kong, with the JWT in the Authorization header.
// On 401 it tries the refresh token once, then sends the user back to the login page.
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
    // FastAPI answers { detail }, Kong answers { message }
    const text = body.detail ?? body.message
    if (typeof text === 'string') detail = text
  } catch {
    // not JSON: keep the status text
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

/** Customer sign-up (POST /v1/auth/register, public): the answer carries tokens, so the customer is logged in. */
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

// several calls can get a 401 at the same time: they share one refresh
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

/** fetch() through Kong with the token; a 401 refreshes once, a second 401 logs out. */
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

/** POST a JSON body. Returns the parsed answer and its status (201 created, 200 replayed by an Idempotency-Key). */
export async function postJson<T>(path: string, body: unknown, headers: Record<string, string> = {}): Promise<{ status: number; data: T }> {
  const response = await authFetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...headers },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw await errorOf(response)
  return { status: response.status, data: (await response.json()) as T }
}

/** A GraphQL error of the catalog: `code` is errors[].extensions.code (FORBIDDEN, NOT_FOUND, BAD_USER_INPUT...). */
export class GraphqlError extends ApiError {
  readonly code: string
  constructor(code: string, message: string) {
    // FORBIDDEN is shown like a REST 403 by <ErrorText>
    super(code === 'FORBIDDEN' ? 403 : code === 'UNAUTHENTICATED' ? 401 : 200, message)
    this.code = code
  }
}

/** POST /graphql (catalog service). GraphQL answers 200 with `errors`: the first one is thrown as a GraphqlError. */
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
 * Read a Server-Sent Events route until it ends or `signal` aborts. Resolves when the server closes the stream;
 * returns the `retry:` delay the server asked for, if any.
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
