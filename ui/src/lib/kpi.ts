// Onglet 5 : comment un KPI de performance de GET /v1/dashboard/performance est écrit et jugé par rapport à son objectif.
import type { Indicator, KpiUnit } from './types'

const oneDecimal = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 1 })
const twoDecimals = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 2 })
const integer = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 0 })
const percent = new Intl.NumberFormat('fr-FR', { style: 'percent', maximumFractionDigits: 2 })

/** Une valeur avec son unité, en français : "1,25 /s", "129 ms", "1,3 s", "0,5 %". */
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

/** ok / au-dessus de l'objectif / suivi sans objectif / pas de donnée (pas de trafic, ou le composant est tombé). */
export function kpiStatus(indicator: Pick<Indicator, 'value' | 'objective'>): KpiStatus {
  if (indicator.value == null) return 'no-data'
  if (indicator.objective == null) return 'followed'
  return indicator.value <= indicator.objective ? 'ok' : 'over'
}

/** Valeur la plus haute de la fenêtre, trous laissés de côté (null quand toute la fenêtre est vide). */
export function peak(values: readonly (number | null)[]): number | null {
  const known = values.filter((v): v is number => v != null)
  return known.length ? Math.max(...known) : null
}
