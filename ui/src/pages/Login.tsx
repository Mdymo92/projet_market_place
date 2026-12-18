import { useState, type FormEvent } from 'react'
import { ApiError, login, register } from '../api'
import { LogoMark } from '../components/Logo'
import { navigate } from '../lib/hash'
import { frenchMessage } from '../lib/errors'

interface LoginProps {
  /** register : inscription client (POST /v1/auth/register) ; les comptes du personnel sont créés par un admin (onglet 6) */
  mode?: 'login' | 'register'
  /** affiché depuis la boutique : liens vers elle et entre les deux formulaires */
  fromShop?: boolean
}

export function Login({ mode = 'login', fromShop = false }: LoginProps) {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)
  const signup = mode === 'register'

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError(undefined)
    try {
      if (signup) await register(name.trim(), email.trim(), password)
      else await login(email.trim(), password)
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) setError('Email ou mot de passe incorrect.')
      else if (err instanceof ApiError && err.status === 409) setError('Un compte existe déjà avec cet email.')
      else if (err instanceof ApiError && err.status === 422) setError('Vérifiez les champs : mot de passe de 12 caractères au moins.')
      else if (err instanceof ApiError && err.status === 429) setError('Trop de tentatives, réessayez dans une minute.')
      else if (err instanceof ApiError) setError(`Erreur ${err.status} : ${frenchMessage(err.message)}`)
      else setError('Passerelle injoignable (Kong, http://localhost:8000). La stack est-elle lancée (make up) ?')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="login">
      <form className="login-card" onSubmit={submit}>
        {fromShop && (
          <button type="button" className="link login-back" onClick={() => navigate('')}>
            ‹ Retour à la boutique
          </button>
        )}
        <div className="login-brand">
          <LogoMark size={56} />
          <h1 className="logo-word">
            Clic <span className="logo-amp">&amp;</span> Frag
          </h1>
          <p className="muted">{signup ? 'Créez votre compte client en quelques secondes' : 'La boutique de souris gaming, côté données'}</p>
        </div>
        {signup && (
          <label>
            Nom
            <input autoComplete="name" required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} autoFocus />
          </label>
        )}
        <label>
          Email
          <input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} autoFocus={!signup} />
        </label>
        <label>
          Mot de passe
          <input
            type="password"
            autoComplete={signup ? 'new-password' : 'current-password'}
            required
            minLength={signup ? 12 : 8}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          {signup && <span className="small muted">12 caractères au moins</span>}
        </label>
        {error && (
          <p className="notice notice-error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy}>
          {busy ? (signup ? 'Création…' : 'Connexion…') : signup ? 'Créer mon compte' : 'Se connecter'}
        </button>
        {fromShop && (
          <p className="login-switch muted small">
            {signup ? 'Déjà client ? ' : 'Pas encore de compte ? '}
            <button type="button" className="link" onClick={() => navigate(signup ? 'connexion' : 'inscription')}>
              {signup ? 'Se connecter' : 'Créer un compte'}
            </button>
          </p>
        )}
      </form>
    </main>
  )
}
