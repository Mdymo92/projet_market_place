// Tab 3: real photos of the 198 seeded mice, stored with the web app (public/mice/<product_id>.webp) so the
// demo works offline. mouse-photos.json lists the products that have one and where it was found
// (scripts/fetch_mouse_photos.py, then scripts/build_mouse_photos.py). Products created later have none:
// MousePicture then draws the mouse from its specs, as before.
import photos from './mouse-photos.json'

export interface PhotoCredit {
  /** where the picture was downloaded from */
  source: string
  /** manufacturer page (og:image) or an image search result */
  origin: 'manufacturer' | 'search'
}

const CREDITS = photos as Record<string, PhotoCredit>

/** URL of the product photo, or null when the product has none (the drawn visual is used instead). */
export function photoUrl(productId: number | null | undefined, credits: Record<string, PhotoCredit> = CREDITS): string | null {
  if (productId == null || !(String(productId) in credits)) return null
  return `${import.meta.env.BASE_URL}mice/${productId}.webp`
}

export function photoCredit(productId: number, credits: Record<string, PhotoCredit> = CREDITS): PhotoCredit | null {
  return credits[String(productId)] ?? null
}
