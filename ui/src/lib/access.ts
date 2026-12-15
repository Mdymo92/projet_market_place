// Tab 6 "Accès & rôles" (admin): the rights matrix of docs/rbac.md shown in French, and the rules of the
// user form. The matrix is copied here because the web app image is built from ui/ alone; access.test.ts
// reads docs/rbac.md and fails as soon as the two differ.
import type { Role } from './types'

export const MATRIX_COLUMNS = ['admin', 'catalog_manager', 'analyst', 'logistics', 'service_account', 'customer', 'visitor'] as const
export type MatrixColumn = (typeof MATRIX_COLUMNS)[number]

export interface MatrixRow {
  /** the row as people read it in the app */
  label: string
  /** the API behind it, shown in code font */
  api?: string
  /** the Action cell of docs/rbac.md, word for word */
  doc: string
  /** one cell per column of MATRIX_COLUMNS, word for word from docs/rbac.md ('' = refused: 401 or 403) */
  cells: string[]
}

export const MATRIX: MatrixRow[] = [
  { label: 'Créer et supprimer des utilisateurs, attribuer des rôles', api: 'POST, DELETE /v1/admin/users, POST /v1/admin/roles', doc: 'Create and delete users, assign roles (`POST /v1/admin/users`, `DELETE /v1/admin/users/{id}`, `/v1/admin/roles`)', cells: ['✓', '', '', '', '', '', ''] },
  { label: "S'inscrire comme client", api: 'POST /v1/auth/register', doc: 'Sign up as a customer (`POST /v1/auth/register`)', cells: ['', '', '', '', '', '', '✓'] },
  { label: 'Lire toutes les commandes', api: 'GET /v1/orders', doc: 'Read all orders (`GET /v1/orders`)', cells: ['✓', '', '✓', '✓', '✓', '', ''] },
  { label: 'Lire ses propres commandes seulement', api: 'orders:read_own', doc: 'Read **own** orders only (`orders:read_own`)', cells: ['', '', '', '', '', '✓', ''] },
  { label: 'Passer une commande', api: 'POST /v1/orders', doc: 'Create an order', cells: ['✓', '', '', '', '✓', '✓ own', ''] },
  { label: 'Lire le catalogue', api: 'GraphQL products', doc: 'Read catalog', cells: ['✓', '✓', '✓', '✓', '✓', '✓ active', '✓ active'] },
  { label: 'Souris similaires d’un produit', api: 'GET /v1/dashboard/products/{id}/similar', doc: '"Souris similaires" of a product (`GET /v1/dashboard/products/{id}/similar`, `catalog:read`)', cells: ['✓', '✓', '✓', '✓', '✓', '✓', '(token needed: Kong)'] },
  { label: 'Créer et modifier des produits', api: 'GraphQL mutations', doc: 'Create / edit products', cells: ['✓', '✓', '', '', '', '', ''] },
  { label: 'Lire le stock et les entrepôts', api: 'GET /v1/warehouses', doc: 'Read stock and warehouses', cells: ['✓', '', '✓', '✓', '✓', '', ''] },
  { label: 'Modifier le stock', api: 'PUT /v1/inventory/{id}', doc: 'Change stock (`PUT /v1/inventory/{id}`)', cells: ['✓', '', '', '✓', '✓', '', ''] },
  { label: 'Réserver et rendre du stock (Saga)', doc: 'Reserve / release stock (Saga)', cells: ['✓', '', '', '', '✓', '', ''] },
  { label: 'Créer un paiement', api: 'POST /v1/payments', doc: 'Create a payment', cells: ['', '', '', '', '✓', '', ''] },
  { label: 'Lire les paiements', doc: 'Read payments', cells: ['✓', '', '✓', '', '', '', ''] },
  { label: 'Chiffres du jour (onglet 1)', api: 'GET /v1/dashboard/summary', doc: 'Dashboard KPIs (tab 1)', cells: ['✓', '✓', '✓', '✓', '', '', ''] },
  { label: 'Alertes, stock bas, logistique (onglets 1 et 4)', doc: 'Alerts, low stock, logistics (tabs 1, 4)', cells: ['✓', '', '✓', '✓', '', '', ''] },
  { label: 'Santé des services et KPIs de performance (onglet 5)', doc: 'Services health and performance KPIs (tab 5)', cells: ['✓', '', '', '', '', '', ''] },
]

/** The rows of the "## Matrix" table of docs/rbac.md: Action cell and the role cells, trimmed. */
export function parseMatrix(markdown: string): { doc: string; cells: string[] }[] {
  const section = markdown.split('## Matrix')[1] ?? ''
  const table = section.split('\n').filter((line) => line.startsWith('|'))
  return table.slice(2).map((line) => {
    const [doc, ...cells] = line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim())
    return { doc, cells }
  })
}

export type CellKind = 'yes' | 'limited' | 'no'

/** ✓ = allowed; ✓ with a word (own, active) or a note = allowed with a limit; empty = refused. */
export function cellKind(cell: string): CellKind {
  if (cell === '') return 'no'
  return cell === '✓' ? 'yes' : 'limited'
}

const LIMITS: Record<string, string> = {
  '✓ own': 'les siennes',
  '✓ active': 'actifs',
  '(token needed: Kong)': 'jeton exigé par Kong',
}

export function cellText(cell: string): string {
  if (cell === '✓') return 'oui'
  if (cell === '') return '—'
  return LIMITS[cell] ?? cell
}

/** Roles an admin gives from the app: staff roles. Customers sign up themselves, service accounts use an API key. */
export const ASSIGNABLE_ROLES: Role[] = ['admin', 'catalog_manager', 'analyst', 'logistics']

export interface NewUser {
  email: string
  password: string
  roles: Role[]
}

/** Same rules as contracts/openapi/auth.yaml (UserCreate): the form says what is wrong before the call. */
export function validateNewUser(user: NewUser): Partial<Record<keyof NewUser, string>> {
  const errors: Partial<Record<keyof NewUser, string>> = {}
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(user.email.trim())) errors.email = 'Adresse email invalide.'
  if (user.password.length < 12) errors.password = '12 caractères au moins.'
  if (user.roles.length === 0) errors.roles = 'Choisir au moins un rôle.'
  return errors
}

export function toggleRole(roles: readonly Role[], role: Role): Role[] {
  return roles.includes(role) ? roles.filter((r) => r !== role) : [...roles, role]
}

/** Same set of roles, whatever the order: nothing to save. */
export function sameRoles(a: readonly Role[], b: readonly Role[]): boolean {
  return a.length === b.length && a.every((r) => b.includes(r))
}

/** Accounts made by the smoke tests (ci/smoke-test.sh, .ps1): hidden from the users list unless asked for. */
export function isTestAccount(email: string): boolean {
  return /^smoke-[^@]*@example\.com$/i.test(email)
}
