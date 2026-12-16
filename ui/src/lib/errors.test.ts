import { describe, expect, it } from 'vitest'
import { frenchCode, frenchMessage } from './errors'

describe('service messages in French', () => {
  it('rebuilds the known messages with their numbers', () => {
    expect(frenchMessage('not enough stock for product 12: asked 3, available 1')).toBe('Stock insuffisant pour le produit n° 12 : 3 demandé(s), 1 disponible(s)')
    expect(frenchMessage('product 207 has reservations: it was ordered, archive it instead')).toBe('Le produit n° 207 a déjà été commandé : archivez-le plutôt')
    expect(frenchMessage('stock service unavailable, product not created, retry later')).toBe('Service de stock indisponible, produit non créé, réessayez dans un instant')
    expect(frenchMessage('auth service unavailable, retry later')).toBe("Service d'authentification indisponible, réessayez dans un instant")
    expect(frenchMessage('name must not be empty')).toBe('Le nom est obligatoire')
  })

  it('leaves an unknown message and code as they are', () => {
    expect(frenchMessage('something new')).toBe('something new')
    expect(frenchCode('BAD_USER_INPUT')).toBe('Saisie invalide')
    expect(frenchCode('TEAPOT')).toBe('TEAPOT')
  })
})
