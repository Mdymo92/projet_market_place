// Onglet 3 : les specs gaming d'un produit, lues dans ses attributs MongoDB libres (data/sources, un document
// par souris). Chaque champ est optionnel : un produit créé à la main peut n'en avoir aucun.
import type { Product } from './types'

export type StockLevel = 'out' | 'low' | 'ok' | 'unknown'

/** Badge de stock d'une carte : inconnu quand l'API Stock n'a pas répondu (stock null). */
export function stockLevel(stock: number | null | undefined, low = 10): StockLevel {
  if (stock == null) return 'unknown'
  if (stock <= 0) return 'out'
  return stock <= low ? 'low' : 'ok'
}

export const STOCK_LABELS: Record<StockLevel, string> = {
  out: 'Rupture',
  low: 'Stock faible',
  ok: 'En stock',
  unknown: 'Stock inconnu',
}

export interface Specs {
  brand: string | null
  wireless: boolean | null
  weightG: number | null
  dpiMax: number | null
  pollingHz: number | null
  sensor: string | null
  buttons: number | null
  grips: string[]
  switches: string | null
  dimensions: { length: number; width: number; height: number } | null
  url: string | null
}

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v.trim() : null)

export function specsOf(product: Pick<Product, 'attributes' | 'category' | 'tags'>): Specs {
  const a = product.attributes ?? {}
  const connection = text(a.connexion)?.toLowerCase() ?? ''
  const category = product.category.toLowerCase()
  const wireless =
    connection.includes('sans fil') || category.includes('sans fil') || product.tags.includes('sans fil')
      ? true
      : connection.includes('filaire') || category.includes('filaire')
        ? false
        : null
  const d = a.dimensions_mm as Record<string, unknown> | undefined
  const dims = d && num(d.longueur) && num(d.largeur) && num(d.hauteur) ? { length: d.longueur as number, width: d.largeur as number, height: d.hauteur as number } : null
  const url = text(a.page_produit)
  return {
    brand: text(a.marque),
    wireless,
    weightG: num(a.poids_g),
    dpiMax: num(a.dpi_max),
    pollingHz: num(a.polling_rate_hz),
    sensor: text(a.capteur),
    buttons: num(a.boutons),
    grips: Array.isArray(a.prise_en_main) ? a.prise_en_main.filter((g): g is string => typeof g === 'string') : [],
    switches: text(a.switchs),
    dimensions: dims,
    // seulement des liens web : l'attribut est du texte libre saisi par un responsable catalogue
    url: url && /^https?:\/\//.test(url) ? url : null,
  }
}

/** Sous 60 g, c'est une souris ultralégère pour les joueurs de FPS. */
export function isUltralight(specs: Specs): boolean {
  return specs.weightG != null && specs.weightG < 60
}

/** Où une valeur se place sur une jauge, 0..1 (borné). Plus léger est mieux pour le poids : passer invert. */
export function gauge(value: number | null, min: number, max: number, invert = false): number | null {
  if (value == null || max <= min) return null
  const ratio = Math.min(1, Math.max(0, (value - min) / (max - min)))
  return invert ? 1 - ratio : ratio
}

/** Une teinte stable par marque (ou nom), pour que les souris d'une même marque partagent leur halo. */
export function hueOf(key: string): number {
  let hash = 0
  for (const char of key.toLowerCase()) hash = (hash * 31 + char.charCodeAt(0)) >>> 0
  return hash % 360
}
