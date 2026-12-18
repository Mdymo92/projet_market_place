// Quel onglet chaque rôle peut ouvrir. Reflète les actions de app/security/rbac.py (docs/rbac.md) :
// l'interface cache seulement ce que le rôle ne peut pas faire, chaque service répond quand même 403 de son côté.
import type { Role } from './types'

const STAFF: Role[] = ['admin', 'catalog_manager', 'analyst', 'logistics']

export const ACTIONS = {
  'dashboard:read': STAFF,
  'dashboard:ops': ['admin', 'analyst', 'logistics'],
  'orders:read': ['admin', 'analyst', 'logistics', 'service_account'],
  'orders:read_own': ['customer'],
  'orders:create': ['admin', 'service_account', 'customer'],
  'catalog:read': ['admin', 'catalog_manager', 'analyst', 'logistics', 'service_account', 'customer'],
  'catalog:write': ['admin', 'catalog_manager'],
  'observability:read': ['admin'],
  'users:read': ['admin'],
} as const satisfies Record<string, readonly Role[]>

export type Action = keyof typeof ACTIONS

export function can(roles: readonly Role[], action: Action): boolean {
  const allowed: readonly Role[] = ACTIONS[action]
  return roles.some((role) => allowed.includes(role))
}

export type TabId = 'overview' | 'orders' | 'catalog' | 'logistics' | 'observability' | 'access'

export interface Tab {
  id: TabId
  number: number
  label: string
  // l'onglet est affiché quand le rôle a au moins une de ces actions
  anyOf: Action[]
}

export const TABS: Tab[] = [
  { id: 'overview', number: 1, label: "Vue d'ensemble", anyOf: ['dashboard:read'] },
  { id: 'orders', number: 2, label: 'Commandes', anyOf: ['orders:read', 'orders:read_own'] },
  { id: 'catalog', number: 3, label: 'Catalogue', anyOf: ['catalog:read'] },
  { id: 'logistics', number: 4, label: 'Logistique', anyOf: ['dashboard:ops'] },
  { id: 'observability', number: 5, label: 'Observabilité', anyOf: ['observability:read'] },
  { id: 'access', number: 6, label: 'Accès & rôles', anyOf: ['users:read'] },
]

export function tabsFor(roles: readonly Role[]): Tab[] {
  return TABS.filter((tab) => tab.anyOf.some((action) => can(roles, action)))
}

export const ROLE_LABELS: Record<Role, string> = {
  admin: 'Administrateur',
  catalog_manager: 'Responsable catalogue',
  analyst: 'Analyste',
  logistics: 'Logistique',
  service_account: 'Compte de service',
  customer: 'Client',
}
