import { describe, expect, it } from 'vitest'
import { addLine, cartTotalCents, itemCount, MAX_QUANTITY, orderBody, parseCart, setQuantity } from './cart'

describe('cart', () => {
  it('merges the same product and caps the quantity', () => {
    let lines = addLine([], 12)
    lines = addLine(lines, 12, 2)
    lines = addLine(lines, 5)
    expect(lines).toEqual([
      { productId: 12, quantity: 3 },
      { productId: 5, quantity: 1 },
    ])
    expect(addLine(lines, 5, 50).find((l) => l.productId === 5)?.quantity).toBe(MAX_QUANTITY)
  })
  it('removes a line set to 0 and ignores a 0 add', () => {
    const lines = [{ productId: 1, quantity: 2 }]
    expect(setQuantity(lines, 1, 0)).toEqual([])
    expect(addLine(lines, 3, 0)).toEqual(lines)
  })
  it('counts items and totals in integer cents', () => {
    const lines = [
      { productId: 1, quantity: 2 },
      { productId: 2, quantity: 1 },
      { productId: 9, quantity: 1 },
    ]
    const prices: Record<number, number> = { 1: 3999, 2: 12950 }
    expect(itemCount(lines)).toBe(4)
    expect(cartTotalCents(lines, (id) => prices[id])).toBe(3999 * 2 + 12950)
  })
  it('builds the order body without price or customer', () => {
    expect(orderBody([{ productId: 7, quantity: 2 }])).toEqual({ items: [{ product_id: 7, quantity: 2 }] })
  })
  it('reads a saved cart defensively', () => {
    expect(parseCart(null)).toEqual([])
    expect(parseCart('not json')).toEqual([])
    expect(parseCart('{"productId":1}')).toEqual([])
    expect(parseCart('[{"productId":1,"quantity":2},{"productId":"x","quantity":1},{"productId":1,"quantity":1},{"productId":3,"quantity":-4}]')).toEqual([{ productId: 1, quantity: 3 }])
  })
})
