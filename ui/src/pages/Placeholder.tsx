import type { Tab } from '../lib/rbac'

const PLANNED: Record<string, string> = {
  observability: '/v1/dashboard/services-health + lien Grafana',
}

/** Tab 5 is not written yet: the shell already shows them to the right roles. */
export function Placeholder({ tab }: { tab: Tab }) {
  return (
    <div className="page">
      <div className="page-head">
        <h1>{tab.label}</h1>
      </div>
      <section className="panel">
        <p className="muted">Onglet {tab.number} à venir. Source prévue : {PLANNED[tab.id]}.</p>
      </section>
    </div>
  )
}
