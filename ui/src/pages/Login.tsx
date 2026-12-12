import { useState, type FormEvent } from 'react'
import { ApiError, login } from '../api'
import { LogoMark } from '../components/Logo'

export function Login() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError(undefined)
    try {
      await login(email.trim(), password)
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) setError('Email ou mot de passe incorrect.')
      else if (err instanceof ApiError && err.status === 429) setError('Trop de tentatives, réessayez dans une minute.')
      else if (err instanceof ApiError) setError(`Erreur ${err.status} : ${err.message}`)
      else setError('Passerelle injoignable (Kong, http://localhost:8000). La stack est-elle lancée (make up) ?')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="login">
      <form className="login-card" onSubmit={submit}>
        <div className="login-brand">
          <LogoMark size={56} />
          <h1 className="logo-word">
            Clic <span className="logo-amp">&amp;</span> Frag
          </h1>
          <p className="muted">La boutique de souris gaming, côté données</p>
        </div>
        <label>
          Email
          <input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />
        </label>
        <label>
          Mot de passe
          <input type="password" autoComplete="current-password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        {error && (
          <p className="notice notice-error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy}>
          {busy ? 'Connexion…' : 'Se connecter'}
        </button>
      </form>
    </main>
  )
}
