import { describe, expect, it } from 'vitest'
import { tabsFor } from './rbac'
import type { Role } from './types'

const tabs = (...roles: Role[]) => tabsFor(roles).map((t) => t.number)

// docs/rbac.md : KPI du dashboard (onglet 1) pour le personnel, alertes et logistique (onglets 1, 4) pour admin, analyst,
// logistics, santé des services (onglet 5) et utilisateurs et rôles (onglet 6) pour admin seulement.
describe('tabsFor', () => {
  it('gives every tab to admin', () => expect(tabs('admin')).toEqual([1, 2, 3, 4, 5, 6]))
  it('analyst', () => expect(tabs('analyst')).toEqual([1, 2, 3, 4]))
  it('logistics', () => expect(tabs('logistics')).toEqual([1, 2, 3, 4]))
  it('catalog manager: no orders, no logistics', () => expect(tabs('catalog_manager')).toEqual([1, 3]))
  it('customer: own orders and catalog only', () => expect(tabs('customer')).toEqual([2, 3]))
  it('no role, no tab', () => expect(tabs()).toEqual([]))
  it('several roles add up', () => expect(tabs('catalog_manager', 'logistics')).toEqual([1, 2, 3, 4]))
})
