import { describe, expect, it } from 'vitest'
import { decodeClaims, sessionFromTokens } from './session'

const b64url = (obj: object) =>
  btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(obj))))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '')
const jwt = (claims: object) => `${b64url({ alg: 'HS256' })}.${b64url(claims)}.sig`

describe('session', () => {
  it('reads roles and expiry from the token', () => {
    const session = sessionFromTokens('a@market.local', jwt({ sub: '1', roles: ['logistics'], exp: 1_800_000_000 }))
    expect(session.roles).toEqual(['logistics'])
    expect(session.expiresAt).toBe(1_800_000_000_000)
  })

  it('decodes base64url claims with non ASCII text', () => {
    expect((decodeClaims(jwt({ name: 'Élodie ✓' })) as { name: string }).name).toBe('Élodie ✓')
  })

  it('refuses something that is not a JWT', () => {
    expect(() => decodeClaims('nope')).toThrow()
  })
})
