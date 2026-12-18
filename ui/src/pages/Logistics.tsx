// Onglet 4, Logistique : taux de remplissage en direct de chaque entrepôt (API Stock via la Dashboard API),
// unités expédiées aujourd'hui (lake), stock bas avec un seuil choisi, et les alertes logistiques en direct.
import { useState } from 'react'
import { AlertList, StreamBadge } from '../components/AlertList'
import { Kpi } from '../components/Kpi'
import { LowStockTable } from '../components/LowStockTable'
import { Panel } from '../components/Panel'
import { useAlerts } from '../hooks/useAlerts'
import { useApi } from '../hooks/useApi'
import { formatInt, formatRate } from '../lib/format'
import type { AlertType, LowStockLine, WarehouseLine } from '../lib/types'

const LOGISTICS_ALERTS: AlertType[] = ['warehouse_saturation', 'low_stock']

export function Logistics() {
  const [threshold, setThreshold] = useState(10)
  const warehouses = useApi<WarehouseLine[]>('/v1/dashboard/warehouses', 30_000)
  const lowStock = useApi<LowStockLine[]>(`/v1/dashboard/low-stock?threshold=${threshold}`, 30_000)
  const { alerts, status, error, liveIds } = useAlerts(LOGISTICS_ALERTS, 30)

  const list = warehouses.data ?? []
  const stored = list.reduce((sum, w) => sum + w.stored_units, 0)
  const capacity = list.reduce((sum, w) => sum + w.capacity_units, 0)
  const shipped = list.reduce((sum, w) => sum + w.units_shipped_today, 0)
  const saturated = list.filter((w) => w.near_saturation).length

  return (
    <div className="page">
      <div className="page-head">
        <h1>Logistique</h1>
      </div>

      <Panel
        title="Entrepôts"
        subtitle="Remplissage en direct (Stock API), unités expédiées aujourd'hui (lake). Rafraîchi toutes les 30 s."
        error={warehouses.error}
        loading={warehouses.loading}
        empty={list.length === 0}
      >
        <div className="kpis">
          <Kpi label="Remplissage global" value={formatRate(capacity ? stored / capacity : null)} hint={`${formatInt(stored)} / ${formatInt(capacity)} unités`} />
          <Kpi label="Expédiées aujourd'hui" value={formatInt(shipped)} />
          <Kpi label="Entrepôts > 90 %" value={formatInt(saturated)} hint={`sur ${list.length}`} />
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>Entrepôt</th>
              <th className="fill-col">Remplissage</th>
              <th className="num">Stock / capacité</th>
              <th className="num">Expédiées</th>
            </tr>
          </thead>
          <tbody>
            {list.map((w) => (
              <tr key={w.warehouse_id}>
                <td>
                  {w.warehouse}
                  {w.near_saturation && (
                    <span className="badge badge-critical" title="Remplissage au-dessus de 90 %">
                      ⛔ Saturation
                    </span>
                  )}
                </td>
                <td>
                  <FillBar rate={w.fill_rate} saturated={w.near_saturation} />
                </td>
                <td className="num">
                  {formatInt(w.stored_units)} / {formatInt(w.capacity_units)}
                </td>
                <td className="num">{formatInt(w.units_shipped_today)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>

      <div className="grid-2">
        <Panel title="Alertes logistiques" subtitle="Saturation d'entrepôt et stock bas, les plus récentes d'abord" actions={<StreamBadge status={status} />} error={error} empty={alerts.length === 0} emptyText="Aucune alerte logistique.">
          <AlertList alerts={alerts} liveIds={liveIds} order="date" />
        </Panel>

        <Panel
          title="Stock bas"
          actions={
            <label className="field-inline">
              Seuil
              <input type="number" min={0} max={1000} value={threshold} onChange={(e) => setThreshold(Math.max(0, Number(e.target.value) || 0))} />
            </label>
          }
          error={lowStock.error}
          loading={lowStock.loading}
          empty={!lowStock.data?.length}
          emptyText={`Aucun produit à ${threshold} unités ou moins.`}
        >
          <LowStockTable lines={lowStock.data ?? []} />
        </Panel>
      </div>
    </div>
  )
}

function FillBar({ rate, saturated }: { rate: number; saturated: boolean }) {
  const pct = Math.max(0, Math.min(1, rate))
  return (
    <div className="fill" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(rate * 100)} aria-label="Remplissage">
      <div className="fill-track">
        <div className={`fill-bar ${saturated ? 'fill-critical' : rate > 0.75 ? 'fill-warning' : ''}`} style={{ width: `${pct * 100}%` }} />
      </div>
      <span className="fill-text">{formatRate(rate)}</span>
    </div>
  )
}
