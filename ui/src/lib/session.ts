// L'utilisateur connecté, gardé en mémoire seulement (jamais localStorage) : un rechargement redemande de se connecter.
// Les composants le lisent avec useSession() (useSyncExternalStore).
import { useSyncExternalStore } from 'react'
import type { Role } from './types'

export interface Session {
  accessToken: string
  refreshToken?: string
  email: string
  roles: Role[]
  expiresAt: number // ms depuis l'epoch, à partir du `exp` du token
}

let current: Session | null = null
const listeners = new Set<() => void>()

export function getSession(): Session | null {
  return current
}

export function setSession(next: Session | null): void {
  current = next
  listeners.forEach((listener) => listener())
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useSession(): Session | null {
  return useSyncExternalStore(subscribe, getSession)
}

interface Claims {
  sub?: string
  roles?: Role[]
  exp?: number
}

/** Lit les claims d'un JWT, sans le vérifier : seulement pour choisir quoi afficher. Kong et les services le vérifient. */
export function decodeClaims(token: string): Claims {
  const part = token.split('.')[1]
  if (!part) throw new Error('not a JWT')
  const base64 = part.replace(/-/g, '+').replace(/_/g, '/').padEnd(Math.ceil(part.length / 4) * 4, '=')
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))
  return JSON.parse(new TextDecoder().decode(bytes)) as Claims
}

export function sessionFromTokens(email: string, accessToken: string, refreshToken?: string): Session {
  const claims = decodeClaims(accessToken)
  return {
    accessToken,
    refreshToken,
    email,
    roles: Array.isArray(claims.roles) ? claims.roles : [],
    expiresAt: (claims.exp ?? 0) * 1000,
  }
}
