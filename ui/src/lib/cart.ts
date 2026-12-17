// Boutique : le panier d'un visiteur ou d'un client. Seuls les ids produits et les quantités sont gardés (dans localStorage, jamais
// un prix ni un token) : les prix viennent du catalogue à l'affichage, et le service commandes fixe lui-même le prix de la commande.
import { useSyncExternalStore } from 'react'

export interface CartLine {
  productId: number
  quantity: number
}

/** Le contrat des commandes accepte au plus 20 unités d'un même produit dans une commande. */
export const MAX_QUANTITY = 20
const KEY = 'clic-frag-cart'

const clamp = (q: number) => Math.min(MAX_QUANTITY, Math.max(0, Math.floor(q)))

/** Ajoute `quantity` d'un produit (fusionné avec une ligne déjà présente, plafonné à MAX_QUANTITY). */
export function addLine(lines: readonly CartLine[], productId: number, quantity = 1): CartLine[] {
  const existing = lines.find((l) => l.productId === productId)
  if (existing) return setQuantity(lines, productId, existing.quantity + quantity)
  const q = clamp(quantity)
  return q > 0 ? [...lines, { productId, quantity: q }] : [...lines]
}

/** Fixe la quantité d'une ligne ; 0 la retire. */
export function setQuantity(lines: readonly CartLine[], productId: number, quantity: number): CartLine[] {
  const q = clamp(quantity)
  if (q === 0) return lines.filter((l) => l.productId !== productId)
  return lines.map((l) => (l.productId === productId ? { ...l, quantity: q } : l))
}

export function itemCount(lines: readonly CartLine[]): number {
  return lines.reduce((sum, l) => sum + l.quantity, 0)
}

/** Total en centimes entiers à partir des prix du catalogue ; un produit absent du catalogue compte pour 0. */
export function cartTotalCents(lines: readonly CartLine[], priceOf: (productId: number) => number | undefined): number {
  return lines.reduce((sum, l) => sum + (priceOf(l.productId) ?? 0) * l.quantity, 0)
}

/** Le corps de POST /v1/orders (le client vient du token). */
export function orderBody(lines: readonly CartLine[]): { items: { product_id: number; quantity: number }[] } {
  return { items: lines.map((l) => ({ product_id: l.productId, quantity: l.quantity })) }
}

/** Un panier enregistré, lu avec prudence : tout ce qui n'est pas une liste d'entiers positifs est écarté. */
export function parseCart(saved: string | null | undefined): CartLine[] {
  if (!saved) return []
  try {
    const value: unknown = JSON.parse(saved)
    if (!Array.isArray(value)) return []
    let lines: CartLine[] = []
    for (const item of value) {
      const { productId, quantity } = (item ?? {}) as Record<string, unknown>
      if (Number.isInteger(productId) && (productId as number) > 0 && Number.isInteger(quantity)) lines = addLine(lines, productId as number, quantity as number)
    }
    return lines
  } catch {
    return []
  }
}

let current: CartLine[] = (() => {
  try {
    return parseCart(localStorage.getItem(KEY))
  } catch {
    return []
  }
})()
const listeners = new Set<() => void>()

export function getCart(): CartLine[] {
  return current
}

export function updateCart(change: (lines: CartLine[]) => CartLine[]): void {
  current = change(current)
  try {
    localStorage.setItem(KEY, JSON.stringify(current))
  } catch {
    // navigation privée : le panier dure jusqu'au rechargement
  }
  listeners.forEach((listener) => listener())
}

export function useCart(): CartLine[] {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    getCart,
  )
}

// L'Idempotency-Key de la commande en cours est gardée avec le panier, pas dans le tiroir ouvert : un client qui
// ferme le panier après une erreur ("service momentanément indisponible") et commande à nouveau envoie la même clé, donc
// le service commandes reprend la même commande au lieu d'en créer (et plus tard d'en débiter) une deuxième.
const CHECKOUT_KEY = 'clic-frag-checkout-key'

/** Le contenu du panier en texte, le même quel que soit l'ordre de ses lignes. */
export function cartSignature(lines: readonly CartLine[]): string {
  return [...lines]
    .sort((a, b) => a.productId - b.productId)
    .map((l) => `${l.productId}x${l.quantity}`)
    .join(',')
}

/**
 * La clé à envoyer pour ce panier : celle enregistrée si elle a été faite pour le même contenu, sinon une nouvelle (un panier modifié
 * est une nouvelle commande : la même clé avec un autre corps serait refusée avec 409). Renvoie ce qu'il faut enregistrer.
 */
export function checkoutKeyFor(saved: string | null | undefined, lines: readonly CartLine[], makeKey: () => string): { key: string; save: string } {
  const cart = cartSignature(lines)
  try {
    const value = JSON.parse(saved ?? '') as Record<string, unknown>
    if (typeof value?.key === 'string' && value.key && value.cart === cart) return { key: value.key, save: saved as string }
  } catch {
    // rien d'enregistré, ou illisible : nouvelle clé
  }
  const key = makeKey()
  return { key, save: JSON.stringify({ key, cart }) }
}

let memoryCheckoutKey: string | null = null

/** L'Idempotency-Key pour commander ce panier maintenant (gardée jusqu'à forgetCheckoutKey). */
export function checkoutKey(lines: readonly CartLine[], makeKey: () => string): string {
  let saved = memoryCheckoutKey
  try {
    saved = localStorage.getItem(CHECKOUT_KEY) ?? saved
  } catch {
    // navigation privée : la clé dure jusqu'au rechargement
  }
  const { key, save } = checkoutKeyFor(saved, lines, makeKey)
  memoryCheckoutKey = save
  try {
    localStorage.setItem(CHECKOUT_KEY, save)
  } catch {
    // navigation privée
  }
  return key
}

/** La commande a eu une réponse (payée, pending ou refusée) : la prochaine commande de ce panier est une nouvelle commande. */
export function forgetCheckoutKey(): void {
  memoryCheckoutKey = null
  try {
    localStorage.removeItem(CHECKOUT_KEY)
  } catch {
    // navigation privée
  }
}
