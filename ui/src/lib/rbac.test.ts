import { describe, expect, it } from 'vitest'
import { tabsFor } from './rbac'
import type { Role } from './types'

const tabs = (...roles: Role[]) => tabsFor(roles).map((t) => t.number)

// docs/rbac.md: dashboard KPIs (tab 1) for staff, alerts and logistics (tabs 1, 4) for admin, analyst,
// logistics, services health (tab 5) and users and roles (tab 6) for admin only.
describe('tabsFor', () => {
  it('gives every tab to admin', () => expect(tabs('admin')).toEqual([1, 2, 3, 4, 5, 6]))
  it('analyst', () => expect(tabs('analyst')).toEqual([1, 2, 3, 4]))
  it('logistics', () => expect(tabs('logistics')).toEqual([1, 2, 3, 4]))
  it('catalog manager: no orders, no logistics', () => expect(tabs('catalog_manager')).toEqual([1, 3]))
  it('customer: own orders and catalog only', () => expect(tabs('customer')).toEqual([2, 3]))
  it('no role, no tab', () => expect(tabs()).toEqual([]))
  it('several roles add up', () => expect(tabs('catalog_manager', 'logistics')).toEqual([1, 2, 3, 4]))
})
