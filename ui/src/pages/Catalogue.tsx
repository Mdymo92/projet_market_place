// Tab 3, Catalogue: the products of the catalog service (POST /graphql), searched and filtered, with the
// category-specific attributes of each one. Roles with catalog:write (admin, catalog_manager) also create,
// edit, archive and delete products. Customers see the shop: active products only (the service filters).
import { useEffect, useState, type ReactNode } from 'react'
import { graphql } from '../api'
import { ErrorText, Panel } from '../components/Panel'
import { useGraphql } from '../hooks/useApi'
import {
  ARCHIVE_PRODUCT,
  CATEGORIES_QUERY,
  CREATE_PRODUCT,
  DELETE_PRODUCT,
  EMPTY_FORM,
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
import { formatCents, formatDateTime, formatInt } from '../lib/format'
import { can } from '../lib/rbac'
import type { Product, ProductPage, ProductStatus, Role } from '../lib/types'

const PAGE = 20

type Editing = { mode: 'create' } | { mode: 'edit'; product: Product } | null

export function Catalogue({ roles }: { roles: Role[] }) {
  const writer = can(roles, 'catalog:write')
  // staff also see archived products; the shop view (customer) only gets active ones from the service
  const staff = roles.some((r) => r !== 'customer')
  const [filters, setFilters] = useState<CatalogFilters>({ search: '', category: '', status: '', maxPrice: '' })
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<Product | null>(null)
  const [editing, setEditing] = useState<Editing>(null)
  const [notice, setNotice] = useState<string>()

  // the search box asks the service 300 ms after the last key, not at every key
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
        <label className="field">
          Catégorie
          <select value={filters.category} onChange={(e) => setFilter({ category: e.target.value })}>
            <option value="">Toutes</option>
            {(categories.data?.categories ?? []).map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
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

      <div className="grid-2 grid-orders">
        <Panel
          title="Produits"
          subtitle={page.data ? `${formatInt(total)} produit${total > 1 ? 's' : ''}${staff ? '' : ' en vente'}` : undefined}
          error={page.error}
          loading={page.loading}
          empty={items.length === 0}
          emptyText="Aucun produit pour ces filtres."
        >
          <table className="table table-click">
            <thead>
              <tr>
                <th>Produit</th>
                <th>Catégorie</th>
                <th className="num">Prix</th>
                <th className="num">Stock</th>
              </tr>
            </thead>
            <tbody>
              {items.map((p) => (
                <tr key={p.productId} className={p.productId === selected?.productId ? 'row-selected' : undefined} onClick={() => setSelected(p)}>
                  <td>
                    <button className="link" onClick={() => setSelected(p)}>
                      {p.name}
                    </button>
                    {p.status === 'inactive' && <span className="badge badge-neutral">Archivé</span>}
                  </td>
                  <td>{p.category}</td>
                  <td className="num">{formatCents(p.priceCents)}</td>
                  <td className={`num ${p.stock === 0 ? 'text-critical' : ''}`}>{formatInt(p.stock)}</td>
                </tr>
              ))}
            </tbody>
          </table>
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
          />
        ) : (
          <Panel title="Fiche produit">
            <p className="muted">Choisissez un produit pour voir sa fiche et ses attributs.</p>
          </Panel>
        )}
      </div>
    </div>
  )
}

function ProductCard({
  product,
  writer,
  onEdit,
  onChanged,
}: {
  product: Product
  writer: boolean
  onEdit: () => void
  onChanged: (product: Product | null, message: string) => void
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
      // a product already ordered is archived instead of deleted (orders keep their lines)
      if (r.deleted) onChanged(null, `${product.name} supprimé.`)
      else onChanged({ ...product, status: r.status }, `${product.name} a déjà été commandé : archivé au lieu d'être supprimé.`)
    })

  return (
    <Panel
      title={product.name}
      subtitle={`n° ${product.productId} · ${product.category}${product.indexedAt ? ` · indexé le ${formatDateTime(product.indexedAt)}` : ''}`}
      actions={<span className={`badge ${product.status === 'active' ? 'badge-good' : 'badge-neutral'}`}>{product.status === 'active' ? 'Actif' : 'Archivé'}</span>}
    >
      <div className="kpis">
        <div className="kpi">
          <span className="kpi-label">Prix</span>
          <strong className="kpi-value">{formatCents(product.priceCents)}</strong>
        </div>
        <div className="kpi">
          <span className="kpi-label">Stock total</span>
          <strong className="kpi-value">{formatInt(product.stock)}</strong>
          {product.stock == null && <span className="kpi-hint">service de stock injoignable pour le moment</span>}
        </div>
      </div>
      {product.description && <p>{product.description}</p>}
      {product.tags.length > 0 && (
        <p className="tags">
          {product.tags.map((t) => (
            <span key={t} className="tag">
              {t}
            </span>
          ))}
        </p>
      )}
      {attributes.length > 0 && (
        <table className="table">
          <caption className="muted small">Attributs propres à la catégorie (document MongoDB)</caption>
          <tbody>
            {attributes.map(([k, v]) => (
              <tr key={k}>
                <th scope="row">{k.replace(/_/g, ' ')}</th>
                <td>{typeof v === 'object' ? JSON.stringify(v) : String(v)}</td>
              </tr>
            ))}
          </tbody>
        </table>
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
    </Panel>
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
