import type { ReactNode } from 'react'

interface KpiProps {
  label: string
  value: string
  hint?: string
  badge?: ReactNode // par exemple si la valeur respecte son objectif (onglet 5)
}

export function Kpi({ label, value, hint, badge }: KpiProps) {
  return (
    <div className="kpi">
      <span className="kpi-label">{label}</span>
      <strong className="kpi-value">{value}</strong>
      {hint && <span className="kpi-hint">{hint}</span>}
      {badge}
    </div>
  )
}
