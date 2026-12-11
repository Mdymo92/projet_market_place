// Shell: login gate, then the tabs the role may open (src/lib/rbac.ts, from docs/rbac.md).
import { useEffect, useState } from 'react'
import { logout } from './api'
import { ROLE_LABELS, tabsFor, type TabId } from './lib/rbac'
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

/** The tab lives in the URL hash (#logistics) so a link or a reload lands on it after login. */
function useHashTab(): [string, (id: TabId) => void] {
  const [hash, setHash] = useState(() => window.location.hash.slice(1))
  useEffect(() => {
    const onChange = () => setHash(window.location.hash.slice(1))
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return [hash, (id) => (window.location.hash = id)]
}

export default function App() {
  const session = useSession()
  const [hash, go] = useHashTab()
  const theme = useTheme()

  if (!session) return <Login />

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
            <a key={t.id} href={`#${t.id}`} className={t.id === tab?.id ? 'tab tab-active' : 'tab'} aria-current={t.id === tab?.id ? 'page' : undefined} onClick={() => go(t.id)}>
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
