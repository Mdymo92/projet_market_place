import { describe, expect, it } from 'vitest'
import { gauge, hueOf, isUltralight, specsOf, stockLevel } from './specs'

const aorus = {
  category: 'Souris gamer filaire',
  tags: ['souris', 'gaming'],
  attributes: {
    marque: 'AORUS',
    connexion: 'filaire',
    prise_en_main: ['claw', 'fingertip'],
    poids_g: 76,
    dimensions_mm: { longueur: 117, largeur: 63, hauteur: 36 },
    boutons: 8,
    capteur: 'PixArt PMW3327',
    dpi_max: 6200,
    polling_rate_hz: 1000,
    page_produit: 'https://www.aorus.com/m2',
  },
}

describe('stock level', () => {
  it('tells out, low, ok and unknown apart', () => {
    expect(stockLevel(0)).toBe('out')
    expect(stockLevel(10)).toBe('low')
    expect(stockLevel(11)).toBe('ok')
    expect(stockLevel(null)).toBe('unknown')
    expect(stockLevel(undefined)).toBe('unknown')
  })
})

describe('specs', () => {
  it('reads the attributes of a seeded mouse', () => {
    const s = specsOf(aorus)
    expect(s).toMatchObject({ brand: 'AORUS', wireless: false, weightG: 76, dpiMax: 6200, pollingHz: 1000, buttons: 8, grips: ['claw', 'fingertip'] })
    expect(s.dimensions).toEqual({ length: 117, width: 63, height: 36 })
    expect(s.url).toBe('https://www.aorus.com/m2')
  })
  it('finds wireless mice from the category when the attribute is missing', () => {
    expect(specsOf({ category: 'Souris gamer sans fil', tags: [], attributes: null }).wireless).toBe(true)
    expect(specsOf({ category: 'Autre', tags: [], attributes: null }).wireless).toBeNull()
  })
  it('ignores wrong types and links that are not web links', () => {
    const s = specsOf({ category: 'x', tags: [], attributes: { poids_g: '55', page_produit: 'javascript:alert(1)', prise_en_main: 'claw' } })
    expect(s.weightG).toBeNull()
    expect(s.url).toBeNull()
    expect(s.grips).toEqual([])
  })
  it('calls a mouse under 60 g ultralight', () => {
    expect(isUltralight({ ...specsOf(aorus), weightG: 59 })).toBe(true)
    expect(isUltralight(specsOf(aorus))).toBe(false)
  })
})

describe('gauge', () => {
  it('places a value between bounds, clamped, lighter first for the weight', () => {
    expect(gauge(50, 0, 100)).toBe(0.5)
    expect(gauge(200, 0, 100)).toBe(1)
    expect(gauge(40, 40, 140, true)).toBe(1)
    expect(gauge(null, 0, 1)).toBeNull()
  })
  it('gives one hue per brand, whatever the case', () => {
    expect(hueOf('Razer')).toBe(hueOf('RAZER'))
    expect(hueOf('Razer')).toBeGreaterThanOrEqual(0)
    expect(hueOf('Razer')).toBeLessThan(360)
  })
})
