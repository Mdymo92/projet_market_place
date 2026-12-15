// Shop: what a visitor or a customer sees (storefront, not the staff tabs). Filtering and sorting run in the
// browser on the active products (198 mice, loaded once), so changing a filter is instant.
import type { OrderStatus, Product, Role } from './types'
import { isUltralight, specsOf } from './specs'
import { photoUrl } from './photos'

/** A customer (or a visitor) gets the shop; any staff role keeps the tabs. */
export function isShopper(roles: readonly Role[] | undefined): boolean {
  return !roles || (roles.length > 0 && roles.every((r) => r === 'customer'))
}

export type Collection = 'all' | 'ultralight' | 'wireless' | 'wired' | 'budget'
export const BUDGET_CENTS = 5000

export const COLLECTIONS: { id: Collection; label: string; hint: string }[] = [
  { id: 'all', label: 'Toutes', hint: 'Le catalogue complet' },
  { id: 'ultralight', label: 'Ultra-légères', hint: 'Moins de 60 g, pour les FPS' },
  { id: 'wireless', label: 'Sans fil', hint: 'Libres de tout câble' },
  { id: 'wired', label: 'Filaires', hint: 'Zéro latence, zéro batterie' },
  { id: 'budget', label: 'Moins de 50 €', hint: 'Les petits prix' },
]

export function inCollection(p: Product, collection: Collection): boolean {
  const specs = specsOf(p)
  switch (collection) {
    case 'ultralight':
      return isUltralight(specs)
    case 'wireless':
      return specs.wireless === true
    case 'wired':
      return specs.wireless === false
    case 'budget':
      return p.priceCents < BUDGET_CENTS
    default:
      return true
  }
}

export type Sort = 'featured' | 'price-asc' | 'price-desc' | 'weight' | 'name'
export const SORTS: { id: Sort; label: string }[] = [
  { id: 'featured', label: 'Sélection' },
  { id: 'price-asc', label: 'Prix croissant' },
  { id: 'price-desc', label: 'Prix décroissant' },
  { id: 'weight', label: 'Les plus légères' },
  { id: 'name', label: 'Nom' },
]

const normalize = (s: string) => s.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase()

/** The products of a collection matching the search (name, brand, sensor), sorted. */
export function shopProducts(products: readonly Product[], collection: Collection, search: string, sort: Sort): Product[] {
  const words = normalize(search).split(/\s+/).filter(Boolean)
  const list = products.filter((p) => {
    if (p.status !== 'active' || !inCollection(p, collection)) return false
    if (words.length === 0) return true
    const specs = specsOf(p)
    const text = normalize([p.name, specs.brand ?? '', specs.sensor ?? '', p.category].join(' '))
    return words.every((w) => text.includes(w))
  })
  const weight = (p: Product) => specsOf(p).weightG ?? Number.POSITIVE_INFINITY
  const byName = (a: Product, b: Product) => a.name.localeCompare(b.name, 'fr')
  switch (sort) {
    case 'price-asc':
      return list.sort((a, b) => a.priceCents - b.priceCents || byName(a, b))
    case 'price-desc':
      return list.sort((a, b) => b.priceCents - a.priceCents || byName(a, b))
    case 'weight':
      return list.sort((a, b) => weight(a) - weight(b) || byName(a, b))
    case 'name':
      return list.sort(byName)
    default:
      return featured(list)
  }
}

/**
 * The "Sélection" order: with a photo and in stock first, then the rest; inside each group the brands take
 * turns (one mouse of each brand, then the next one), so the grid does not open on ten mice of one brand.
 */
function featured(list: Product[]): Product[] {
  const byName = (a: Product, b: Product) => a.name.localeCompare(b.name, 'fr')
  const out: Product[] = []
  for (const tier of [3, 2, 1, 0]) {
    const brands = new Map<string, Product[]>()
    for (const p of list.filter((x) => score(x) === tier).sort(byName)) {
      const brand = specsOf(p).brand ?? p.name
      brands.set(brand, [...(brands.get(brand) ?? []), p])
    }
    const queues = [...brands.keys()].sort((a, b) => a.localeCompare(b, 'fr')).map((b) => brands.get(b) ?? [])
    for (let round = 0; queues.some((q) => q.length > round); round++) for (const q of queues) if (q[round]) out.push(q[round])
  }
  return out
}

function score(p: Product): number {
  return (photoUrl(p.productId) ? 2 : 0) + (p.stock == null || p.stock > 0 ? 1 : 0)
}

/** The mouse of the hero: the lightest wireless one with a photo and in stock, else any with a photo. */
export function heroProduct(products: readonly Product[]): Product | undefined {
  const candidates = products.filter((p) => p.status === 'active' && photoUrl(p.productId) && (p.stock == null || p.stock > 0))
  const wireless = candidates.filter((p) => specsOf(p).wireless === true && specsOf(p).weightG != null)
  wireless.sort((a, b) => (specsOf(a).weightG ?? 0) - (specsOf(b).weightG ?? 0) || a.productId - b.productId)
  return wireless[0] ?? candidates[0]
}

/** Steps of the delivery tracker of "Mes commandes"; a refused or cancelled order stops at the first one. */
export const TRACK_STEPS = ['Reçue', 'Payée', 'En préparation', 'Livrée'] as const

export function trackIndex(status: OrderStatus): number {
  switch (status) {
    case 'pending':
      return 0
    case 'paid':
      return 1
    case 'preparing':
      return 2
    case 'delivered':
      return 3
    default:
      return -1
  }
}

/** The hash routes of the shop: #produit-12, #panier, #mes-commandes, #connexion, #inscription. */
export type ShopRoute = { view: 'home' } | { view: 'product'; id: number } | { view: 'cart' } | { view: 'orders' } | { view: 'login' } | { view: 'register' }

export function parseShopHash(hash: string): ShopRoute {
  const h = hash.replace(/^#/, '')
  const product = /^produit-(\d+)$/.exec(h)
  if (product) return { view: 'product', id: Number(product[1]) }
  if (h === 'panier') return { view: 'cart' }
  if (h === 'mes-commandes') return { view: 'orders' }
  if (h === 'connexion') return { view: 'login' }
  if (h === 'inscription') return { view: 'register' }
  return { view: 'home' }
}
