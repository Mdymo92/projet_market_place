import { describe, expect, it } from 'vitest'
import photos from './mouse-photos.json'
import { photoCredit, photoUrl } from './photos'

const credits = { '7': { source: 'https://example.com/m7.jpg', origin: 'manufacturer' as const } }

describe('mouse photos', () => {
  it('points to the stored photo of a seeded product', () => {
    expect(photoUrl(7, credits)).toBe('/mice/7.webp')
    expect(photoCredit(7, credits)?.origin).toBe('manufacturer')
  })

  it('has no photo for a product created later, so the drawing is used', () => {
    expect(photoUrl(999, credits)).toBeNull()
    expect(photoUrl(null, credits)).toBeNull()
    expect(photoCredit(999, credits)).toBeNull()
  })
})

describe('shipped photos', () => {
  it('has one file in public/mice for each product listed in mouse-photos.json, and no other', () => {
    const files = Object.keys(import.meta.glob('../../public/mice/*.webp')).map((p) => p.split('/').pop()!.replace('.webp', ''))
    const listed = Object.keys(photos)
    expect(files.sort()).toEqual(listed.sort())
    expect(listed.length).toBeGreaterThan(150)
  })
})
