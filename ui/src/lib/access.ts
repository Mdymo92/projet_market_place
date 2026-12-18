// Onglet 6 "Accès & rôles" (admin) : la matrice des droits de docs/rbac.md affichée en français, et les règles du
// formulaire utilisateur. La matrice est copiée ici parce que l'image de l'application web est construite à partir de ui/ seul ; access.test.ts
// lit docs/rbac.md et échoue dès que les deux diffèrent.
import type { Role } from './types'

export const MATRIX_COLUMNS = ['admin', 'catalog_manager', 'analyst', 'logistics', 'service_account', 'customer', 'visitor'] as const
export type MatrixColumn = (typeof MATRIX_COLUMNS)[number]

export interface MatrixRow {
  /** la ligne telle que les gens la lisent dans l'application */
  label: string
  /** l'API derrière, affichée en police code */
  api?: string
  /** la cellule Action de docs/rbac.md, mot pour mot */
  doc: string
  /** une cellule par colonne de MATRIX_COLUMNS, mot pour mot depuis docs/rbac.md ('' = refusé : 401 ou 403) */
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

/** Les lignes du tableau "## Matrix" de docs/rbac.md : cellule Action et cellules des rôles, sans espaces autour. */
export function parseMatrix(markdown: string): { doc: string; cells: string[] }[] {
  const section = markdown.split('## Matrix')[1] ?? ''
  const table = section.split('\n').filter((line) => line.startsWith('|'))
  return table.slice(2).map((line) => {
    const [doc, ...cells] = line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim())
    return { doc, cells }
  })
}

export type CellKind = 'yes' | 'limited' | 'no'

/** ✓ = autorisé ; ✓ avec un mot (own, active) ou une note = autorisé avec une limite ; vide = refusé. */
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

/** Rôles qu'un admin donne depuis l'application : rôles du personnel. Les clients s'inscrivent eux-mêmes, les comptes de service utilisent une clé d'API. */
export const ASSIGNABLE_ROLES: Role[] = ['admin', 'catalog_manager', 'analyst', 'logistics']

export interface NewUser {
  email: string
  password: string
  roles: Role[]
}

/** Mêmes règles que contracts/openapi/auth.yaml (UserCreate) : le formulaire dit ce qui ne va pas avant l'appel. */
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

/** Même ensemble de rôles, quel que soit l'ordre : rien à enregistrer. */
export function sameRoles(a: readonly Role[], b: readonly Role[]): boolean {
  return a.length === b.length && a.every((r) => b.includes(r))
}

/** Comptes créés par les smoke tests (ci/smoke-test.sh, .ps1) : cachés de la liste des utilisateurs sauf si on les demande. */
export function isTestAccount(email: string): boolean {
  return /^smoke-[^@]*@example\.com$/i.test(email)
}
