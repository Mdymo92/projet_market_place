// Thème sombre par défaut (direction artistique minimaliste), un thème clair en option.
// Seul le choix du thème est gardé dans localStorage (jamais le token, voir session.ts).
import { useSyncExternalStore } from 'react'

export type Theme = 'dark' | 'light'
const KEY = 'clic-frag-theme'
const listeners = new Set<() => void>()

/** Le thème enregistré, sombre quand rien de valide n'a été enregistré. */
export function parseTheme(saved: string | null | undefined): Theme {
  return saved === 'light' ? 'light' : 'dark'
}

export function otherTheme(theme: Theme): Theme {
  return theme === 'dark' ? 'light' : 'dark'
}

function read(): Theme {
  try {
    return parseTheme(localStorage.getItem(KEY))
  } catch {
    return 'dark'
  }
}

/** Met le thème sur <html data-theme>, où styles.css le lit. Appelé une fois avant le premier rendu. */
export function applyTheme(theme: Theme = read()): void {
  document.documentElement.dataset.theme = theme
}

export function setTheme(theme: Theme): void {
  try {
    localStorage.setItem(KEY, theme)
  } catch {
    // navigation privée : le choix dure jusqu'au rechargement
  }
  applyTheme(theme)
  listeners.forEach((listener) => listener())
}

export function useTheme(): Theme {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => parseTheme(document.documentElement.dataset.theme),
  )
}
