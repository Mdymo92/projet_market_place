// Onglet 6 (admin) : qui peut faire quoi (docs/rbac.md), les comptes du personnel (auth.users), et les deux routes admin
// du service auth : créer un utilisateur (POST /v1/admin/users) et changer ses rôles (POST /v1/admin/roles).
import { useState } from 'react'
import { postJson } from '../api'
import { ErrorText, Panel } from '../components/Panel'
import { useApi } from '../hooks/useApi'
import { ASSIGNABLE_ROLES, MATRIX, MATRIX_COLUMNS, cellKind, cellText, isTestAccount, sameRoles, toggleRole, validateNewUser, type NewUser } from '../lib/access'
import { ROLE_LABELS } from '../lib/rbac'
import { frenchMessage } from '../lib/errors'
import type { Role, User } from '../lib/types'

const COLUMN_LABELS: Record<string, string> = { ...ROLE_LABELS, visitor: 'Visiteur' }

export function Access() {
  const users = useApi<User[]>('/v1/admin/users')
  const [showTests, setShowTests] = useState(false)
  const all = [...(users.data ?? [])].sort((a, b) => a.email.localeCompare(b.email))
  // comptes laissés par les smoke tests sur une stack utilisée : cachés sauf si on les demande
  const tests = all.filter((u) => isTestAccount(u.email)).length
  const list = showTests ? all : all.filter((u) => !isTestAccount(u.email))
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Accès & rôles</h1>
          <p className="muted">
            Kong vérifie le jeton (401), chaque service vérifie le rôle (403) et note chaque refus dans ses logs. Les droits sont donnés aux rôles,
            puis les rôles aux personnes.
          </p>
        </div>
      </div>
      <Matrix />
      <div className="access-layout">
        <Panel
          title="Utilisateurs"
          subtitle={users.data ? `${list.length} compte${list.length > 1 ? 's' : ''} (schéma auth de PostgreSQL)` : undefined}
          actions={
            tests > 0 && (
              <label className="field-inline small">
                <input type="checkbox" checked={showTests} onChange={(e) => setShowTests(e.target.checked)} /> {tests} compte{tests > 1 ? 's' : ''} de test
              </label>
            )
          }
          error={users.error}
          loading={users.loading && !users.data}
          empty={list.length === 0}
          emptyText="Aucun utilisateur."
        >
          <table className="table">
            <thead>
              <tr>
                <th>Email</th>
                <th>Rôles</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.map((u) => (
                <UserRow key={u.id} user={u} onSaved={users.reload} />
              ))}
            </tbody>
          </table>
        </Panel>
        <NewUserForm onCreated={users.reload} />
      </div>
    </div>
  )
}

function Matrix() {
  return (
    <Panel title="Matrice des droits" subtitle="Source : docs/rbac.md, la même que le code (app/security/rbac.py, vérifié par ci/tests/test_rbac_matrix.py).">
      <div className="table-scroll">
        <table className="table matrix">
          <thead>
            <tr>
              <th>Action</th>
              {MATRIX_COLUMNS.map((c) => (
                <th key={c} className="matrix-cell">
                  {COLUMN_LABELS[c] ?? c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {MATRIX.map((row) => (
              <tr key={row.doc}>
                <td>
                  {row.label}
                  {row.api && <code className="matrix-api">{row.api}</code>}
                </td>
                {row.cells.map((cell, i) => {
                  const kind = cellKind(cell)
                  return (
                    <td key={MATRIX_COLUMNS[i]} className="matrix-cell">
                      {kind === 'no' ? (
                        <span className="muted" aria-label="interdit">
                          —
                        </span>
                      ) : (
                        <span className={`badge ${kind === 'yes' ? 'badge-good' : 'badge-warning'}`}>{cellText(cell)}</span>
                      )}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">— : refusé (403, ou 401 sans jeton). Le compte de service est un jeton court entre services, pas un compte de connexion.</p>
    </Panel>
  )
}

function RoleChoice({ roles, onChange, name }: { roles: Role[]; onChange: (roles: Role[]) => void; name: string }) {
  return (
    <div className="chips" role="group" aria-label={name}>
      {ASSIGNABLE_ROLES.map((r) => (
        <label key={r} className={roles.includes(r) ? 'chip chip-on' : 'chip'}>
          <input type="checkbox" checked={roles.includes(r)} onChange={() => onChange(toggleRole(roles, r))} /> {ROLE_LABELS[r]}
        </label>
      ))}
    </div>
  )
}

function UserRow({ user, onSaved }: { user: User; onSaved: () => void }) {
  const [editing, setEditing] = useState(false)
  const [roles, setRoles] = useState<Role[]>(user.roles)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<Error>()
  // les comptes de service et les clients gardent des rôles que le formulaire ne propose pas : affichés, jamais modifiés ici
  const staff = user.roles.every((r) => ASSIGNABLE_ROLES.includes(r))

  const save = async () => {
    setSaving(true)
    setError(undefined)
    try {
      await postJson<User>('/v1/admin/roles', { user_id: user.id, roles })
      setEditing(false)
      onSaved()
    } catch (err) {
      setError(err as Error)
    } finally {
      setSaving(false)
    }
  }

  return (
    <tr>
      <td>
        {user.email}
        {user.name && <div className="muted small">{user.name}</div>}
      </td>
      <td>
        {editing ? (
          <RoleChoice roles={roles} onChange={setRoles} name={`Rôles de ${user.email}`} />
        ) : (
          user.roles.map((r) => (
            <span key={r} className="badge badge-neutral">
              {ROLE_LABELS[r] ?? r}
            </span>
          ))
        )}
        {error && <ErrorText error={error} />}
      </td>
      <td className="num">
        {editing ? (
          <>
            <button onClick={save} disabled={saving || roles.length === 0 || sameRoles(roles, user.roles)}>
              {saving ? 'Enregistrement…' : 'Enregistrer'}
            </button>{' '}
            <button
              className="link"
              onClick={() => {
                setEditing(false)
                setRoles(user.roles)
                setError(undefined)
              }}
            >
              Annuler
            </button>
          </>
        ) : (
          staff && (
            <button className="link" onClick={() => setEditing(true)}>
              Modifier les rôles
            </button>
          )
        )}
      </td>
    </tr>
  )
}

const EMPTY: NewUser = { email: '', password: '', roles: [] }

function NewUserForm({ onCreated }: { onCreated: () => void }) {
  const [user, setUser] = useState<NewUser>(EMPTY)
  const [touched, setTouched] = useState(false)
  const [sending, setSending] = useState(false)
  const [result, setResult] = useState<{ created?: User; error?: Error }>()
  const errors = validateNewUser(user)
  const shown = touched ? errors : {}

  const send = async () => {
    setTouched(true)
    if (Object.keys(errors).length > 0) return
    setSending(true)
    setResult(undefined)
    try {
      const { data } = await postJson<User>('/v1/admin/users', { ...user, email: user.email.trim() })
      setResult({ created: data })
      setUser(EMPTY)
      setTouched(false)
      onCreated()
    } catch (err) {
      setResult({ error: err as Error })
    } finally {
      setSending(false)
    }
  }

  return (
    <Panel title="Nouvel utilisateur" subtitle="Le mot de passe est haché (bcrypt) par le service d'authentification, jamais stocké en clair.">
      <form
        className="form-stack"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          void send()
        }}
      >
        <label className="field">
          Email
          <input type="email" autoComplete="off" value={user.email} onChange={(e) => setUser({ ...user, email: e.target.value })} aria-invalid={!!shown.email} />
          {shown.email && <span className="field-error">{shown.email}</span>}
        </label>
        <label className="field">
          Mot de passe provisoire
          <input type="password" autoComplete="new-password" value={user.password} onChange={(e) => setUser({ ...user, password: e.target.value })} aria-invalid={!!shown.password} />
          {shown.password && <span className="field-error">{shown.password}</span>}
        </label>
        <div className="field">
          Rôles
          <RoleChoice roles={user.roles} onChange={(roles) => setUser({ ...user, roles })} name="Rôles du nouvel utilisateur" />
          {shown.roles && <span className="field-error">{shown.roles}</span>}
        </div>
        <div>
          <button type="submit" disabled={sending}>
            {sending ? 'Création…' : 'Créer le compte'}
          </button>
        </div>
      </form>
      {result?.created && (
        <p className="notice notice-ok" role="status">
          Compte créé : {result.created.email} ({result.created.roles.map((r) => ROLE_LABELS[r] ?? r).join(', ')}).
        </p>
      )}
      {result?.error && (
        <p className="notice notice-error" role="alert">
          {result.error.message.includes('already') || ('status' in result.error && result.error.status === 409)
            ? 'Cette adresse email a déjà un compte.'
            : `Création impossible : ${frenchMessage(result.error.message)}`}
        </p>
      )}
    </Panel>
  )
}
