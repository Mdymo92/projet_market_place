// Onglet 3, "Souris similaires" : ce que le lake a calculé (consumption/product_similarity, docs/recommandations.md),
// affiché sous la fiche produit. score = 60 % specs + 25 % vues communes + 15 % achats communs, chacun entre 0 et 1.
import type { SimilarProduct } from './types'

export const SIMILAR_LIMIT = 4

export function similarPath(productId: number, limit = SIMILAR_LIMIT): string {
  return `/v1/dashboard/products/${productId}/similar?limit=${limit}`
}

/** 0.873 -> 87 (pourcentage, borné à 0..100). */
export function matchPercent(score: number): number {
  return Math.round(Math.min(1, Math.max(0, score)) * 100)
}

/** Les parts du score, pour l'infobulle et le jury : "specs 80 % · vues 100 % · achats 50 %". */
export function scoreBreakdown(item: Pick<SimilarProduct, 'spec_score' | 'view_score' | 'purchase_score'>): string {
  return [
    `specs ${matchPercent(item.spec_score)} %`,
    `vues ${matchPercent(item.view_score)} %`,
    `achats ${matchPercent(item.purchase_score)} %`,
  ].join(' · ')
}

/** Les raisons à montrer sur une petite carte : le comportement d'abord (c'est ce que les specs seules ne peuvent pas dire), au plus `max`. */
export function topReasons(reasons: string[], max = 3): string[] {
  const behaviour = reasons.filter((r) => r.startsWith('vues') || r.startsWith('achetées'))
  const specs = reasons.filter((r) => !behaviour.includes(r))
  return [...behaviour, ...specs].slice(0, max)
}
