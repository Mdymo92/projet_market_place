// Onglet 3 : vraies photos des 198 souris du seed, stockées avec l'application web (public/mice/<product_id>.webp) pour que la
// démo marche hors ligne. mouse-photos.json liste les produits qui en ont une et où elle a été trouvée
// (scripts/fetch_mouse_photos.py, puis scripts/build_mouse_photos.py). Les produits créés plus tard n'en ont pas :
// MousePicture dessine alors la souris à partir de ses specs, comme avant.
import photos from './mouse-photos.json'

export interface PhotoCredit {
  /** d'où l'image a été téléchargée */
  source: string
  /** page du fabricant (og:image) ou un résultat de recherche d'images */
  origin: 'manufacturer' | 'search'
}

const CREDITS = photos as Record<string, PhotoCredit>

/** URL de la photo du produit, ou null quand le produit n'en a pas (le visuel dessiné est utilisé à la place). */
export function photoUrl(productId: number | null | undefined, credits: Record<string, PhotoCredit> = CREDITS): string | null {
  if (productId == null || !(String(productId) in credits)) return null
  return `${import.meta.env.BASE_URL}mice/${productId}.webp`
}

export function photoCredit(productId: number, credits: Record<string, PhotoCredit> = CREDITS): PhotoCredit | null {
  return credits[String(productId)] ?? null
}
