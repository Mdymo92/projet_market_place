// Types de contracts/openapi/auth.yaml et contracts/openapi/dashboard.yaml.
// Les montants sont en centimes entiers, les dates en chaînes ISO (UTC), les jours sont des jours français (AAAA-MM-JJ).

export type Role = 'admin' | 'catalog_manager' | 'analyst' | 'logistics' | 'service_account' | 'customer'

export interface TokenPair {
  access_token: string
  refresh_token?: string
  token_type: 'bearer'
  expires_in: number
}

export interface User {
  id: number
  email: string
  name?: string
  roles: Role[]
}

export interface Summary {
  day: string
  orders_today: number
  orders_placed?: number
  revenue_today_cents: number
  average_basket_cents: number
  failed_payments?: number
  stockout_rate?: number | null
  sessions?: number | null
  conversion_rate?: number | null
  abandoned_carts?: number | null
  computed_at?: string
  data_as_of?: string | null
}

export interface HourPoint {
  hour: string
  orders: number
  revenue_cents: number
}

export interface TopProduct {
  rank: number
  product_id: number
  product_name: string | null
  units: number
  revenue_cents: number
}

// GET /v1/dashboard/products/{id}/similar : "souris similaires" calculées par le lake (Spark)
export interface SimilarProduct {
  rank: number
  product_id: number
  name: string | null
  brand: string | null
  price_cents: number | null
  score: number
  spec_score: number
  view_score: number
  purchase_score: number
  co_views: number
  co_purchases: number
  reasons: string[]
}

export interface SimilarProducts {
  product_id: number
  items: SimilarProduct[]
  data_as_of: string | null
}

export interface LowStockLine {
  product_id: number
  product_name: string | null
  warehouse_id: number
  warehouse: string | null
  quantity: number
}

export interface WarehouseLine {
  warehouse_id: number
  warehouse: string
  stored_units: number
  capacity_units: number
  fill_rate: number
  near_saturation: boolean
  units_shipped_today: number
}

export interface MinuteKpis {
  window_start: string
  window_end: string
  product_views: number
  add_to_cart: number
  checkouts: number
  orders: number
  revenue_cents: number
  payments: number
  payments_failed: number
  events: number
  avg_ingest_latency_ms?: number | null
  max_ingest_latency_ms?: number | null
}

export const ALERT_TYPES = [
  'low_stock',
  'payment_failure',
  'order_spike',
  'abandoned_cart',
  'warehouse_saturation',
] as const
export type AlertType = (typeof ALERT_TYPES)[number]

export interface Alert {
  alert_id: string
  type: AlertType
  severity: 'info' | 'warning' | 'critical'
  message: string
  at: string
  window_start?: string | null
  window_end?: string | null
  context?: Record<string, unknown> | null
  detected_at?: string | null
  latency_ms?: number | null
}

// contracts/openapi/orders.yaml
export const ORDER_STATUSES = ['pending', 'paid', 'preparing', 'payment_failed', 'delivered', 'cancelled'] as const
export type OrderStatus = (typeof ORDER_STATUSES)[number]

export interface Order {
  id: number
  reference: string
  customer_id: number
  customer_name?: string | null
  status: OrderStatus
  total_cents: number
  created_at: string
}

export interface OrderItem {
  product_id: number
  quantity: number
  unit_price_cents: number
}

export type SagaStepName = 'reserve_stock' | 'pay' | 'release_stock' | 'confirm'
export type SagaOutcome = 'ok' | 'failed' | 'compensated'

export interface SagaStep {
  step: SagaStepName
  outcome: SagaOutcome
  detail?: string | null
  at: string
}

export interface OrderDetail extends Order {
  items: OrderItem[]
  saga: SagaStep[]
}

// contracts/graphql/schema.graphql
export type ProductStatus = 'active' | 'inactive'

export interface Product {
  productId: number
  name: string
  category: string
  priceCents: number
  status: ProductStatus
  tags: string[]
  description?: string | null
  attributes?: Record<string, unknown> | null
  stock?: number | null
  indexedAt?: string | null
}

export interface ProductPage {
  items: Product[]
  total: number
}

export interface ProductInput {
  name: string
  category: string
  priceCents: number
  status: ProductStatus
  tags: string[]
  description: string | null
  attributes: Record<string, unknown> | null
}

// contracts/openapi/dashboard.yaml, onglet 5 (admin)
export interface ServiceHealth {
  service: string
  status: 'ok' | 'degraded' | 'down'
  p95_latency_ms: number | null
  error_rate: number | null
  requests_per_s: number | null
}

export type KpiGroup = 'throughput' | 'latency' | 'health'
export type KpiUnit = 'per_s' | 'ms' | 's' | 'count' | 'ratio'

export interface Indicator {
  id: string
  label: string
  group: KpiGroup
  unit: KpiUnit
  objective: number | null
  value: number | null
  ok: boolean | null
  values: (number | null)[]
}

export interface Performance {
  minutes: number
  step_s: number
  times: string[]
  indicators: Indicator[]
}
