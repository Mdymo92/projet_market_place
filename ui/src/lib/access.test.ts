import { describe, expect, it } from 'vitest'
import { ASSIGNABLE_ROLES, MATRIX, MATRIX_COLUMNS, cellKind, cellText, parseMatrix, sameRoles, toggleRole, validateNewUser, isTestAccount } from './access'
import { ROLE_LABELS } from './rbac'
// lu comme texte par Vite : la copie dans access.ts doit rester la matrice de la doc
import RBAC_MD from '../../../docs/rbac.md?raw'

describe('rights matrix of tab 6', () => {
  it('is docs/rbac.md, row by row and cell by cell', () => {
    expect(MATRIX.map(({ doc, cells }) => ({ doc, cells }))).toEqual(parseMatrix(RBAC_MD))
  })

  it('has the columns of docs/rbac.md, in the same order', () => {
    const header = RBAC_MD.split('## Matrix')[1].split('\n').find((l: string) => l.startsWith('| Action'))!
    const columns = header.split('|').map((c: string) => c.trim()).filter(Boolean).slice(1)
    expect(columns).toEqual([...MATRIX_COLUMNS])
  })

  it('a cell changed by hand in the docs is caught', () => {
    const broken = RBAC_MD.replace('| Read payments | ✓ | | ✓ |', '| Read payments | ✓ | ✓ | ✓ |')
    expect(MATRIX.map(({ doc, cells }) => ({ doc, cells }))).not.toEqual(parseMatrix(broken))
  })

  it('reads ✓, ✓ with a limit and empty cells', () => {
    expect(['✓', '✓ own', '(token needed: Kong)', ''].map(cellKind)).toEqual(['yes', 'limited', 'limited', 'no'])
    expect(['✓', '✓ own', '✓ active', ''].map(cellText)).toEqual(['oui', 'les siennes', 'actifs', '—'])
  })
})

describe('user form', () => {
  it('follows UserCreate of the auth contract', () => {
    expect(validateNewUser({ email: 'lea@market.local', password: 'a'.repeat(12), roles: ['analyst'] })).toEqual({})
    expect(validateNewUser({ email: 'lea', password: 'short', roles: [] })).toEqual({
      email: 'Adresse email invalide.',
      password: '12 caractères au moins.',
      roles: 'Choisir au moins un rôle.',
    })
  })

  it('only offers staff roles, each with a label', () => {
    expect(ASSIGNABLE_ROLES).toEqual(['admin', 'catalog_manager', 'analyst', 'logistics'])
    expect(ASSIGNABLE_ROLES.every((r) => ROLE_LABELS[r])).toBe(true)
  })

  it('toggles a role and compares sets of roles', () => {
    expect(toggleRole(['analyst'], 'logistics')).toEqual(['analyst', 'logistics'])
    expect(toggleRole(['analyst', 'logistics'], 'analyst')).toEqual(['logistics'])
    expect(sameRoles(['analyst', 'logistics'], ['logistics', 'analyst'])).toBe(true)
    expect(sameRoles(['analyst'], ['analyst', 'admin'])).toBe(false)
  })
})

describe('test accounts', () => {
  it('spots the accounts of the smoke tests only', () => {
    expect(isTestAccount('smoke-1765793000@example.com')).toBe(true)
    expect(isTestAccount('client36@example.com')).toBe(false)
    expect(isTestAccount('smoke-1@market.local')).toBe(false)
  })
})
