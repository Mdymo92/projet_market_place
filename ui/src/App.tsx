// Coquille : visiteurs et clients ont la boutique (pages/Shop.tsx) ; le personnel se connecte et a les onglets que son rôle peut ouvrir
// (src/lib/rbac.ts, d'après docs/rbac.md).
import { useEffect } from 'react'
import { logout } from './api'
import { ROLE_LABELS, tabsFor } from './lib/rbac'
import { useSession } from './lib/session'
import { otherTheme, setTheme, useTheme } from './lib/theme'
import { Logo } from './components/Logo'
import { Access } from './pages/Access'
import { Catalogue } from './pages/Catalogue'
import { Login } from './pages/Login'
import { Logistics } from './pages/Logistics'
import { Observability } from './pages/Observability'
import { Orders } from './pages/Orders'
import { Overview } from './pages/Overview'
import { Shop } from './pages/Shop'
import { getCart } from './lib/cart'
import { navigate, useHash } from './lib/hash'
import { isShopper, parseShopHash } from './lib/shop'

export default function App() {
  const session = useSession()
  const hash = useHash()
  const theme = useTheme()

  // une fois connecté depuis la boutique, quitter la page de login : retour au panier s'il contient quelque chose
  const onLoginPage = hash === 'connexion' || hash === 'inscription'
  useEffect(() => {
    if (session && onLoginPage) navigate(isShopper(session.roles) && getCart().length > 0 ? 'panier' : '')
  }, [session, onLoginPage])

  if (!session) {
    const route = parseShopHash(hash)
    if (route.view === 'login') return <Login fromShop />
    if (route.view === 'register') return <Login mode="register" fromShop />
    return <Shop session={null} route={route} />
  }
  if (isShopper(session.roles)) return <Shop session={session} route={parseShopHash(hash)} />

  const tabs = tabsFor(session.roles)
  const tab = tabs.find((t) => t.id === hash) ?? tabs[0]

  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">
          <Logo />
        </span>
        <nav className="tabs" aria-label="Onglets">
          {tabs.map((t) => (
            <a key={t.id} href={`#${t.id}`} className={t.id === tab?.id ? 'tab tab-active' : 'tab'} aria-current={t.id === tab?.id ? 'page' : undefined} onClick={(e) => {
                e.preventDefault()
                navigate(t.id)
              }}>
              <span className="tab-number">{t.number}</span> {t.label}
            </a>
          ))}
        </nav>
        <div className="user">
          <span className="user-email">{session.email}</span>
          <span className="muted small">{session.roles.map((r) => ROLE_LABELS[r] ?? r).join(', ')}</span>
          <button
            className="theme-toggle"
            onClick={() => setTheme(otherTheme(theme))}
            aria-label={theme === 'dark' ? 'Passer en thème clair' : 'Passer en thème sombre'}
            title={theme === 'dark' ? 'Thème clair' : 'Thème sombre'}
          >
            {theme === 'dark' ? '☀' : '☾'}
          </button>
          <button className="link" onClick={logout}>
            Déconnexion
          </button>
        </div>
      </header>
      <main className="content">
        {!tab && <p className="notice notice-forbidden">Votre rôle n'a accès à aucun onglet.</p>}
        {tab?.id === 'overview' && <Overview roles={session.roles} />}
        {tab?.id === 'orders' && <Orders roles={session.roles} />}
        {tab?.id === 'catalog' && <Catalogue roles={session.roles} />}
        {tab?.id === 'logistics' && <Logistics />}
        {tab?.id === 'observability' && <Observability />}
        {tab?.id === 'access' && <Access />}
      </main>
    </div>
  )
}
