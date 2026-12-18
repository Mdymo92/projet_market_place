import { describe, expect, it } from 'vitest'
import { otherTheme, parseTheme } from './theme'

describe('theme', () => {
  it('is dark unless light was saved', () => {
    expect(parseTheme(null)).toBe('dark')
    expect(parseTheme('neon')).toBe('dark')
    expect(parseTheme('light')).toBe('light')
  })
  it('toggles between the two themes', () => {
    expect(otherTheme('dark')).toBe('light')
    expect(otherTheme('light')).toBe('dark')
  })
})
