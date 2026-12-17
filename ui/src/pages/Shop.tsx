// La boutique : ce que voit un visiteur (sans compte) ou un client, à la place des onglets du personnel. Vitrine avec une bannière,
// des collections et la grille produits, une fiche produit avec les "souris similaires", le panier et "Mes commandes".
// Mêmes API que les onglets : le catalogue public (GraphQL, les visiteurs passent par Kong en "anonymous"), POST /v1/orders
// et GET /v1/orders (un client ne lit que ses propres commandes), les recommandations du lake (avec un token).
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { graphql, logout, postJson } from '../api'
import { ErrorText } from '../components/Panel'
import { LogoMark, Logo } from '../components/Logo'
import { MousePicture } from '../components/MousePicture'
import { useApi, useQuery } from '../hooks/useApi'
import { addLine, cartTotalCents, checkoutKey, forgetCheckoutKey, itemCount, MAX_QUANTITY, orderBody, setQuantity, updateCart, useCart } from '../lib/cart'
import { allProducts, PRODUCTS_QUERY } from '../lib/catalog'
import { formatCents, formatGrams, formatInt, parseIso, TZ } from '../lib/format'
import { navigate } from '../lib/hash'
import { newIdempotencyKey, STATUS_LABELS, STATUS_TONE } from '../lib/orders'
import { COLLECTIONS, heroProduct, shopProducts, SORTS, TRACK_STEPS, trackIndex, type Collection, type ShopRoute, type Sort } from '../lib/shop'
import { matchPercent, similarPath } from '../lib/similar'
import { hueOf, specsOf, STOCK_LABELS, stockLevel } from '../lib/specs'
import type { Session } from '../lib/session'
import { otherTheme, setTheme, useTheme } from '../lib/theme'
import type { Order, OrderDetail, Product, ProductPage, SimilarProducts } from '../lib/types'

interface ShopProps {
  session: Session | null
  route: ShopRoute
}

export function Shop({ session, route }: ShopProps) {
  const products = useQuery<Product[]>(
    'shop-products',
    (signal) =>
      allProducts(async (limit, offset) => {
        const data = await graphql<{ products: ProductPage }>(PRODUCTS_QUERY, { filter: { status: 'active' }, limit, offset }, signal)
        return data.products
      }),
    60_000,
  )
  const list = useMemo(() => products.data ?? [], [products.data])
  const byId = useMemo(() => new Map(list.map((p) => [p.productId, p])), [list])
  const [toast, setToast] = useState<string>()

  const overlay = route.view === 'product' || route.view === 'cart'
  useEffect(() => {
    document.body.style.overflow = overlay ? 'hidden' : ''
    return () => {
      document.body.style.overflow = ''
    }
  }, [overlay])
  useEffect(() => {
    if (!toast) return
    const timer = window.setTimeout(() => setToast(undefined), 2200)
    return () => window.clearTimeout(timer)
  }, [toast])

  const add = (product: Product, quantity = 1) => {
    updateCart((lines) => addLine(lines, product.productId, quantity))
    setToast(`${product.name} ajoutée au panier`)
  }

  return (
    <div className="shop">
      <ShopHeader session={session} />
      {route.view === 'orders' && session ? (
        <MyOrders byId={byId} />
      ) : (
        <Storefront products={list} loading={products.loading} error={products.error} onAdd={add} />
      )}
      <ShopFooter count={list.length} />
      {route.view === 'product' && <ProductSheet id={route.id} product={byId.get(route.id)} byId={byId} session={session} onAdd={add} />}
      {route.view === 'cart' && <CartDrawer session={session} byId={byId} />}
      {toast && route.view !== 'cart' && (
        <div className="shop-toast" role="status">
          <span className="shop-toast-check" aria-hidden="true">
            ✓
          </span>
          {toast}
          <button className="link" onClick={() => navigate('panier')}>
            Voir le panier
          </button>
        </div>
      )}
    </div>
  )
}

/* ---------- en-tête et pied de page ---------- */

function ShopHeader({ session }: { session: Session | null }) {
  const cart = useCart()
  const count = itemCount(cart)
  const theme = useTheme()
  return (
    <header className="shop-header">
      <button className="shop-brand" onClick={() => navigate('')} aria-label="Accueil de la boutique">
        <Logo size={26} />
      </button>
      <nav className="shop-nav" aria-label="Boutique">
        <button className="shop-nav-link" onClick={() => scrollToCatalog()}>
          Souris
        </button>
        {session && (
          <button className="shop-nav-link" onClick={() => navigate('mes-commandes')}>
            Mes commandes
          </button>
        )}
      </nav>
      <div className="shop-actions">
        <button
          className="theme-toggle"
          onClick={() => setTheme(otherTheme(theme))}
          aria-label={theme === 'dark' ? 'Passer en thème clair' : 'Passer en thème sombre'}
          title={theme === 'dark' ? 'Thème clair' : 'Thème sombre'}
        >
          {theme === 'dark' ? '☀' : '☾'}
        </button>
        {session ? (
          <>
            <span className="shop-user small muted">{session.email}</span>
            <button className="link" onClick={logout}>
              Déconnexion
            </button>
          </>
        ) : (
          <button className="link" onClick={() => navigate('connexion')}>
            Se connecter
          </button>
        )}
        <button className="shop-cart-button" onClick={() => navigate('panier')} aria-label={`Panier, ${count} article${count > 1 ? 's' : ''}`}>
          <CartIcon />
          {count > 0 && <span className="shop-cart-count">{count}</span>}
        </button>
      </div>
    </header>
  )
}

function CartIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M5 8h14l-1.2 11.1a2 2 0 0 1-2 1.9H8.2a2 2 0 0 1-2-1.9L5 8Z" />
      <path d="M9 8V6.5a3 3 0 0 1 6 0V8" />
    </svg>
  )
}

/** Le service stock crée 3 entrepôts au seed (Paris, Lyon, Marseille) ; les visiteurs ne peuvent pas lire GET /v1/warehouses. */
const WAREHOUSES = 'nos 3 entrepôts de Paris, Lyon et Marseille'

/** "198 souris gaming" depuis le catalogue une fois chargé (souris actives seulement), sans nombre avant. */
function miceCount(count: number): string {
  return count > 0 ? `${formatInt(count)} souris gaming` : 'Des souris gaming'
}

function ShopFooter({ count }: { count: number }) {
  return (
    <footer className="shop-footer">
      <div className="shop-footer-inner">
        <span className="shop-footer-brand">
          <LogoMark size={22} /> Clic &amp; Frag
        </span>
        <span className="muted small">Boutique de démonstration du projet EFREI · {miceCount(count)} · expédiées depuis {WAREHOUSES}</span>
      </div>
    </footer>
  )
}

function scrollToCatalog() {
  navigate('')
  window.setTimeout(() => document.getElementById('souris')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 0)
}

/* ---------- vitrine ---------- */

function Storefront({ products, loading, error, onAdd }: { products: Product[]; loading: boolean; error?: Error; onAdd: (p: Product) => void }) {
  const [collection, setCollection] = useState<Collection>('all')
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState<Sort>('featured')
  const [shown, setShown] = useState(24)
  const hero = heroProduct(products)
  const covers = new Set<number>(hero ? [hero.productId] : [])
  const visible = shopProducts(products, collection, search, sort)

  const pick = (c: Collection) => {
    setCollection(c)
    setShown(24)
    document.getElementById('souris')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  return (
    <main className="shop-main">
      <Hero product={hero} count={products.length} onShop={() => pick('all')} onLight={() => pick('ultralight')} />

      <section className="shop-section" aria-labelledby="collections-title">
        <div className="shop-section-head">
          <h2 id="collections-title">Trouvez la vôtre.</h2>
          <p className="muted">Quatre façons de choisir, selon votre jeu.</p>
        </div>
        <div className="collections">
          {COLLECTIONS.filter((c) => c.id !== 'all').map((c) => {
            const items = shopProducts(products, c.id, '', 'featured')
            // une couverture par collection : une souris déjà montrée par une tuile précédente est sautée
            const cover = items.find((p) => !covers.has(p.productId)) ?? items[0]
            if (cover) covers.add(cover.productId)
            return (
              <button key={c.id} className="collection" onClick={() => pick(c.id)}>
                <span className="collection-text">
                  <span className="collection-label">{c.label}</span>
                  <span className="collection-hint">{c.hint}</span>
                  <span className="collection-count">{items.length > 0 ? `${items.length} modèles ›` : '…'}</span>
                </span>
                <span className="collection-visual">
                  {cover && <MousePicture productId={cover.productId} name={cover.name} hue={hueOf(specsOf(cover).brand ?? cover.name)} wireless={specsOf(cover).wireless} />}
                </span>
              </button>
            )
          })}
        </div>
      </section>

      <section className="shop-section" id="souris" aria-labelledby="catalog-title">
        <div className="shop-section-head">
          <h2 id="catalog-title">Toutes les souris.</h2>
          <p className="muted">{loading && products.length === 0 ? 'Chargement du catalogue…' : `${formatInt(visible.length)} modèles`}</p>
        </div>
        <div className="shop-toolbar">
          <div className="chips" role="group" aria-label="Collection">
            {COLLECTIONS.map((c) => (
              <button key={c.id} className={`chip ${collection === c.id ? 'chip-on' : ''}`} aria-pressed={collection === c.id} onClick={() => pick(c.id)}>
                {c.label}
              </button>
            ))}
          </div>
          <div className="shop-toolbar-right">
            <input
              type="search"
              className="shop-search"
              placeholder="Rechercher une marque, un capteur…"
              aria-label="Rechercher"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value)
                setShown(24)
              }}
            />
            <select aria-label="Trier" value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
              {SORTS.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </select>
          </div>
        </div>
        {error && products.length === 0 && <ErrorText error={error} />}
        {!loading && !error && visible.length === 0 && <p className="shop-empty muted">Aucune souris ne correspond. Essayez une autre recherche.</p>}
        <div className="shop-grid">
          {visible.slice(0, shown).map((p) => (
            <ShopCard key={p.productId} product={p} onAdd={() => onAdd(p)} />
          ))}
        </div>
        {visible.length > shown && (
          <div className="shop-more">
            <button className="secondary" onClick={() => setShown((n) => n + 24)}>
              Voir plus de souris ({formatInt(visible.length - shown)})
            </button>
          </div>
        )}
      </section>
    </main>
  )
}

function Hero({ product, count, onShop, onLight }: { product?: Product; count: number; onShop: () => void; onLight: () => void }) {
  const specs = product ? specsOf(product) : null
  return (
    <section className="hero">
      <div className="hero-text">
        <p className="hero-eyebrow">Nouvelle saison</p>
        <h1 className="hero-title">
          La précision,
          <br />
          au gramme près.
        </h1>
        <p className="hero-sub">{miceCount(count)}, des capteurs les plus fins aux modèles les plus légers. Choisies pour viser juste.</p>
        <div className="hero-cta">
          <button onClick={onShop}>Découvrir les souris</button>
          <button className="secondary" onClick={onLight}>
            Les ultra-légères
          </button>
        </div>
      </div>
      {product && specs && (
        <button className="hero-visual" onClick={() => navigate(`produit-${product.productId}`)} aria-label={`Voir ${product.name}`}>
          <span className="hero-glow" aria-hidden="true" />
          <MousePicture productId={product.productId} name={product.name} hue={hueOf(specs.brand ?? product.name)} wireless={specs.wireless} />
          <span className="hero-caption">
            <span className="hero-caption-name">{product.name}</span>
            <span className="muted small">
              {[specs.weightG != null ? formatGrams(specs.weightG) : null, specs.wireless ? 'sans fil' : null, `${formatCents(product.priceCents)}`].filter(Boolean).join(' · ')}
            </span>
          </span>
        </button>
      )}
    </section>
  )
}

function ShopCard({ product, onAdd }: { product: Product; onAdd: () => void }) {
  const specs = specsOf(product)
  const level = stockLevel(product.stock)
  const open = () => navigate(`produit-${product.productId}`)
  const facts = [specs.weightG != null ? formatGrams(specs.weightG) : null, specs.dpiMax != null ? `${formatInt(specs.dpiMax)} DPI` : null, specs.wireless == null ? null : specs.wireless ? 'Sans fil' : 'Filaire'].filter(Boolean)
  return (
    <article className="shop-card">
      <button className="shop-card-open" onClick={open} aria-label={`Voir ${product.name}`}>
        <span className="shop-card-visual">
          {specs.weightG != null && specs.weightG < 60 && <span className="shop-flag">Ultra-légère</span>}
          <MousePicture productId={product.productId} name={product.name} hue={hueOf(specs.brand ?? product.name)} wireless={specs.wireless} dimmed={level === 'out'} />
        </span>
        <span className="shop-card-body">
          {specs.brand && <span className="shop-card-brand">{specs.brand}</span>}
          <span className="shop-card-name">{product.name}</span>
          <span className="shop-card-facts">{facts.join(' · ')}</span>
        </span>
      </button>
      <div className="shop-card-foot">
        <span className="shop-card-price">{formatCents(product.priceCents)}</span>
        {level === 'out' ? (
          <span className="stock stock-out">
            <span className="stock-dot" aria-hidden="true" />
            Rupture
          </span>
        ) : (
          <button className="shop-add" onClick={onAdd} aria-label={`Ajouter ${product.name} au panier`}>
            Ajouter
          </button>
        )}
      </div>
    </article>
  )
}

/* ---------- fiche produit ---------- */

function Overlay({ label, kind, children }: { label: string; kind: 'sheet' | 'drawer'; children: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && navigate('')
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return (
    <div className={`overlay overlay-${kind}`} onClick={(e) => e.target === e.currentTarget && navigate('')}>
      <div className={`overlay-${kind}-panel`} role="dialog" aria-modal="true" aria-label={label}>
        <button className="overlay-close" onClick={() => navigate('')} aria-label="Fermer">
          ×
        </button>
        {children}
      </div>
    </div>
  )
}

function ProductSheet({ id, product, byId, session, onAdd }: { id: number; product?: Product; byId: Map<number, Product>; session: Session | null; onAdd: (p: Product, q: number) => void }) {
  const [quantity, setQty] = useState(1)
  const similar = useApi<SimilarProducts>(session && product ? similarPath(id, 4) : null)
  if (!product) {
    return (
      <Overlay label="Produit" kind="sheet">
        <p className="muted shop-sheet-missing">{byId.size === 0 ? 'Chargement…' : "Cette souris n'est plus en vente."}</p>
      </Overlay>
    )
  }
  const specs = specsOf(product)
  const level = stockLevel(product.stock)
  const rows: [string, string | null][] = [
    ['Capteur', specs.sensor],
    ['Sensibilité', specs.dpiMax != null ? `${formatInt(specs.dpiMax)} DPI` : null],
    ['Poids', specs.weightG != null ? formatGrams(specs.weightG) : null],
    ['Fréquence', specs.pollingHz != null ? `${formatInt(specs.pollingHz)} Hz` : null],
    ['Connexion', specs.wireless == null ? null : specs.wireless ? 'Sans fil' : 'Filaire'],
    ['Boutons', specs.buttons != null ? String(specs.buttons) : null],
    ['Switchs', specs.switches],
    ['Prise en main', specs.grips.length ? specs.grips.join(', ') : null],
    ['Dimensions', specs.dimensions ? `${specs.dimensions.length} × ${specs.dimensions.width} × ${specs.dimensions.height} mm` : null],
  ]
  return (
    <Overlay label={product.name} kind="sheet">
      <div className="sheet">
        <div className="sheet-stage">
          <span className="hero-glow" aria-hidden="true" />
          <MousePicture productId={product.productId} name={product.name} hue={hueOf(specs.brand ?? product.name)} wireless={specs.wireless} />
        </div>
        <div className="sheet-info">
          {specs.brand && <p className="shop-card-brand">{specs.brand}</p>}
          <h2 className="sheet-title">{product.name}</h2>
          <p className="sheet-price-big">{formatCents(product.priceCents)}</p>
          <p className={`stock stock-${level}`}>
            <span className="stock-dot" aria-hidden="true" />
            {level === 'ok' ? 'En stock' : level === 'low' ? `Plus que ${product.stock} en stock` : STOCK_LABELS[level]}
          </p>
          {product.description && <p className="sheet-text">{product.description}</p>}
          {level !== 'out' && (
            <div className="sheet-buy-row">
              <Stepper value={quantity} onChange={setQty} label={`Quantité de ${product.name}`} />
              <button className="sheet-add" onClick={() => onAdd(product, quantity)}>
                Ajouter au panier
              </button>
            </div>
          )}
          <dl className="spec-list">
            {rows
              .filter((r): r is [string, string] => r[1] != null)
              .map(([k, v]) => (
                <div key={k}>
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
          </dl>
        </div>
      </div>
      {session ? (
        similar.data && similar.data.items.length > 0 && (
          <section className="sheet-similar" aria-labelledby="similar-title">
            <h3 id="similar-title">Souris similaires</h3>
            <div className="sheet-similar-grid">
              {similar.data.items.map((s) => {
                const p = byId.get(s.product_id)
                return (
                  <button key={s.product_id} className="mini-card" onClick={() => navigate(`produit-${s.product_id}`)}>
                    <span className="mini-card-visual">
                      <MousePicture productId={s.product_id} name={s.name} hue={hueOf(s.brand ?? s.name ?? '')} wireless={p ? specsOf(p).wireless : null} />
                    </span>
                    <span className="mini-card-name">{s.name ?? `Souris ${s.product_id}`}</span>
                    <span className="muted small">
                      {formatCents(s.price_cents)} · {matchPercent(s.score)} % proche
                    </span>
                  </button>
                )
              })}
            </div>
          </section>
        )
      ) : (
        <p className="sheet-similar-login muted small">
          <button className="link" onClick={() => navigate('connexion')}>
            Connectez-vous
          </button>{' '}
          pour voir les souris similaires, choisies d'après les achats et les visites des autres joueurs.
        </p>
      )}
    </Overlay>
  )
}

function Stepper({ value, onChange, label }: { value: number; onChange: (n: number) => void; label: string }) {
  return (
    <span className="stepper" role="group" aria-label={label}>
      <button onClick={() => onChange(Math.max(1, value - 1))} disabled={value <= 1} aria-label="Un de moins">
        −
      </button>
      <span className="stepper-value" aria-live="polite">
        {value}
      </span>
      <button onClick={() => onChange(Math.min(MAX_QUANTITY, value + 1))} disabled={value >= MAX_QUANTITY} aria-label="Un de plus">
        +
      </button>
    </span>
  )
}

/* ---------- panier ---------- */

function CartDrawer({ session, byId }: { session: Session | null; byId: Map<number, Product> }) {
  const lines = useCart()
  const [sending, setSending] = useState(false)
  const [result, setResult] = useState<{ order?: Order; error?: Error }>()
  const total = cartTotalCents(lines, (id) => byId.get(id)?.priceCents)

  const checkout = async () => {
    setSending(true)
    setResult(undefined)
    try {
      // la même clé que le dernier essai de ce panier, même si le tiroir a été fermé entre-temps
      const key = checkoutKey(lines, newIdempotencyKey)
      const { data } = await postJson<Order>('/v1/orders', orderBody(lines), { 'Idempotency-Key': key })
      setResult({ order: data })
      forgetCheckoutKey()
      // un paiement refusé garde le panier, pour que le client puisse réessayer
      if (data.status !== 'payment_failed' && data.status !== 'cancelled') updateCart(() => [])
    } catch (err) {
      // la même clé est gardée : renvoyer après une erreur reprend la même commande
      setResult({ error: err as Error })
    } finally {
      setSending(false)
    }
  }

  const order = result?.order
  const refused = order && STATUS_TONE[order.status] === 'critical'
  return (
    <Overlay label="Panier" kind="drawer">
      <h2 className="drawer-title">Panier</h2>
      {order && !refused ? (
        <div className="order-done">
          <span className="order-done-check" aria-hidden="true">
            ✓
          </span>
          <h3>Merci pour votre commande.</h3>
          <p className="muted">
            Commande {order.reference} · {formatCents(order.total_cents)}
            <br />
            {STATUS_LABELS[order.status]}
            {order.status === 'pending' ? ', le paiement est en cours.' : '.'}
          </p>
          <button onClick={() => navigate('mes-commandes')}>Suivre ma commande</button>
          <button className="link" onClick={() => navigate('')}>
            Continuer mes achats
          </button>
        </div>
      ) : lines.length === 0 ? (
        <div className="cart-empty">
          <p className="muted">Votre panier est vide.</p>
          <button onClick={() => scrollToCatalog()}>Découvrir les souris</button>
        </div>
      ) : (
        <>
          <ul className="cart-lines">
            {lines.map((l) => {
              const p = byId.get(l.productId)
              const specs = p ? specsOf(p) : null
              return (
                <li key={l.productId} className="cart-line">
                  <span className="cart-thumb">
                    <MousePicture productId={l.productId} name={p?.name} hue={hueOf(specs?.brand ?? p?.name ?? '')} wireless={specs?.wireless ?? null} />
                  </span>
                  <span className="cart-line-body">
                    <span className="cart-line-name">{p?.name ?? `Souris ${l.productId}`}</span>
                    <span className="muted small">{p ? formatCents(p.priceCents) : "Plus en vente"}</span>
                    <span className="cart-line-actions">
                      <Stepper value={l.quantity} onChange={(q) => updateCart((all) => setQuantity(all, l.productId, q))} label={`Quantité de ${p?.name ?? 'la souris'}`} />
                      <button className="link danger-text small" onClick={() => updateCart((all) => setQuantity(all, l.productId, 0))}>
                        Retirer
                      </button>
                    </span>
                  </span>
                  <span className="cart-line-total">{formatCents((p?.priceCents ?? 0) * l.quantity)}</span>
                </li>
              )
            })}
          </ul>
          <div className="cart-summary">
            <div className="cart-row">
              <span className="muted">Sous-total</span>
              <span>{formatCents(total)}</span>
            </div>
            <div className="cart-row cart-total">
              <span>Total</span>
              <span>{formatCents(total)}</span>
            </div>
            {refused && (
              <p className="notice notice-error" role="alert">
                {STATUS_LABELS[order.status]} pour la commande {order.reference}. Votre panier est conservé, vous pouvez réessayer.
              </p>
            )}
            {result?.error && <ErrorText error={result.error} />}
            {session ? (
              <button className="cart-checkout" onClick={checkout} disabled={sending}>
                {sending ? 'Paiement en cours…' : `Commander · ${formatCents(total)}`}
              </button>
            ) : (
              <>
                <button className="cart-checkout" onClick={() => navigate('connexion')}>
                  Se connecter pour commander
                </button>
                <button className="link cart-signup" onClick={() => navigate('inscription')}>
                  Nouveau client ? Créer un compte
                </button>
              </>
            )}
            <p className="muted small cart-note">Le prix final est calculé à la commande, d'après le catalogue.</p>
          </div>
        </>
      )}
    </Overlay>
  )
}

/* ---------- mes commandes ---------- */

const dateFmt = new Intl.DateTimeFormat('fr-FR', { timeZone: TZ, day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' })

function MyOrders({ byId }: { byId: Map<number, Product> }) {
  const orders = useApi<Order[]>('/v1/orders?limit=50', 15_000)
  const [open, setOpen] = useState<number>()
  const list = orders.data ?? []
  return (
    <main className="shop-main shop-orders">
      <div className="shop-section-head">
        <button className="link" onClick={() => navigate('')}>
          ‹ Boutique
        </button>
        <h1 className="shop-page-title">Mes commandes</h1>
        <p className="muted">{orders.loading && list.length === 0 ? 'Chargement…' : list.length === 0 ? "Vous n'avez pas encore commandé." : `${list.length} commande${list.length > 1 ? 's' : ''}`}</p>
      </div>
      {orders.error && <ErrorText error={orders.error} />}
      <div className="my-orders">
        {list.map((o) => (
          <OrderCard key={o.id} order={o} open={open === o.id} onToggle={() => setOpen(open === o.id ? undefined : o.id)} byId={byId} />
        ))}
      </div>
    </main>
  )
}

function OrderCard({ order, open, onToggle, byId }: { order: Order; open: boolean; onToggle: () => void; byId: Map<number, Product> }) {
  const detail = useApi<OrderDetail>(open ? `/v1/orders/${order.id}` : null, open && order.status === 'pending' ? 3_000 : undefined)
  const status = detail.data?.status ?? order.status
  const step = trackIndex(status)
  return (
    <article className={`my-order ${open ? 'my-order-open' : ''}`}>
      <button className="my-order-head" onClick={onToggle} aria-expanded={open}>
        <span>
          <span className="my-order-ref">{order.reference}</span>
          <span className="muted small">{dateFmt.format(parseIso(order.created_at))}</span>
        </span>
        <span className={`badge badge-${STATUS_TONE[status]}`}>{STATUS_LABELS[status]}</span>
        <span className="my-order-total">{formatCents(order.total_cents)}</span>
        <span className="my-order-chevron" aria-hidden="true">
          ›
        </span>
      </button>
      {open && (
        <div className="my-order-body">
          {step >= 0 ? (
            <ol className="tracker">
              {TRACK_STEPS.map((label, i) => (
                <li key={label} className={i <= step ? 'tracker-done' : ''}>
                  <span className="tracker-dot" aria-hidden="true" />
                  {label}
                </li>
              ))}
            </ol>
          ) : (
            <p className="notice notice-error">{status === 'payment_failed' ? 'Le paiement a été refusé : rien ne vous a été débité.' : 'Cette commande a été annulée.'}</p>
          )}
          {detail.error && <ErrorText error={detail.error} />}
          <ul className="cart-lines">
            {(detail.data?.items ?? []).map((i) => {
              const p = byId.get(i.product_id)
              const specs = p ? specsOf(p) : null
              return (
                <li key={i.product_id} className="cart-line">
                  <span className="cart-thumb">
                    <MousePicture productId={i.product_id} name={p?.name} hue={hueOf(specs?.brand ?? p?.name ?? '')} wireless={specs?.wireless ?? null} />
                  </span>
                  <span className="cart-line-body">
                    <button className="link cart-line-name" onClick={() => navigate(`produit-${i.product_id}`)}>
                      {p?.name ?? `Souris ${i.product_id}`}
                    </button>
                    <span className="muted small">
                      {i.quantity} × {formatCents(i.unit_price_cents)}
                    </span>
                  </span>
                  <span className="cart-line-total">{formatCents(i.unit_price_cents * i.quantity)}</span>
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </article>
  )
}
