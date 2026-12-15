import { describe, expect, it } from 'vitest'
import { otherTheme, parseTheme } from './theme'

describe('theme', () => {
  it('is light unless dark was saved', () => {
    expect(parseTheme(null)).toBe('light')
    expect(parseTheme('neon')).toBe('light')
    expect(parseTheme('dark')).toBe('dark')
  })
  it('toggles between the two themes', () => {
    expect(otherTheme('dark')).toBe('light')
    expect(otherTheme('light')).toBe('dark')
  })
})
