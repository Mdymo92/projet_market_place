// Which tab each role may open. Mirrors the actions of app/security/rbac.py (docs/rbac.md):
// the UI only hides what the role cannot do, each service still answers 403 on its own.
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
  // the tab is shown when the role holds at least one of these actions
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
