import { describe, expect, it } from 'vitest'
import { heroProduct, isShopper, parseShopHash, shopProducts, trackIndex } from './shop'
import type { Product } from './types'

const mouse = (productId: number, name: string, priceCents: number, attrs: Record<string, unknown>, extra: Partial<Product> = {}): Product => ({
  productId,
  name,
  category: attrs.connexion === 'sans fil' ? 'Souris gamer sans fil' : 'Souris gamer filaire',
  priceCents,
  status: 'active',
  tags: [],
  attributes: attrs,
  stock: 10,
  ...extra,
})

// les ids 1 à 3 ont une photo dans mouse-photos.json ; 9999 n'en a pas
const products = [
  mouse(1, 'AORUS M2', 3999, { marque: 'AORUS', connexion: 'filaire', poids_g: 76, capteur: 'PixArt PMW3327' }),
  mouse(2, 'Zéphyr Air', 8999, { marque: 'Zéphyr', connexion: 'sans fil', poids_g: 49 }),
  mouse(3, 'Bolt Pro', 12999, { marque: 'Bolt', connexion: 'sans fil', poids_g: 58 }, { stock: 0 }),
  mouse(9999, 'Sans photo', 2999, { marque: 'Noname', connexion: 'filaire', poids_g: 90 }),
  mouse(4, 'Archivée', 1999, { marque: 'Old' }, { status: 'inactive' }),
]

describe('shop', () => {
  it('gives the shop to visitors and customers only', () => {
    expect(isShopper(undefined)).toBe(true)
    expect(isShopper(['customer'])).toBe(true)
    expect(isShopper(['customer', 'analyst'])).toBe(false)
    expect(isShopper(['admin'])).toBe(false)
    expect(isShopper([])).toBe(false)
  })
  it('filters by collection and search, without archived products', () => {
    const ids = (list: Product[]) => list.map((p) => p.productId)
    expect(ids(shopProducts(products, 'all', '', 'name'))).toEqual([1, 3, 9999, 2])
    expect(ids(shopProducts(products, 'ultralight', '', 'name'))).toEqual([3, 2])
    expect(ids(shopProducts(products, 'wired', '', 'name'))).toEqual([1, 9999])
    expect(ids(shopProducts(products, 'budget', '', 'name'))).toEqual([1, 9999])
    expect(ids(shopProducts(products, 'all', 'zephyr', 'name'))).toEqual([2])
    expect(ids(shopProducts(products, 'all', 'pmw3327', 'name'))).toEqual([1])
  })
  it('sorts by price, weight, and photos in stock first', () => {
    const ids = (list: Product[]) => list.map((p) => p.productId)
    expect(ids(shopProducts(products, 'all', '', 'price-asc'))).toEqual([9999, 1, 2, 3])
    expect(ids(shopProducts(products, 'all', '', 'weight'))).toEqual([2, 3, 1, 9999])
    expect(ids(shopProducts(products, 'all', '', 'featured'))).toEqual([1, 2, 3, 9999])
  })
  it('lets the brands take turns in the selection', () => {
    const same = [
      mouse(1, 'A1', 1000, { marque: 'Alpha' }),
      mouse(2, 'A2', 1000, { marque: 'Alpha' }),
      mouse(3, 'B1', 1000, { marque: 'Beta' }),
    ]
    expect(shopProducts(same, 'all', '', 'featured').map((p) => p.name)).toEqual(['A1', 'B1', 'A2'])
  })
  it('puts the lightest wireless mouse in stock in the hero', () => {
    expect(heroProduct(products)?.productId).toBe(2)
    expect(heroProduct([])).toBeUndefined()
  })
  it('tracks the delivery steps', () => {
    expect(trackIndex('pending')).toBe(0)
    expect(trackIndex('delivered')).toBe(3)
    expect(trackIndex('payment_failed')).toBe(-1)
  })
  it('reads the shop routes from the hash', () => {
    expect(parseShopHash('#produit-12')).toEqual({ view: 'product', id: 12 })
    expect(parseShopHash('#panier')).toEqual({ view: 'cart' })
    expect(parseShopHash('#mes-commandes')).toEqual({ view: 'orders' })
    expect(parseShopHash('#connexion')).toEqual({ view: 'login' })
    expect(parseShopHash('')).toEqual({ view: 'home' })
    expect(parseShopHash('#overview')).toEqual({ view: 'home' })
  })
})
