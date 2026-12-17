// Onglet 2, Commandes : les commandes récentes (GET /v1/orders, un client n'a que les siennes), et pour la commande
// choisie ses lignes et la trace de son Saga (GET /v1/orders/{id}) : stock réservé, payé, confirmé, ou
// compensé. Les rôles autorisés à commander (orders:create) ont aussi un formulaire qui lance le Saga (POST /v1/orders).
import { useState } from 'react'
import { getJson, graphql, postJson } from '../api'
import { ErrorText, Panel } from '../components/Panel'
import { useApi, useGraphql, useQuery } from '../hooks/useApi'
import { PRODUCTS_QUERY, allProducts, productNamesQuery } from '../lib/catalog'
import { formatCents, formatDateTime, formatInt, formatTimeMs } from '../lib/format'
import {
  OUTCOME_LABELS,
  STATUS_LABELS,
  STATUS_TONE,
  STEP_LABELS,
  formatDuration,
  newIdempotencyKey,
  ordersPath,
  sagaDurationMs,
  sagaDetailText,
  sagaGapsMs,
  sagaStages,
  type OrderFilters,
  type StageState,
} from '../lib/orders'
import { can } from '../lib/rbac'
import { ORDER_STATUSES, type Order, type OrderDetail, type OrderStatus, type Product, type ProductPage, type Role } from '../lib/types'

const PAGE = 25

export function Orders({ roles }: { roles: Role[] }) {
  const staff = can(roles, 'orders:read')
  const [filters, setFiltersState] = useState<OrderFilters>({ status: '', customerId: '' })
  const [selected, setSelected] = useState<number | null>(null)
  const [older, setOlder] = useState<Order[]>([])
  const [olderState, setOlderState] = useState<{ loading: boolean; error?: Error; end: boolean }>({ loading: false, end: false })

  const first = useApi<Order[]>(ordersPath(filters, PAGE), 15_000)
  // les pages chargées avec "Plus anciennes" repartent de zéro quand les filtres changent
  const setFilters = (next: OrderFilters) => {
    setFiltersState(next)
    setOlder([])
    setOlderState({ loading: false, end: false })
  }

  const head = first.data ?? []
  const seen = new Set(head.map((o) => o.id))
  const orders = [...head, ...older.filter((o) => !seen.has(o.id))]
  const end = olderState.end || (first.data !== undefined && head.length < PAGE)

  const loadOlder = async () => {
    const last = orders.at(-1)
    if (!last) return
    setOlderState({ loading: true, end: false })
    try {
      const page = await getJson<Order[]>(ordersPath(filters, PAGE, last.created_at))
      setOlder((list) => [...list, ...page])
      setOlderState({ loading: false, end: page.length < PAGE })
    } catch (err) {
      setOlderState({ loading: false, end: false, error: err as Error })
    }
  }

  const onCreated = (order: Order) => {
    setSelected(order.id)
    first.reload()
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Commandes</h1>
        <div className="filters">
          <label className="field-inline">
            Statut
            <select value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value as OrderStatus | '' })}>
              <option value="">Tous</option>
              {ORDER_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {STATUS_LABELS[s]}
                </option>
              ))}
            </select>
          </label>
          {staff && (
            <label className="field-inline">
              Client n°
              <input inputMode="numeric" size={6} value={filters.customerId} placeholder="tous" onChange={(e) => setFilters({ ...filters, customerId: e.target.value })} />
            </label>
          )}
        </div>
      </div>

      {can(roles, 'orders:create') && <NewOrder customerRequired={!roles.includes('customer')} onCreated={onCreated} />}

      <div className="grid-2 grid-orders">
        <Panel
          title={staff ? 'Commandes récentes' : 'Mes commandes'}
          subtitle="Les plus récentes d'abord. Rafraîchi toutes les 15 s."
          error={first.error}
          loading={first.loading}
          empty={orders.length === 0}
          emptyText="Aucune commande pour ces filtres."
        >
          <table className="table table-click">
            <thead>
              <tr>
                <th>Référence</th>
                {staff && <th>Client</th>}
                <th>Statut</th>
                <th className="num">Total</th>
                <th className="num">Passée le</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((o) => (
                <tr key={o.id} className={o.id === selected ? 'row-selected' : undefined} onClick={() => setSelected(o.id)}>
                  <td>
                    <button className="link" onClick={() => setSelected(o.id)} aria-label={`Voir la commande ${o.reference}`}>
                      {o.reference}
                    </button>
                  </td>
                  {staff && <td>{o.customer_name ?? `Client ${o.customer_id}`}</td>}
                  <td>
                    <StatusBadge status={o.status} />
                  </td>
                  <td className="num">{formatCents(o.total_cents)}</td>
                  <td className="num">{formatDateTime(o.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {olderState.error && <ErrorText error={olderState.error} />}
          {orders.length > 0 && !end && (
            <button className="secondary" onClick={loadOlder} disabled={olderState.loading}>
              {olderState.loading ? 'Chargement…' : 'Plus anciennes'}
            </button>
          )}
        </Panel>

        {selected === null ? (
          <Panel title="Détail et Saga">
            <p className="muted">Choisissez une commande pour voir ses lignes et chaque étape de sa Saga.</p>
          </Panel>
        ) : (
          <OrderDetailPanel key={selected} orderId={selected} />
        )}
      </div>
    </div>
  )
}

export function StatusBadge({ status }: { status: OrderStatus }) {
  return <span className={`badge badge-${STATUS_TONE[status]}`}>{STATUS_LABELS[status]}</span>
}

function OrderDetailPanel({ orderId }: { orderId: number }) {
  // une commande pending est suivie toutes les 3 s : la tâche de reprise relance son Saga en quelques secondes
  // (le statut de la dernière réponse est gardé dans l'état, pour que la fréquence de rafraîchissement puisse en dépendre)
  const [lastStatus, setLastStatus] = useState<OrderStatus>()
  const detail = useApi<OrderDetail>(`/v1/orders/${orderId}`, lastStatus === undefined || lastStatus === 'pending' ? 3_000 : undefined)
  const order = detail.data
  if (order && order.status !== lastStatus) setLastStatus(order.status)

  const names = useGraphql<Record<string, { name: string } | null>>(order ? productNamesQuery(order.items.map((i) => i.product_id)) : null)
  const nameOf = (id: number) => names.data?.[`p${id}`]?.name ?? `Produit ${id}`

  return (
    <Panel
      title={order ? `Commande ${order.reference}` : `Commande #${orderId}`}
      subtitle={order ? `${order.customer_name ?? `Client ${order.customer_id}`} · ${formatDateTime(order.created_at)}` : undefined}
      actions={order && <StatusBadge status={order.status} />}
      error={detail.error}
      loading={detail.loading}
      empty={!order}
    >
      {order && (
        <>
          <table className="table">
            <thead>
              <tr>
                <th>Produit</th>
                <th className="num">Qté</th>
                <th className="num">Prix unitaire</th>
                <th className="num">Sous-total</th>
              </tr>
            </thead>
            <tbody>
              {order.items.map((i) => (
                <tr key={i.product_id}>
                  <td>{nameOf(i.product_id)}</td>
                  <td className="num">{formatInt(i.quantity)}</td>
                  <td className="num">{formatCents(i.unit_price_cents)}</td>
                  <td className="num">{formatCents(i.unit_price_cents * i.quantity)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={3}>Total</td>
                <td className="num">
                  <strong>{formatCents(order.total_cents)}</strong>
                </td>
              </tr>
            </tfoot>
          </table>
          <SagaTrace order={order} productName={nameOf} />
        </>
      )}
    </Panel>
  )
}

const STATE_ICON: Record<StageState, { icon: string; label: string }> = {
  ok: { icon: '✓', label: 'Fait' },
  failed: { icon: '✕', label: 'Échec' },
  compensated: { icon: '↺', label: 'Compensé' },
  retrying: { icon: '…', label: 'Service indisponible, reprise automatique' },
  todo: { icon: '○', label: 'À venir' },
  skipped: { icon: '–', label: 'Non exécutée' },
}

function SagaTrace({ order, productName }: { order: OrderDetail; productName: (id: number) => string }) {
  if (order.saga.length === 0) {
    return <p className="muted small">Pas de trace de Saga : commande importée par le jeu de données (make seed), pas passée par POST /v1/orders.</p>
  }
  const stages = sagaStages(order)
  const gaps = sagaGapsMs(order)
  return (
    <div className="saga">
      <div className="saga-head">
        <h3>Saga</h3>
        <span className="muted small">durée {formatDuration(sagaDurationMs(order))}</span>
      </div>
      <ol className="saga-stages">
        {stages.map((s) => (
          <li key={s.step} className={`saga-stage saga-${s.state}`}>
            <span className="saga-icon" aria-hidden>
              {STATE_ICON[s.state].icon}
            </span>
            <div className="saga-body">
              <div className="saga-title">
                <strong>{STEP_LABELS[s.step]}</strong>
                <span className="muted small">{STATE_ICON[s.state].label}</span>
              </div>
              {s.entries.map((e, n) => (
                <p key={n} className="small saga-entry">
                  <time dateTime={e.at}>{formatTimeMs(e.at)}</time>{' '}
                  <span className="saga-gap" title="Temps écoulé depuis la ligne précédente de la Saga (la première : depuis la création de la commande)">
                    +{formatDuration(gaps.get(e) ?? null)}
                  </span>{' '}
                  {OUTCOME_LABELS[e.outcome]} {e.detail && <span className="muted">· {sagaDetailText(e.detail, productName)}</span>}
                </p>
              ))}
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}

interface Line {
  productId: number
  quantity: number
}

/** Passe une commande : le service commandes fixe son prix à partir du catalogue et lance le Saga ; la réponse donne son statut. */
function NewOrder({ customerRequired, onCreated }: { customerRequired: boolean; onCreated: (order: Order) => void }) {
  const [open, setOpen] = useState(false)
  const [lines, setLines] = useState<Line[]>([])
  const [productId, setProductId] = useState('')
  const [quantity, setQuantity] = useState(1)
  const [customerId, setCustomerId] = useState('')
  const [key, setKey] = useState(newIdempotencyKey)
  const [sending, setSending] = useState(false)
  const [result, setResult] = useState<{ order?: Order; replayed?: boolean; error?: Error }>()

  // toutes les souris en vente, pas seulement la première page de 100 (198 dans le catalogue)
  const products = useQuery<Product[]>(open ? 'active-products' : null, (signal) =>
    allProducts(async (limit, offset) => {
      const data = await graphql<{ products: ProductPage }>(PRODUCTS_QUERY, { filter: { status: 'active' }, limit, offset }, signal)
      return data.products
    }),
  )
  const list = products.data ?? []
  const byId = new Map(list.map((p) => [p.productId, p]))
  const total = lines.reduce((sum, l) => sum + (byId.get(l.productId)?.priceCents ?? 0) * l.quantity, 0)

  const add = () => {
    const id = Number(productId)
    if (!id) return
    setLines((all) => {
      const existing = all.find((l) => l.productId === id)
      if (existing) return all.map((l) => (l.productId === id ? { ...l, quantity: Math.min(20, l.quantity + quantity) } : l))
      return [...all, { productId: id, quantity }]
    })
  }

  const send = async () => {
    setSending(true)
    setResult(undefined)
    try {
      const body: Record<string, unknown> = { items: lines.map((l) => ({ product_id: l.productId, quantity: l.quantity })) }
      if (customerRequired) body.customer_id = Number(customerId)
      const { status, data } = await postJson<Order>('/v1/orders', body, { 'Idempotency-Key': key })
      setResult({ order: data, replayed: status === 200 })
      setLines([])
      setKey(newIdempotencyKey())
      onCreated(data)
    } catch (err) {
      // même clé gardée : renvoyer après un 503 reprend la même commande au lieu d'en créer une autre
      setResult({ error: err as Error })
    } finally {
      setSending(false)
    }
  }

  if (!open) {
    return (
      <div>
        <button onClick={() => setOpen(true)}>Nouvelle commande</button>
      </div>
    )
  }

  const canSend = lines.length > 0 && (!customerRequired || /^\d+$/.test(customerId.trim())) && !sending
  return (
    <Panel
      title="Nouvelle commande"
      subtitle="Le prix vient du catalogue ; la Saga réserve le stock, paie puis confirme, ou libère le stock si le paiement est refusé."
      actions={
        <button className="link" onClick={() => setOpen(false)}>
          Fermer
        </button>
      }
      error={products.error}
    >
      <div className="form-row">
        {customerRequired && (
          <label className="field">
            Client n°
            <input inputMode="numeric" size={6} value={customerId} onChange={(e) => setCustomerId(e.target.value)} />
          </label>
        )}
        <label className="field field-grow">
          Produit
          <select value={productId} onChange={(e) => setProductId(e.target.value)} disabled={list.length === 0}>
            <option value="">{products.loading ? 'Chargement…' : 'Choisir un produit'}</option>
            {list.map((p) => (
              <option key={p.productId} value={p.productId}>
                {p.name} · {formatCents(p.priceCents)}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          Quantité
          <input type="number" min={1} max={20} value={quantity} onChange={(e) => setQuantity(Math.min(20, Math.max(1, Number(e.target.value) || 1)))} />
        </label>
        <button className="secondary" onClick={add} disabled={!productId}>
          Ajouter
        </button>
      </div>
      {lines.length > 0 && (
        <table className="table">
          <tbody>
            {lines.map((l) => (
              <tr key={l.productId}>
                <td>{byId.get(l.productId)?.name ?? `Produit ${l.productId}`}</td>
                <td className="num">× {l.quantity}</td>
                <td className="num">{formatCents((byId.get(l.productId)?.priceCents ?? 0) * l.quantity)}</td>
                <td className="num">
                  <button className="link" onClick={() => setLines(lines.filter((x) => x.productId !== l.productId))}>
                    Retirer
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td colSpan={2}>Total estimé</td>
              <td className="num">
                <strong>{formatCents(total)}</strong>
              </td>
              <td />
            </tr>
          </tfoot>
        </table>
      )}
      <div className="form-actions">
        <button onClick={send} disabled={!canSend}>
          {sending ? 'Saga en cours…' : 'Passer la commande'}
        </button>
        <span className="muted small">Clé d'idempotence {key.slice(0, 12)}…</span>
      </div>
      {result?.order && (
        <p className={`notice ${STATUS_TONE[result.order.status] === 'critical' ? 'notice-error' : 'notice-ok'}`} role="status">
          {result.replayed ? 'Commande déjà reçue avec cette clé : ' : 'Commande '}
          {result.order.reference} : {STATUS_LABELS[result.order.status]} ({formatCents(result.order.total_cents)}). Sa Saga est affichée à droite.
        </p>
      )}
      {result?.error && <ErrorText error={result.error} />}
    </Panel>
  )
}

