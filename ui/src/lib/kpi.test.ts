import { describe, expect, it } from 'vitest'
import { formatKpi, kpiStatus, peak } from './kpi'

const plain = (s: string) => s.replace(/\s/g, ' ')

describe('kpi', () => {
  it('writes each unit the French way', () => {
    expect(plain(formatKpi(1.254, 'per_s'))).toBe('1,25 /s')
    expect(plain(formatKpi(23.46, 'per_s'))).toBe('23,5 /s')
    expect(plain(formatKpi(129.4, 'ms'))).toBe('129 ms')
    expect(plain(formatKpi(1520, 'ms'))).toBe('1,5 s')
    expect(plain(formatKpi(0.005, 'ratio'))).toBe('0,5 %')
    expect(plain(formatKpi(1234, 'count'))).toBe('1 234')
    expect(formatKpi(null, 'ms')).toBe('–')
  })

  it('judges a value against its objective (the objective itself is allowed)', () => {
    expect(kpiStatus({ value: 1000, objective: 1000 })).toBe('ok')
    expect(kpiStatus({ value: 1001, objective: 1000 })).toBe('over')
    expect(kpiStatus({ value: 0, objective: null })).toBe('followed')
    expect(kpiStatus({ value: null, objective: 500 })).toBe('no-data')
  })

  it('finds the peak of a window with gaps', () => {
    expect(peak([null, 3, 9, null, 4])).toBe(9)
    expect(peak([null, null])).toBeNull()
  })
})
