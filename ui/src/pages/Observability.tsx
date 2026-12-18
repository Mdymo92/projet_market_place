// Onglet 5, Observabilité (admin) : les KPI de performance en direct (latence, débit, transfert de données) par rapport à leurs
// objectifs, sur les dernières minutes, et la santé de chaque service. Tout vient de Prometheus via la
// Dashboard API (/v1/dashboard/performance et /services-health), avec les mêmes définitions que Grafana
// (observability/prometheus/kpis.yml) ; objectifs et raisons dans docs/performance.md.
import { useState } from 'react'
import { Kpi } from '../components/Kpi'
import { LineChart, type Series } from '../components/LineChart'
import { Panel } from '../components/Panel'
import { useApi } from '../hooks/useApi'
import { formatHour, formatRate, formatTime } from '../lib/format'
import { formatKpi, kpiStatus, peak } from '../lib/kpi'
import type { Indicator, KpiGroup, KpiUnit, Performance, ServiceHealth } from '../lib/types'

const WINDOWS = [15, 30, 60, 180]
// noms courts pour les bouts de ligne des graphiques (les tuiles au-dessus donnent le libellé complet)
const SHORT: Record<string, string> = {
  gateway_rps: 'Kong',
  orders_per_s: 'Commandes',
  kafka_msgs_per_s: 'Kafka',
  orders_p95_ms: 'Commande',
  reads_p95_ms: 'Lectures',
  gateway_p95_ms: 'Kong',
  kafka_lag: 'Retard Kafka',
  outbox_pending: 'Outbox',
  ingest_latency_ms: 'Max / minute',
}
const GROUPS: { id: KpiGroup; title: string }[] = [
  { id: 'throughput', title: 'Débit' },
  { id: 'latency', title: 'Latence' },
  { id: 'health', title: 'Santé du transfert' },
]
// les outils eux-mêmes, sur la même machine que la passerelle (ports de docker-compose.yml)
const host = typeof window === 'undefined' ? 'localhost' : window.location.hostname
const TOOLS = [
  { label: 'Grafana, KPIs de performance', url: `http://${host}:3000/d/market-kpis` },
  { label: 'Prometheus', url: `http://${host}:9090/alerts` },
  { label: 'Jaeger (traces du Saga)', url: `http://${host}:16686/search?service=orders-service` },
]

export function Observability() {
  const [minutes, setMinutes] = useState(30)
  const perf = useApi<Performance>(`/v1/dashboard/performance?minutes=${minutes}`, 10_000)
  const health = useApi<ServiceHealth[]>('/v1/dashboard/services-health', 10_000)

  const p = perf.data
  const byId = new Map(p?.indicators.map((i) => [i.id, i]))
  const labels = p?.times.map((t) => (minutes > 60 ? formatHour(t) : formatTime(t))) ?? []
  const pick = (...ids: string[]) => ids.map((id) => byId.get(id)).filter((i): i is Indicator => i !== undefined)

  return (
    <div className="page">
      <div className="page-head">
        <h1>Observabilité</h1>
        <label className="field-inline">
          Fenêtre
          <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
            {WINDOWS.map((m) => (
              <option key={m} value={m}>
                {m < 60 ? `${m} min` : `${m / 60} h`}
              </option>
            ))}
          </select>
        </label>
      </div>

      <Panel
        title="Indicateurs de performance"
        subtitle="Valeur de la dernière minute, comparée à son objectif. Prometheus, rafraîchi toutes les 10 s."
        error={perf.error}
        loading={perf.loading}
        empty={!p}
      >
        {p &&
          GROUPS.map((g) => (
            <div className="kpi-group" key={g.id}>
              <h3>{g.title}</h3>
              <div className="kpis">
                {p.indicators
                  .filter((i) => i.group === g.id)
                  .map((i) => (
                    <IndicatorTile key={i.id} indicator={i} />
                  ))}
              </div>
            </div>
          ))}
      </Panel>

      <div className="grid-2">
        <TrendPanel title="Débit" subtitle="Par seconde, sur la dernière minute glissante" indicators={pick('gateway_rps', 'orders_per_s', 'kafka_msgs_per_s')} labels={labels} unit="per_s" state={perf} />
        <TrendPanel
          title="Latence (p95)"
          subtitle="95 % des réponses sont plus rapides que la courbe"
          indicators={pick('orders_p95_ms', 'reads_p95_ms', 'gateway_p95_ms')}
          labels={labels}
          unit="ms"
          state={perf}
          threshold={{ value: 1000, label: 'objectif commande : 1 s' }}
        />
      </div>

      <div className="grid-2">
        <TrendPanel
          title="Retard des consommateurs Kafka"
          subtitle="Messages pas encore lus, en secondes de trafic. Spark lit toutes les 10 s : environ 10 s attendent toujours"
          indicators={pick('kafka_lag')}
          labels={labels}
          unit="s"
          state={perf}
          threshold={{ value: 60, label: 'objectif : 60 s' }}
        />
        <TrendPanel
          title="Temps réel : événement → Kafka"
          subtitle="Maximum par minute, mesuré par le job Spark streaming (objectif : moins d'1 s)"
          indicators={pick('ingest_latency_ms')}
          labels={labels}
          unit="ms"
          state={perf}
        />
      </div>

      <div className="grid-2">
        <Panel title="Santé des services" subtitle="Dernière minute, par service (Prometheus)" error={health.error} loading={health.loading} empty={!health.data?.length}>
          <table className="table">
            <thead>
              <tr>
                <th>Service</th>
                <th>État</th>
                <th className="num">Requêtes /s</th>
                <th className="num">p95</th>
                <th className="num">Erreurs</th>
              </tr>
            </thead>
            <tbody>
              {health.data?.map((h) => (
                <tr key={h.service}>
                  <td>{h.service}</td>
                  <td>
                    <HealthBadge status={h.status} />
                  </td>
                  <td className="num">{formatKpi(h.requests_per_s, 'per_s')}</td>
                  <td className="num">{formatKpi(h.p95_latency_ms, 'ms')}</td>
                  <td className="num">{formatRate(h.error_rate)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">Dégradé : plus de 5 % d'erreurs ou p95 au-dessus d'1 s. Arrêté : Prometheus ne joint plus le service.</p>
        </Panel>

        <Panel title="Outils" subtitle="Les mêmes indicateurs en détail, les traces et les alertes">
          <ul className="tool-links">
            {TOOLS.map((t) => (
              <li key={t.url}>
                <a href={t.url} target="_blank" rel="noreferrer">
                  {t.label} ↗
                </a>
              </li>
            ))}
          </ul>
          <p className="muted small">Grafana demande le compte administrateur du fichier .env (GRAFANA_ADMIN_USER).</p>
        </Panel>
      </div>
    </div>
  )
}

const STATUS_BADGE = {
  ok: { className: 'badge badge-good', text: '✓ Objectif tenu' },
  over: { className: 'badge badge-critical', text: '⚠ Objectif dépassé' },
  followed: { className: 'badge badge-neutral', text: 'Suivi, sans seuil' },
  'no-data': { className: 'badge badge-neutral', text: 'Pas de donnée' },
} as const

function IndicatorTile({ indicator: i }: { indicator: Indicator }) {
  const status = STATUS_BADGE[kpiStatus(i)]
  const hint = [i.objective != null ? `objectif ≤ ${formatKpi(i.objective, i.unit)}` : null, `pic : ${formatKpi(peak(i.values), i.unit)}`]
    .filter(Boolean)
    .join(' · ')
  return <Kpi label={i.label} value={formatKpi(i.value, i.unit)} hint={hint} badge={<span className={status.className}>{status.text}</span>} />
}

interface TrendPanelProps {
  title: string
  subtitle: string
  indicators: Indicator[]
  labels: string[]
  unit: KpiUnit
  state: { error?: Error; loading: boolean }
  threshold?: { value: number; label: string }
}

function TrendPanel({ title, subtitle, indicators, labels, unit, state, threshold }: TrendPanelProps) {
  const series: Series[] = indicators.map((i, k) => ({ name: SHORT[i.id] ?? i.label, className: `series-${k + 1}`, values: i.values }))
  const empty = series.every((s) => s.values.every((v) => v == null))
  return (
    <Panel title={title} subtitle={subtitle} error={state.error} loading={state.loading} empty={empty} emptyText="Pas encore de mesure sur cette fenêtre.">
      {!empty && <LineChart ariaLabel={title} labels={labels} series={series} format={(v) => formatKpi(v, unit)} threshold={threshold} />}
    </Panel>
  )
}

function HealthBadge({ status }: { status: ServiceHealth['status'] }) {
  if (status === 'ok') return <span className="badge badge-good">✓ OK</span>
  if (status === 'degraded') return <span className="badge badge-warning">⚠ Dégradé</span>
  return <span className="badge badge-critical">⛔ Arrêté</span>
}
