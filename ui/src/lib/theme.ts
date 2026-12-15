// Light theme by default (minimalist art direction), a dark one as an option.
// Only the choice of theme is kept in localStorage (never the token, see session.ts).
import { useSyncExternalStore } from 'react'

export type Theme = 'dark' | 'light'
const KEY = 'clic-frag-theme'
const listeners = new Set<() => void>()

/** The saved theme, light when nothing valid was saved. */
export function parseTheme(saved: string | null | undefined): Theme {
  return saved === 'dark' ? 'dark' : 'light'
}

export function otherTheme(theme: Theme): Theme {
  return theme === 'dark' ? 'light' : 'dark'
}

function read(): Theme {
  try {
    return parseTheme(localStorage.getItem(KEY))
  } catch {
    return 'light'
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
