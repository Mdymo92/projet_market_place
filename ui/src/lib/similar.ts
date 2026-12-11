// Tab 3, "Souris similaires": what the lake computed (consumption/product_similarity, docs/recommandations.md),
// shown under the product sheet. score = 60 % specs + 25 % co-views + 15 % co-purchases, each between 0 and 1.
import type { SimilarProduct } from './types'

export const SIMILAR_LIMIT = 4

export function similarPath(productId: number, limit = SIMILAR_LIMIT): string {
  return `/v1/dashboard/products/${productId}/similar?limit=${limit}`
}

/** 0.873 -> 87 (percent, clamped to 0..100). */
export function matchPercent(score: number): number {
  return Math.round(Math.min(1, Math.max(0, score)) * 100)
}

/** The parts of the score, for the tooltip and the jury: "specs 80 % · vues 100 % · achats 50 %". */
export function scoreBreakdown(item: Pick<SimilarProduct, 'spec_score' | 'view_score' | 'purchase_score'>): string {
  return [
    `specs ${matchPercent(item.spec_score)} %`,
    `vues ${matchPercent(item.view_score)} %`,
    `achats ${matchPercent(item.purchase_score)} %`,
  ].join(' · ')
}

/** Which sources back the suggestion: the catalog always, the clicks and the orders when the pair was seen. */
export function sourcesOf(item: Pick<SimilarProduct, 'co_views' | 'co_purchases'>): string[] {
  return ['MongoDB', ...(item.co_views > 0 ? ['Kafka'] : []), ...(item.co_purchases > 0 ? ['PostgreSQL'] : [])]
}

/** The reasons to show on a small card: behaviour first (it is what specs alone cannot say), at most `max`. */
export function topReasons(reasons: string[], max = 3): string[] {
  const behaviour = reasons.filter((r) => r.startsWith('vues') || r.startsWith('achetées'))
  const specs = reasons.filter((r) => !behaviour.includes(r))
  return [...behaviour, ...specs].slice(0, max)
}
