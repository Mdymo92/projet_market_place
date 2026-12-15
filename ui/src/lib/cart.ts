// Shop: the cart of a visitor or a customer. Only product ids and quantities are kept (in localStorage, never
// a price or a token): prices come from the catalog when shown, and the orders service prices the order itself.
import { useSyncExternalStore } from 'react'

export interface CartLine {
  productId: number
  quantity: number
}

/** The orders contract accepts at most 20 of one product in an order. */
export const MAX_QUANTITY = 20
const KEY = 'clic-frag-cart'

const clamp = (q: number) => Math.min(MAX_QUANTITY, Math.max(0, Math.floor(q)))

/** Add `quantity` of a product (merged with a line already there, capped at MAX_QUANTITY). */
export function addLine(lines: readonly CartLine[], productId: number, quantity = 1): CartLine[] {
  const existing = lines.find((l) => l.productId === productId)
  if (existing) return setQuantity(lines, productId, existing.quantity + quantity)
  const q = clamp(quantity)
  return q > 0 ? [...lines, { productId, quantity: q }] : [...lines]
}

/** Set the quantity of a line; 0 removes it. */
export function setQuantity(lines: readonly CartLine[], productId: number, quantity: number): CartLine[] {
  const q = clamp(quantity)
  if (q === 0) return lines.filter((l) => l.productId !== productId)
  return lines.map((l) => (l.productId === productId ? { ...l, quantity: q } : l))
}

export function itemCount(lines: readonly CartLine[]): number {
  return lines.reduce((sum, l) => sum + l.quantity, 0)
}

/** Total in integer cents from the catalog prices; a product missing from the catalog counts 0. */
export function cartTotalCents(lines: readonly CartLine[], priceOf: (productId: number) => number | undefined): number {
  return lines.reduce((sum, l) => sum + (priceOf(l.productId) ?? 0) * l.quantity, 0)
}

/** The body of POST /v1/orders (the customer comes from the token). */
export function orderBody(lines: readonly CartLine[]): { items: { product_id: number; quantity: number }[] } {
  return { items: lines.map((l) => ({ product_id: l.productId, quantity: l.quantity })) }
}

/** A saved cart, read defensively: anything that is not a list of positive integers is dropped. */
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
    // private mode: the cart lasts until the reload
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
