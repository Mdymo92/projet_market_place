// La page vit dans le hash de l'URL (#logistics, #produit-12, #panier). navigate() le change avec pushState, donc
// ouvrir un produit ou le panier ne fait pas remonter la page en haut, et le bouton retour du navigateur le ferme.
import { useSyncExternalStore } from 'react'

const EVENT = 'clic-frag-navigate'

export function navigate(hash: string): void {
  const target = hash ? (hash.startsWith('#') ? hash : `#${hash}`) : window.location.pathname + window.location.search
  if (target === window.location.hash) return
  window.history.pushState(null, '', target)
  window.dispatchEvent(new Event(EVENT))
}

export function useHash(): string {
  return useSyncExternalStore(
    (listener) => {
      window.addEventListener('hashchange', listener)
      window.addEventListener('popstate', listener)
      window.addEventListener(EVENT, listener)
      return () => {
        window.removeEventListener('hashchange', listener)
        window.removeEventListener('popstate', listener)
        window.removeEventListener(EVENT, listener)
      }
    },
    () => window.location.hash.slice(1),
  )
}
