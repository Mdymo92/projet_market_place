interface KpiProps {
  label: string
  value: string
  hint?: string
}

export function Kpi({ label, value, hint }: KpiProps) {
  return (
    <div className="kpi">
      <span className="kpi-label">{label}</span>
      <strong className="kpi-value">{value}</strong>
      {hint && <span className="kpi-hint">{hint}</span>}
    </div>
  )
}
