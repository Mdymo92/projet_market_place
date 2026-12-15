// Tab 3, Catalogue: GraphQL documents of contracts/graphql/schema.graphql and the product form.
// Prices are typed in euros and sent in integer cents, parsed from the text (never through a float).
import type { Product, ProductInput, ProductPage, ProductStatus } from './types'

const PRODUCT_FIELDS = 'productId name category priceCents status tags description attributes stock indexedAt'

export const PRODUCTS_QUERY = `query Products($filter: ProductFilter, $limit: Int, $offset: Int) {
  products(filter: $filter, limit: $limit, offset: $offset) { total items { ${PRODUCT_FIELDS} } }
}`

export const PRODUCT_QUERY = `query Product($id: Int!) { product(productId: $id) { ${PRODUCT_FIELDS} } }`

export const CATEGORIES_QUERY = 'query Categories { categories }'

export const CREATE_PRODUCT = `mutation Create($input: ProductInput!) { createProduct(input: $input) { ${PRODUCT_FIELDS} } }`
export const UPDATE_PRODUCT = `mutation Update($id: Int!, $input: ProductUpdate!) { updateProduct(productId: $id, input: $input) { ${PRODUCT_FIELDS} } }`
export const ARCHIVE_PRODUCT = `mutation Archive($id: Int!) { archiveProduct(productId: $id) { ${PRODUCT_FIELDS} } }`
export const DELETE_PRODUCT = 'mutation Delete($id: Int!) { deleteProduct(productId: $id) { productId deleted status } }'

/** The catalog service gives at most 100 products per page (product_service.py). */
export const MAX_PAGE = 100

/**
 * Every product of a filter, page after page (the catalog caps a page at 100 and has 198 mice), sorted by name.
 * `fetchPage` runs PRODUCTS_QUERY with the given limit and offset.
 */
export async function allProducts(fetchPage: (limit: number, offset: number) => Promise<ProductPage>): Promise<Product[]> {
  const items: Product[] = []
  for (let offset = 0; ; offset += MAX_PAGE) {
    const page = await fetchPage(MAX_PAGE, offset)
    items.push(...page.items)
    if (page.items.length < MAX_PAGE || items.length >= page.total) break
  }
  return items.sort((a, b) => a.name.localeCompare(b.name, 'fr'))
}

/** Names of some products in one request (aliases p1, p2...), for the lines of an order. */
export function productNamesQuery(ids: number[]): string | null {
  const unique = [...new Set(ids)].filter((id) => Number.isInteger(id) && id > 0)
  if (unique.length === 0) return null
  return `query Names { ${unique.map((id) => `p${id}: product(productId: ${id}) { productId name }`).join(' ')} }`
}

export interface CatalogFilters {
  search: string
  category: string
  status: ProductStatus | ''
  maxPrice: string
}

/** The ProductFilter of the GraphQL query; empty fields are left out. */
export function productFilter(f: CatalogFilters): Record<string, unknown> {
  const filter: Record<string, unknown> = {}
  if (f.search.trim()) filter.search = f.search.trim()
  if (f.category) filter.category = f.category
  if (f.status) filter.status = f.status
  const max = parseEuros(f.maxPrice)
  if (f.maxPrice.trim() && max !== null) filter.maxPriceCents = max
  return filter
}

/** "12,99", "12.9", "12" or "1 299,00 €" -> integer cents; null if it is not an amount. */
export function parseEuros(text: string): number | null {
  const clean = text.replace(/[\s  €]/g, '')
  const match = /^(\d+)(?:[.,](\d{1,2}))?$/.exec(clean)
  if (!match) return null
  return Number(match[1]) * 100 + Number((match[2] ?? '0').padEnd(2, '0'))
}

/** Integer cents -> text for the form input ("12,99"). */
export function centsToInput(cents: number): string {
  return `${Math.floor(cents / 100)},${String(cents % 100).padStart(2, '0')}`
}

export interface ProductForm {
  name: string
  category: string
  price: string
  status: ProductStatus
  tags: string
  description: string
  attributes: string
}

export const EMPTY_FORM: ProductForm = { name: '', category: '', price: '', status: 'active', tags: '', description: '', attributes: '' }

export function formOf(p: Product): ProductForm {
  return {
    name: p.name,
    category: p.category,
    price: centsToInput(p.priceCents),
    status: p.status,
    tags: p.tags.join(', '),
    description: p.description ?? '',
    attributes: p.attributes ? JSON.stringify(p.attributes, null, 2) : '',
  }
}

export type FormErrors = Partial<Record<keyof ProductForm, string>>

/** Check the form and build the ProductInput, or give one message per wrong field. */
export function inputOf(form: ProductForm): { input: ProductInput } | { errors: FormErrors } {
  const errors: FormErrors = {}
  if (!form.name.trim()) errors.name = 'Nom obligatoire.'
  if (!form.category.trim()) errors.category = 'Catégorie obligatoire.'
  const priceCents = parseEuros(form.price)
  if (priceCents === null) errors.price = 'Prix en euros, par exemple 49,90.'
  else if (priceCents <= 0) errors.price = 'Le prix doit être supérieur à 0.'
  let attributes: Record<string, unknown> | null = null
  if (form.attributes.trim()) {
    try {
      const parsed: unknown = JSON.parse(form.attributes)
      if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('not an object')
      attributes = parsed as Record<string, unknown>
    } catch {
      errors.attributes = 'Objet JSON attendu, par exemple { "dpi_max": 16000 }.'
    }
  }
  if (Object.keys(errors).length > 0) return { errors }
  return {
    input: {
      name: form.name.trim(),
      category: form.category.trim(),
      priceCents: priceCents as number,
      status: form.status,
      tags: [...new Set(form.tags.split(',').map((t) => t.trim()).filter(Boolean))],
      description: form.description.trim() || null,
      attributes,
    },
  }
}

/** Only the fields that changed, for updateProduct (ProductUpdate: every field optional). */
export function changesOf(before: Product, input: ProductInput): Partial<ProductInput> {
  const now: ProductInput = {
    name: before.name,
    category: before.category,
    priceCents: before.priceCents,
    status: before.status,
    tags: before.tags,
    description: before.description ?? null,
    attributes: before.attributes ?? null,
  }
  const changes: Partial<ProductInput> = {}
  for (const key of Object.keys(input) as (keyof ProductInput)[]) {
    if (JSON.stringify(input[key]) !== JSON.stringify(now[key])) (changes as Record<string, unknown>)[key] = input[key]
  }
  return changes
}
