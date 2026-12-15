// The page lives in the URL hash (#logistics, #produit-12, #panier). navigate() changes it with pushState, so
// opening a product or the cart does not scroll the page to the top, and the browser's back button closes it.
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
