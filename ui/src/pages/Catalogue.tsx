// Onglet 3, Catalogue : les produits du service catalogue (POST /graphql), recherchés et filtrés, avec les
// attributs propres à la catégorie de chacun. Les rôles avec catalog:write (admin, catalog_manager) peuvent aussi créer,
// modifier, archiver et supprimer des produits. Les clients voient la boutique : produits actifs seulement (le service filtre).
// Chaque fiche finit par "Souris similaires", calculées par le lake (Spark) à partir des specs, des clics et des commandes.
import { useEffect, useState, type ReactNode } from 'react'
import { graphql } from '../api'
import { MousePicture } from '../components/MousePicture'
import { ErrorText, Panel } from '../components/Panel'
import { useApi, useGraphql } from '../hooks/useApi'
import {
  ARCHIVE_PRODUCT,
  CATEGORIES_QUERY,
  CREATE_PRODUCT,
  DELETE_PRODUCT,
  EMPTY_FORM,
  PRODUCT_QUERY,
  PRODUCTS_QUERY,
  UPDATE_PRODUCT,
  changesOf,
  formOf,
  inputOf,
  productFilter,
  type CatalogFilters,
  type FormErrors,
  type ProductForm,
} from '../lib/catalog'
import { formatCents, formatDateTime, formatGrams, formatInt } from '../lib/format'
import { frenchMessage } from '../lib/errors'
import { can } from '../lib/rbac'
import { matchPercent, scoreBreakdown, similarPath, topReasons } from '../lib/similar'
import { gauge, hueOf, isUltralight, specsOf, STOCK_LABELS, stockLevel } from '../lib/specs'
import type { Product, ProductPage, ProductStatus, Role, SimilarProducts } from '../lib/types'

const PAGE = 20

type Editing = { mode: 'create' } | { mode: 'edit'; product: Product } | null

export function Catalogue({ roles }: { roles: Role[] }) {
  const writer = can(roles, 'catalog:write')
  // le personnel voit aussi les produits archivés ; la vue boutique (client) ne reçoit du service que les actifs
  const staff = roles.some((r) => r !== 'customer')
  const [filters, setFilters] = useState<CatalogFilters>({ search: '', category: '', status: '', maxPrice: '' })
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<Product | null>(null)
  const [editing, setEditing] = useState<Editing>(null)
  const [notice, setNotice] = useState<string>()
  const [view, setView] = useState<'grid' | 'list'>('grid')

  // la zone de recherche interroge le service 300 ms après la dernière touche, pas à chaque touche
  const [search, setSearch] = useState('')
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setFilters((f) => (f.search === search ? f : { ...f, search }))
      setOffset(0)
    }, 300)
    return () => window.clearTimeout(timer)
  }, [search])

  const page = useGraphql<{ products: ProductPage }>(PRODUCTS_QUERY, { filter: productFilter(filters), limit: PAGE, offset })
  const categories = useGraphql<{ categories: string[] }>(CATEGORIES_QUERY)
  const items = page.data?.products.items ?? []
  const total = page.data?.products.total ?? 0

  const setFilter = (change: Partial<CatalogFilters>) => {
    setFilters({ ...filters, ...change })
    setOffset(0)
  }

  // une "souris similaire" peut être sur une autre page de la liste : la demander au catalogue
  const openProduct = async (productId: number) => {
    try {
      const { product } = await graphql<{ product: Product | null }>(PRODUCT_QUERY, { id: productId })
      if (product) {
        setSelected(product)
        setNotice(undefined)
      } else setNotice(`Le produit n° ${productId} n'est plus en vente.`)
    } catch (err) {
      setNotice(`Impossible d'ouvrir le produit n° ${productId} : ${frenchMessage((err as Error).message)}`)
    }
  }

  const afterChange = (product: Product | null, message: string) => {
    setSelected(product)
    setEditing(null)
    setNotice(message)
    page.reload()
    categories.reload()
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Catalogue</h1>
        {writer && (
          <button
            onClick={() => {
              setEditing({ mode: 'create' })
              setNotice(undefined)
            }}
          >
            Nouveau produit
          </button>
        )}
      </div>

      <section className="panel filters">
        <label className="field field-grow">
          Recherche
          <input type="search" placeholder="nom, description…" value={search} onChange={(e) => setSearch(e.target.value)} />
        </label>
        <div className="field">
          Catégorie
          <div className="chips" role="group" aria-label="Catégorie">
            {['', ...(categories.data?.categories ?? [])].map((c) => (
              <button key={c || 'all'} className={`chip ${filters.category === c ? 'chip-on' : ''}`} aria-pressed={filters.category === c} onClick={() => setFilter({ category: c })}>
                {c ? c.replace(/^souris gamer /i, '').replace(/^./, (l) => l.toUpperCase()) : 'Toutes'}
              </button>
            ))}
          </div>
        </div>
        {staff && (
          <label className="field">
            Statut
            <select value={filters.status} onChange={(e) => setFilter({ status: e.target.value as ProductStatus | '' })}>
              <option value="">Tous</option>
              <option value="active">Actif</option>
              <option value="inactive">Archivé</option>
            </select>
          </label>
        )}
        <label className="field">
          Prix max (€)
          <input inputMode="decimal" size={7} value={filters.maxPrice} onChange={(e) => setFilter({ maxPrice: e.target.value })} />
        </label>
      </section>

      {notice && (
        <p className="notice notice-ok" role="status">
          {notice}
        </p>
      )}

      {editing && (
        <ProductEditor
          key={editing.mode === 'edit' ? editing.product.productId : 'new'}
          editing={editing}
          categories={categories.data?.categories ?? []}
          onClose={() => setEditing(null)}
          onSaved={(p) => afterChange(p, editing.mode === 'create' ? `Produit n° ${p.productId} créé.` : `Produit n° ${p.productId} mis à jour.`)}
        />
      )}

      <div className="catalog-layout">
        <Panel
          title="Produits"
          subtitle={page.data ? `${formatInt(total)} produit${total > 1 ? 's' : ''}${staff ? '' : ' en vente'}` : undefined}
          actions={
            <div className="view-switch" role="group" aria-label="Affichage">
              <button className={view === 'grid' ? 'chip chip-on' : 'chip'} aria-pressed={view === 'grid'} onClick={() => setView('grid')} title="Cartes">
                ▦ Cartes
              </button>
              <button className={view === 'list' ? 'chip chip-on' : 'chip'} aria-pressed={view === 'list'} onClick={() => setView('list')} title="Liste">
                ☰ Liste
              </button>
            </div>
          }
          error={page.error}
          loading={page.loading}
          empty={items.length === 0}
          emptyText="Aucun produit pour ces filtres."
        >
          {view === 'grid' ? (
            <div className="pgrid">
              {items.map((p) => (
                <ProductTile key={p.productId} product={p} selected={p.productId === selected?.productId} onSelect={() => setSelected(p)} />
              ))}
            </div>
          ) : (
            <table className="table table-click">
              <thead>
                <tr>
                  <th>Produit</th>
                  <th>Marque</th>
                  <th className="num">Poids</th>
                  <th className="num">DPI max</th>
                  <th className="num">Prix</th>
                  <th className="num">Stock</th>
                </tr>
              </thead>
              <tbody>
                {items.map((p) => {
                  const specs = specsOf(p)
                  return (
                    <tr key={p.productId} className={p.productId === selected?.productId ? 'row-selected' : undefined} onClick={() => setSelected(p)}>
                      <td>
                        <button className="link" onClick={() => setSelected(p)}>
                          {p.name}
                        </button>
                        {p.status === 'inactive' && <span className="badge badge-neutral">Archivé</span>}
                      </td>
                      <td className="muted">{specs.brand ?? '–'}</td>
                      <td className="num">{formatGrams(specs.weightG)}</td>
                      <td className="num">{formatInt(specs.dpiMax)}</td>
                      <td className="num">{formatCents(p.priceCents)}</td>
                      <td className={`num ${p.stock === 0 ? 'text-critical' : ''}`}>{formatInt(p.stock)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
          {total > PAGE && (
            <div className="pager">
              <button className="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
                Précédents
              </button>
              <span className="muted small">
                {offset + 1}–{Math.min(offset + PAGE, total)} sur {formatInt(total)}
              </span>
              <button className="secondary" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>
                Suivants
              </button>
            </div>
          )}
        </Panel>

        {selected ? (
          <ProductCard
            key={selected.productId}
            product={selected}
            writer={writer}
            onEdit={() => {
              setEditing({ mode: 'edit', product: selected })
              setNotice(undefined)
            }}
            onChanged={afterChange}
            onOpen={openProduct}
          />
        ) : (
          <Panel title="Fiche produit" className="product-sheet">
            <p className="muted">Choisissez un produit pour voir sa fiche technique et ses attributs.</p>
          </Panel>
        )}
      </div>
    </div>
  )
}

function StockBadge({ stock }: { stock: number | null | undefined }) {
  const level = stockLevel(stock)
  return (
    <span className={`stock stock-${level}`}>
      <span className="stock-dot" aria-hidden="true" />
      {STOCK_LABELS[level]}
      {stock != null && stock > 0 && <span className="stock-count"> · {formatInt(stock)}</span>}
    </span>
  )
}

/** Un produit de la grille : photo (ou visuel dessiné), marque, nom, trois specs clés, prix et stock. */
function ProductTile({ product, selected, onSelect }: { product: Product; selected: boolean; onSelect: () => void }) {
  const specs = specsOf(product)
  const archived = product.status === 'inactive'
  const keySpecs = [
    specs.weightG != null ? formatGrams(specs.weightG) : null,
    specs.dpiMax != null ? `${formatInt(specs.dpiMax)} DPI` : null,
    specs.pollingHz != null ? `${formatInt(specs.pollingHz)} Hz` : null,
  ].filter(Boolean)
  return (
    <button className={`pcard ${selected ? 'pcard-on' : ''} ${archived ? 'pcard-archived' : ''}`} aria-pressed={selected} onClick={onSelect}>
      <span className="pcard-visual">
        <MousePicture productId={product.productId} name={product.name} hue={hueOf(specs.brand ?? product.name)} wireless={specs.wireless} dimmed={archived} />
        <span className="pcard-flags">
          {archived && <span className="badge badge-neutral">Archivé</span>}
          {specs.wireless && <span className="flag">Sans fil</span>}
          {isUltralight(specs) && <span className="flag flag-accent">Ultra-légère</span>}
        </span>
      </span>
      <span className="pcard-body">
        <span className="pcard-brand">{specs.brand ?? product.category}</span>
        <span className="pcard-name">{product.name}</span>
        {keySpecs.length > 0 && <span className="pcard-specs">{keySpecs.join(' · ')}</span>}
        <span className="pcard-foot">
          <span className="pcard-price">{formatCents(product.priceCents)}</span>
          <StockBadge stock={product.stock} />
        </span>
      </span>
    </button>
  )
}

function Gauge({ label, value, ratio, hint }: { label: string; value: string; ratio: number | null; hint: string }) {
  return (
    <div className="gauge">
      <div className="gauge-top">
        <span className="gauge-label">{label}</span>
        <strong className="gauge-value">{value}</strong>
      </div>
      <div className="gauge-track" title={hint}>
        {ratio != null && <div className="gauge-bar" style={{ width: `${Math.round(ratio * 100)}%` }} />}
      </div>
      <span className="gauge-hint">{hint}</span>
    </div>
  )
}

function ProductCard({
  product,
  writer,
  onEdit,
  onChanged,
  onOpen,
}: {
  product: Product
  writer: boolean
  onEdit: () => void
  onChanged: (product: Product | null, message: string) => void
  onOpen: (productId: number) => void
}) {
  const [busy, setBusy] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [error, setError] = useState<Error>()
  const attributes = Object.entries(product.attributes ?? {})

  const run = async (action: () => Promise<void>) => {
    setBusy(true)
    setError(undefined)
    try {
      await action()
    } catch (err) {
      setError(err as Error)
    } finally {
      setBusy(false)
      setConfirmDelete(false)
    }
  }

  const archive = () =>
    run(async () => {
      const data = await graphql<{ archiveProduct: Product }>(ARCHIVE_PRODUCT, { id: product.productId })
      onChanged(data.archiveProduct, `${product.name} archivé : retiré de la boutique, gardé dans les commandes passées.`)
    })

  const remove = () =>
    run(async () => {
      const { deleteProduct: r } = await graphql<{ deleteProduct: { productId: number; deleted: boolean; status: ProductStatus } }>(DELETE_PRODUCT, {
        id: product.productId,
      })
      // un produit déjà commandé est archivé au lieu d'être supprimé (les commandes gardent leurs lignes)
      if (r.deleted) onChanged(null, `${product.name} supprimé.`)
      else onChanged({ ...product, status: r.status }, `${product.name} a déjà été commandé : archivé au lieu d'être supprimé.`)
    })

  const specs = specsOf(product)
  const facts: [string, string | null][] = [
    ['Capteur', specs.sensor],
    ['Boutons', specs.buttons != null ? String(specs.buttons) : null],
    ['Switchs', specs.switches],
    ['Dimensions', specs.dimensions ? `${specs.dimensions.length} × ${specs.dimensions.width} × ${specs.dimensions.height} mm` : null],
    ['Connexion', specs.wireless == null ? null : specs.wireless ? 'Sans fil' : 'Filaire'],
  ]

  return (
    <Panel
      className="product-sheet"
      title={product.name}
      subtitle={`n° ${product.productId} · ${product.category}${product.indexedAt ? ` · indexé le ${formatDateTime(product.indexedAt)}` : ''}`}
      actions={<span className={`badge ${product.status === 'active' ? 'badge-good' : 'badge-neutral'}`}>{product.status === 'active' ? 'Actif' : 'Archivé'}</span>}
    >
      <div className="sheet-hero">
        <MousePicture productId={product.productId} name={product.name} hue={hueOf(specs.brand ?? product.name)} wireless={specs.wireless} dimmed={product.status === 'inactive'} />
        <div className="sheet-buy">
          {specs.brand && <span className="pcard-brand">{specs.brand}</span>}
          <strong className="sheet-price">{formatCents(product.priceCents)}</strong>
          <StockBadge stock={product.stock} />
          {product.stock == null && <span className="kpi-hint">service de stock injoignable pour le moment</span>}
        </div>
      </div>
      {product.description && <p className="sheet-desc">{product.description}</p>}
      {(specs.weightG != null || specs.dpiMax != null || specs.pollingHz != null) && (
        <div className="gauges">
          <Gauge label="Poids" value={formatGrams(specs.weightG)} ratio={gauge(specs.weightG, 40, 140, true)} hint="plus la barre est longue, plus elle est légère" />
          <Gauge label="DPI max" value={formatInt(specs.dpiMax)} ratio={gauge(specs.dpiMax, 0, 36000)} hint="jusqu'à 36 000" />
          <Gauge label="Polling" value={specs.pollingHz != null ? `${formatInt(specs.pollingHz)} Hz` : '–'} ratio={gauge(specs.pollingHz, 0, 8000)} hint="jusqu'à 8 000 Hz" />
        </div>
      )}
      {facts.some(([, v]) => v) && (
        <dl className="facts">
          {facts
            .filter(([, v]) => v)
            .map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
        </dl>
      )}
      {(specs.grips.length > 0 || product.tags.length > 0) && (
        <p className="tags">
          {specs.grips.map((g) => (
            <span key={`grip-${g}`} className="tag tag-accent">
              prise {g}
            </span>
          ))}
          {product.tags
            .filter((t) => !t.startsWith('grip-') && t !== 'souris' && t !== 'gaming')
            .map((t) => (
              <span key={t} className="tag">
                {t}
              </span>
            ))}
        </p>
      )}
      {specs.url && (
        <a className="sheet-link" href={specs.url} target="_blank" rel="noreferrer noopener">
          Page du fabricant ↗
        </a>
      )}
      {attributes.length > 0 && (
        <details className="raw-doc">
          <summary>Document MongoDB complet ({attributes.length} attributs propres à la catégorie)</summary>
          <table className="table">
            <tbody>
              {attributes.map(([k, v]) => (
                <tr key={k}>
                  <th scope="row">{k.replace(/_/g, ' ')}</th>
                  <td>{typeof v === 'object' ? JSON.stringify(v) : String(v)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
      {writer && (
        <div className="form-actions">
          <button className="secondary" onClick={onEdit} disabled={busy}>
            Modifier
          </button>
          {product.status === 'active' && (
            <button className="secondary" onClick={archive} disabled={busy}>
              Archiver
            </button>
          )}
          {confirmDelete ? (
            <>
              <button className="danger" onClick={remove} disabled={busy}>
                Confirmer la suppression
              </button>
              <button className="link" onClick={() => setConfirmDelete(false)}>
                Annuler
              </button>
            </>
          ) : (
            <button className="secondary danger-text" onClick={() => setConfirmDelete(true)} disabled={busy}>
              Supprimer
            </button>
          )}
        </div>
      )}
      {error && <ErrorText error={error} />}
      <SimilarMice productId={product.productId} onOpen={onOpen} />
    </Panel>
  )
}

/** "Souris similaires" : les suggestions du lake pour ce produit (batch Spark), les plus similaires d'abord. */
function SimilarMice({ productId, onOpen }: { productId: number; onOpen: (productId: number) => void }) {
  const similar = useApi<SimilarProducts>(similarPath(productId))
  const items = similar.data?.items ?? []
  if (similar.loading && !similar.data) return <p className="muted small similar-wait">Recherche des souris similaires…</p>
  if (similar.error) return <p className="muted small">Souris similaires indisponibles pour le moment.</p>
  if (items.length === 0) return null // lake pas encore lancé : rien à suggérer
  return (
    <section className="similar" aria-label="Souris similaires">
      <div className="similar-head">
        <h3>Souris similaires</h3>
        <span className="muted small" title="score = 60 % caractéristiques (MongoDB) + 25 % vues dans les mêmes sessions (Kafka) + 15 % achats dans les mêmes commandes (PostgreSQL), sur 30 jours">
          calculées par Spark{similar.data?.data_as_of ? ` le ${formatDateTime(similar.data.data_as_of)}` : ''}
        </span>
      </div>
      <div className="similar-grid">
        {items.map((item) => (
          <button key={item.product_id} className="pcard similar-card" onClick={() => onOpen(item.product_id)} title={scoreBreakdown(item)}>
            <span className="pcard-visual">
              <MousePicture productId={item.product_id} name={item.name} hue={hueOf(item.brand ?? item.name ?? String(item.product_id))} wireless={null} />
              <span className="similar-match">{matchPercent(item.score)} %</span>
            </span>
            <span className="pcard-body">
              <span className="pcard-brand">{item.brand ?? `n° ${item.product_id}`}</span>
              <span className="pcard-name">{item.name ?? `Produit n° ${item.product_id}`}</span>
              <span className="gauge-track similar-track" aria-hidden="true">
                <span className="gauge-bar" style={{ width: `${matchPercent(item.score)}%` }} />
              </span>
              <span className="similar-reasons">
                {topReasons(item.reasons).map((r) => (
                  <span key={r} className={`tag ${r.startsWith('vues') || r.startsWith('achetées') ? 'tag-accent' : ''}`}>
                    {r}
                  </span>
                ))}
              </span>
              <span className="pcard-foot">
                <span className="pcard-price">{item.price_cents != null ? formatCents(item.price_cents) : '–'}</span>
              </span>
            </span>
          </button>
        ))}
      </div>
    </section>
  )
}

const FIELD_LABELS: Record<keyof ProductForm, string> = {
  name: 'Nom',
  category: 'Catégorie',
  price: 'Prix (€)',
  status: 'Statut',
  tags: 'Tags (séparés par des virgules)',
  description: 'Description',
  attributes: 'Attributs (JSON)',
}

function ProductEditor({
  editing,
  categories,
  onClose,
  onSaved,
}: {
  editing: NonNullable<Editing>
  categories: string[]
  onClose: () => void
  onSaved: (product: Product) => void
}) {
  const [form, setForm] = useState<ProductForm>(editing.mode === 'edit' ? formOf(editing.product) : EMPTY_FORM)
  const [errors, setErrors] = useState<FormErrors>({})
  const [error, setError] = useState<Error>()
  const [saving, setSaving] = useState(false)
  const set = (change: Partial<ProductForm>) => setForm({ ...form, ...change })

  const save = async () => {
    const checked = inputOf(form)
    if ('errors' in checked) {
      setErrors(checked.errors)
      return
    }
    setErrors({})
    setError(undefined)
    setSaving(true)
    try {
      if (editing.mode === 'create') {
        onSaved((await graphql<{ createProduct: Product }>(CREATE_PRODUCT, { input: checked.input })).createProduct)
      } else {
        const changes = changesOf(editing.product, checked.input)
        if (Object.keys(changes).length === 0) return onClose()
        onSaved((await graphql<{ updateProduct: Product }>(UPDATE_PRODUCT, { id: editing.product.productId, input: changes })).updateProduct)
      }
    } catch (err) {
      setError(err as Error)
    } finally {
      setSaving(false)
    }
  }

  const field = (name: keyof ProductForm, input: ReactNode) => (
    <label className={`field ${name === 'description' || name === 'attributes' ? 'field-wide' : ''}`}>
      {FIELD_LABELS[name]}
      {input}
      {errors[name] && <span className="field-error">{errors[name]}</span>}
    </label>
  )

  return (
    <Panel
      title={editing.mode === 'create' ? 'Nouveau produit' : `Modifier ${editing.product.name}`}
      subtitle={editing.mode === 'create' ? 'Le n° de produit est donné par le service ; les lignes de stock sont créées dans chaque entrepôt.' : 'Seuls les champs changés sont envoyés (un changement de prix part dans Kafka : product_updated).'}
      actions={
        <button className="link" onClick={onClose}>
          Fermer
        </button>
      }
    >
      <div className="form-grid">
        {field('name', <input value={form.name} onChange={(e) => set({ name: e.target.value })} aria-invalid={!!errors.name} />)}
        {field(
          'category',
          <>
            <input list="categories" value={form.category} onChange={(e) => set({ category: e.target.value })} aria-invalid={!!errors.category} />
            <datalist id="categories">
              {categories.map((c) => (
                <option key={c} value={c} />
              ))}
            </datalist>
          </>,
        )}
        {field('price', <input inputMode="decimal" value={form.price} placeholder="49,90" onChange={(e) => set({ price: e.target.value })} aria-invalid={!!errors.price} />)}
        {field(
          'status',
          <select value={form.status} onChange={(e) => set({ status: e.target.value as ProductStatus })}>
            <option value="active">Actif</option>
            <option value="inactive">Archivé</option>
          </select>,
        )}
        {field('tags', <input value={form.tags} placeholder="sans fil, rgb" onChange={(e) => set({ tags: e.target.value })} />)}
        {field('description', <textarea rows={2} value={form.description} onChange={(e) => set({ description: e.target.value })} />)}
        {field(
          'attributes',
          <textarea rows={4} className="mono" value={form.attributes} placeholder='{ "capteur": "PixArt PMW3389", "dpi_max": 16000, "poids_g": 63 }' onChange={(e) => set({ attributes: e.target.value })} aria-invalid={!!errors.attributes} />,
        )}
      </div>
      <div className="form-actions">
        <button onClick={save} disabled={saving}>
          {saving ? 'Enregistrement…' : editing.mode === 'create' ? 'Créer' : 'Enregistrer'}
        </button>
      </div>
      {error && <ErrorText error={error} />}
    </Panel>
  )
}
