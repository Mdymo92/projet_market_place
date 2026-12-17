import { describe, expect, it } from 'vitest'
import { centsToInput, changesOf, EMPTY_FORM, formOf, inputOf, parseEuros, productFilter, productNamesQuery } from './catalog'
import type { Product } from './types'

const mouse: Product = {
  productId: 7,
  name: 'Souris G1',
  category: 'souris',
  priceCents: 4990,
  status: 'active',
  tags: ['sans fil'],
  description: null,
  attributes: { dpi_max: 16000 },
}

describe('prices', () => {
  it('reads euros as integer cents without floats', () => {
    expect(parseEuros('12,99')).toBe(1299)
    expect(parseEuros('12.9')).toBe(1290)
    expect(parseEuros('12')).toBe(1200)
    expect(parseEuros('1 299,00 €')).toBe(129900)
    // 0.29 * 100 = 28.999999999999996 avec des flottants
    expect(parseEuros('0,29')).toBe(29)
    expect(parseEuros('12,999')).toBeNull()
    expect(parseEuros('-3')).toBeNull()
    expect(parseEuros('abc')).toBeNull()
  })
  it('writes cents back for the form', () => {
    expect(centsToInput(4990)).toBe('49,90')
    expect(centsToInput(5)).toBe('0,05')
  })
})

describe('product form', () => {
  it('rejects missing fields, a bad price and attributes that are not a JSON object', () => {
    const result = inputOf({ ...EMPTY_FORM, price: '0', attributes: '[1]' })
    expect(result).toEqual({
      errors: {
        name: 'Nom obligatoire.',
        category: 'Catégorie obligatoire.',
        price: 'Le prix doit être supérieur à 0.',
        attributes: 'Objet JSON attendu, par exemple { "dpi_max": 16000 }.',
      },
    })
  })

  it('builds the ProductInput: trimmed, tags split and deduplicated', () => {
    const result = inputOf({ ...EMPTY_FORM, name: ' Souris ', category: 'souris', price: '49,90', tags: 'rgb, sans fil, rgb,', attributes: '{"poids_g": 63}' })
    expect(result).toEqual({
      input: { name: 'Souris', category: 'souris', priceCents: 4990, status: 'active', tags: ['rgb', 'sans fil'], description: null, attributes: { poids_g: 63 } },
    })
  })

  it('sends only the changed fields on update', () => {
    const result = inputOf({ ...formOf(mouse), price: '39,90' })
    if (!('input' in result)) throw new Error('form should be valid')
    expect(changesOf(mouse, result.input)).toEqual({ priceCents: 3990 })
  })
})

describe('queries', () => {
  it('filter leaves empty fields out', () => {
    expect(productFilter({ search: '', category: '', status: '', maxPrice: '' })).toEqual({})
    expect(productFilter({ search: ' razer ', category: 'souris', status: 'inactive', maxPrice: '50' })).toEqual({
      search: 'razer',
      category: 'souris',
      status: 'inactive',
      maxPriceCents: 5000,
    })
  })
  it('asks the names of the products of an order in one request', () => {
    expect(productNamesQuery([3, 5, 3])).toBe('query Names { p3: product(productId: 3) { productId name } p5: product(productId: 5) { productId name } }')
    expect(productNamesQuery([])).toBeNull()
  })
})
