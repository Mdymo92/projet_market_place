// Onglet 1, Vue d'ensemble : KPI du jour (lake), commandes par heure, KPI par minute (streaming),
// top produits, et pour les rôles autorisés (dashboard:ops) le stock bas et les alertes en direct.
import { useState } from 'react'
import { AlertCountLine, AlertList, StreamBadge } from '../components/AlertList'
import { BarChart } from '../components/BarChart'
import { Kpi } from '../components/Kpi'
import { LineChart } from '../components/LineChart'
import { LowStockTable } from '../components/LowStockTable'
import { Panel } from '../components/Panel'
import { useAlerts } from '../hooks/useAlerts'
import { useApi } from '../hooks/useApi'
import { formatCents, formatDateTime, formatDay, formatHour, formatInt, formatRate, todayInParis } from '../lib/format'
import { can } from '../lib/rbac'
import type { AlertType, HourPoint, LowStockLine, MinuteKpis, Role, Summary, TopProduct } from '../lib/types'

// listées une par une ; les paniers abandonnés (une centaine par jour) sont comptés sur une seule ligne à la place
const LISTED_ALERTS: AlertType[] = ['order_spike', 'payment_failure', 'warehouse_saturation', 'low_stock']
const COUNTED_ALERTS: AlertType[] = ['abandoned_cart']

export function Overview({ roles }: { roles: Role[] }) {
  const ops = can(roles, 'dashboard:ops')
  const [day, setDay] = useState(todayInParis())
  const q = `day=${day}`

  const summary = useApi<Summary>(`/v1/dashboard/summary?${q}`, 60_000)
  const hourly = useApi<HourPoint[]>(`/v1/dashboard/hourly-orders?${q}`, 60_000)
  const daily = useApi<Summary[]>('/v1/dashboard/daily?days=7', 300_000)
  const top = useApi<TopProduct[]>(`/v1/dashboard/top-products?${q}&limit=5`, 60_000)
  const realtime = useApi<MinuteKpis[]>('/v1/dashboard/realtime?minutes=30', 10_000)

  const s = summary.data
  return (
    <div className="page">
      <div className="page-head">
        <h1>Vue d'ensemble</h1>
        <label className="field-inline">
          Jour
          <input type="date" value={day} max={todayInParis()} onChange={(e) => e.target.value && setDay(e.target.value)} />
        </label>
      </div>

      <Panel
        title="Indicateurs du jour"
        subtitle={s ? `Lake calculé le ${formatDateTime(s.data_as_of)}${s.data_as_of ? '' : ' (pas encore lancé : make lake)'}` : undefined}
        error={summary.error}
        loading={summary.loading}
        empty={!s}
      >
        {s && (
          <div className="kpis">
            <Kpi label="Chiffre d'affaires" value={formatCents(s.revenue_today_cents)} />
            <Kpi label="Commandes payées" value={formatInt(s.orders_today)} hint={`${formatInt(s.orders_placed)} passées`} />
            <Kpi label="Panier moyen" value={formatCents(s.average_basket_cents)} />
            <Kpi label="Paiements échoués" value={formatInt(s.failed_payments)} />
            <Kpi label="Sessions" value={formatInt(s.sessions)} />
            <Kpi label="Passage en caisse" value={formatRate(s.conversion_rate)} hint="sessions qui commencent un paiement" />
            <Kpi label="Paniers abandonnés" value={formatInt(s.abandoned_carts)} />
            <Kpi label="Taux de rupture" value={formatRate(s.stockout_rate)} />
          </div>
        )}
      </Panel>

      <div className="grid-2">
        <Panel title="Commandes par heure" subtitle={formatDay(day)} error={hourly.error} loading={hourly.loading} empty={!hourly.data?.length}>
          {hourly.data && (
            <BarChart
              ariaLabel="Commandes par heure"
              labelEvery={3}
              bars={hourly.data.map((p) => ({
                key: p.hour,
                label: formatHour(p.hour).slice(0, 2) + 'h',
                value: p.orders,
                tooltip: `${formatHour(p.hour)} : ${formatInt(p.orders)} commandes, ${formatCents(p.revenue_cents)}`,
              }))}
            />
          )}
        </Panel>

        <Panel
          title="Temps réel, par minute"
          subtitle="Job Spark streaming, 30 dernières minutes (rafraîchi toutes les 10 s)"
          error={realtime.error}
          loading={realtime.loading}
          empty={!realtime.data?.length}
          emptyText="Aucun événement ces 30 dernières minutes."
        >
          {realtime.data && realtime.data.length > 0 && (
            <LineChart
              ariaLabel="Checkouts et commandes par minute"
              labels={realtime.data.map((m) => formatHour(m.window_start))}
              series={[
                { name: 'Checkouts', className: 'series-1', values: realtime.data.map((m) => m.checkouts) },
                { name: 'Commandes', className: 'series-2', values: realtime.data.map((m) => m.orders) },
              ]}
            />
          )}
        </Panel>
      </div>

      <div className="grid-2">
        <Panel title="Chiffre d'affaires, 7 derniers jours" error={daily.error} loading={daily.loading} empty={!daily.data?.length}>
          {daily.data && (
            <BarChart
              ariaLabel="Chiffre d'affaires par jour"
              bars={daily.data.map((d) => ({
                key: d.day,
                label: formatDay(d.day),
                value: d.revenue_today_cents,
                tooltip: `${formatDay(d.day)} : ${formatCents(d.revenue_today_cents)}, ${formatInt(d.orders_today)} commandes`,
              }))}
            />
          )}
        </Panel>

        <Panel title="Meilleures ventes" subtitle={formatDay(day)} error={top.error} loading={top.loading} empty={!top.data?.length}>
          <table className="table">
            <thead>
              <tr>
                <th>#</th>
                <th>Produit</th>
                <th className="num">Unités</th>
                <th className="num">CA</th>
              </tr>
            </thead>
            <tbody>
              {top.data?.map((p) => (
                <tr key={p.product_id}>
                  <td>{p.rank}</td>
                  <td>{p.product_name ?? `Produit ${p.product_id}`}</td>
                  <td className="num">{formatInt(p.units)}</td>
                  <td className="num">{formatCents(p.revenue_cents)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      </div>

      {ops && <OpsPanels />}
    </div>
  )
}

/** Monté seulement pour admin, analyst et logistics : l'API répond 403 aux autres. */
function OpsPanels() {
  const lowStock = useApi<LowStockLine[]>('/v1/dashboard/low-stock?threshold=10', 30_000)
  const { alerts, status, error, liveIds, counts } = useAlerts(LISTED_ALERTS, 20, COUNTED_ALERTS)
  const carts = counts.abandoned_cart
  return (
    <div className="grid-2">
      <Panel
        title="Alertes"
        subtitle="Les plus graves en premier"
        actions={<StreamBadge status={status} />}
        error={error}
        empty={alerts.length === 0 && !carts?.last}
        emptyText="Aucune alerte."
      >
        <AlertCountLine label="Paniers abandonnés" count={carts} />
        <AlertList alerts={alerts} liveIds={liveIds} />
      </Panel>
      <Panel title="Stock bas" subtitle="10 unités ou moins, stock en direct" error={lowStock.error} loading={lowStock.loading} empty={!lowStock.data?.length}>
        <LowStockTable lines={lowStock.data?.slice(0, 10) ?? []} />
      </Panel>
    </div>
  )
}
