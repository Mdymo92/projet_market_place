// Dark "arena" theme by default, a light one for a projector that washes out dark screens.
// Only the choice of theme is kept in localStorage (never the token, see session.ts).
import { useSyncExternalStore } from 'react'

export type Theme = 'dark' | 'light'
const KEY = 'clic-frag-theme'
const listeners = new Set<() => void>()

/** The saved theme, dark when nothing valid was saved. */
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

/** Put the theme on <html data-theme>, where styles.css reads it. Called once before the first render. */
export function applyTheme(theme: Theme = read()): void {
  document.documentElement.dataset.theme = theme
}

export function setTheme(theme: Theme): void {
  try {
    localStorage.setItem(KEY, theme)
  } catch {
    // private mode: the choice lasts until the reload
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
