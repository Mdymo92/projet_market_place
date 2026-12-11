import { describe, expect, it } from 'vitest'
import { matchPercent, scoreBreakdown, similarPath, sourcesOf, topReasons } from './similar'

describe('similar mice', () => {
  it('asks the dashboard API for one product', () => {
    expect(similarPath(12)).toBe('/v1/dashboard/products/12/similar?limit=4')
    expect(similarPath(3, 6)).toBe('/v1/dashboard/products/3/similar?limit=6')
  })

  it('shows the score as a clamped percent', () => {
    expect(matchPercent(0.873)).toBe(87)
    expect(matchPercent(1.2)).toBe(100)
    expect(matchPercent(-1)).toBe(0)
  })

  it('explains the score by source', () => {
    expect(scoreBreakdown({ spec_score: 0.8, view_score: 1, purchase_score: 0.5 })).toBe('specs 80 % · vues 100 % · achats 50 %')
    expect(sourcesOf({ co_views: 12, co_purchases: 0 })).toEqual(['MongoDB', 'Kafka'])
    expect(sourcesOf({ co_views: 0, co_purchases: 2 })).toEqual(['MongoDB', 'PostgreSQL'])
  })

  it('puts behaviour reasons first and keeps three', () => {
    expect(topReasons(['même marque', 'poids proche', 'prix proche', 'vues ensemble dans 4 sessions'])).toEqual([
      'vues ensemble dans 4 sessions',
      'même marque',
      'poids proche',
    ])
    expect(topReasons([])).toEqual([])
  })
})
