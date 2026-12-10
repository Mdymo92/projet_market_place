import type { ReactNode } from 'react'

interface KpiProps {
  label: string
  value: string
  hint?: string
  badge?: ReactNode // e.g. whether the value is within its objective (tab 5)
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
