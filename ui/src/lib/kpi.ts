// Tab 5: how a performance KPI of GET /v1/dashboard/performance is written and judged against its objective.
import type { Indicator, KpiUnit } from './types'

const oneDecimal = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1 })
const twoDecimals = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 2 })
const integer = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 0 })
const percent = new Intl.NumberFormat('fr-FR', { style: 'percent', maximumFractionDigits: 2 })

/** A value with its unit, in French: "1,25 /s", "129 ms", "1,3 s", "0,5 %". */
export function formatKpi(value: number | null | undefined, unit: KpiUnit): string {
  if (value == null) return '–'
  switch (unit) {
    case 'per_s':
      return `${(value < 10 ? twoDecimals : oneDecimal).format(value)} /s`
    case 'ms':
      return value >= 1000 ? `${oneDecimal.format(value / 1000)} s` : `${integer.format(value)} ms`
    case 's':
      return `${integer.format(value)} s`
    case 'ratio':
      return percent.format(value)
    case 'count':
      return integer.format(value)
  }
}

export type KpiStatus = 'ok' | 'over' | 'followed' | 'no-data'

/** ok / over the objective / followed without objective / no data (no traffic, or the component is down). */
export function kpiStatus(indicator: Pick<Indicator, 'value' | 'objective'>): KpiStatus {
  if (indicator.value == null) return 'no-data'
  if (indicator.objective == null) return 'followed'
  return indicator.value <= indicator.objective ? 'ok' : 'over'
}

/** Highest value of the window, gaps left out (null when the whole window is empty). */
export function peak(values: readonly (number | null)[]): number | null {
  const known = values.filter((v): v is number => v != null)
  return known.length ? Math.max(...known) : null
}
