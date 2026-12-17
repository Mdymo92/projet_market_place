// Les services répondent en anglais (contrats, logs, tests) ; l'application web affiche du français. Les messages connus sont reconstruits
// ici, de la même façon que lib/orders.ts traduit les détails du Saga ; un message inconnu est affiché tel quel.

const MESSAGES: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^not enough stock for product (\d+): asked (\d+), available (\d+)$/, (m) => `Stock insuffisant pour le produit n° ${m[1]} : ${m[2]} demandé(s), ${m[3]} disponible(s)`],
  [/^not enough stock, order (\S+) cancelled$/, (m) => `Stock insuffisant, la commande ${m[1]} est annulée`],
  [/^this Idempotency-Key was already used for another order$/, () => 'Cette commande a déjà été envoyée avec un autre panier'],
  [/^order not found$/, () => 'Commande introuvable'],
  [/^this order belongs to another customer$/, () => 'Cette commande appartient à un autre client'],
  [/^a customer can only order for themself$/, () => 'Un client ne peut commander que pour lui-même'],
  [/^product (\d+) not found$/, (m) => `Produit n° ${m[1]} introuvable`],
  [/^warehouse (\d+) not found$/, (m) => `Entrepôt n° ${m[1]} introuvable`],
  [/^product (\d+) still has (\d+) units in stock: set them to 0 first$/, (m) => `Le produit n° ${m[1]} a encore ${m[2]} unité(s) en stock : mettez-les d'abord à 0`],
  [/^product (\d+) has reservations: it was ordered, archive it instead$/, (m) => `Le produit n° ${m[1]} a déjà été commandé : archivez-le plutôt`],
  [/^email already used$/, () => 'Cet email est déjà utilisé'],
  [/^you cannot delete your own account$/, () => 'Vous ne pouvez pas supprimer votre propre compte'],
  [/^user (\d+) not found$/, (m) => `Utilisateur n° ${m[1]} introuvable`],
  [/^(unknown user|invalid credentials)$/, () => 'Email ou mot de passe incorrect'],
  [/^invalid or expired refresh token$/, () => 'Session expirée, reconnectez-vous'],
  [/^name must not be empty$/, () => 'Le nom est obligatoire'],
  [/^category must not be empty$/, () => 'La catégorie est obligatoire'],
  [/^priceCents must be >= 0 \(integer cents\)$/, () => 'Le prix doit être positif ou nul'],
  [/^attributes must be a JSON object$/, () => 'Les caractéristiques doivent être un objet JSON'],
  [/^(auth|stock|orders) service unavailable, (.*)retry later$/, (m) => {
    const service = { auth: "d'authentification", stock: 'de stock', orders: 'de commandes' }[m[1]]
    const kept = m[2].includes('not created') ? 'produit non créé, ' : m[2].includes('kept') ? 'produit conservé, ' : ''
    return `Service ${service} indisponible, ${kept}réessayez dans un instant`
  }],
  [/^events of this product not yet sent to Kafka, product kept, retry later$/, () => 'Les événements du produit ne sont pas encore partis vers Kafka : produit conservé, réessayez dans un instant'],
  [/^forbidden: role not allowed for .*$/, () => "Votre rôle ne permet pas cette action"],
]

/** Un message de service en français quand il est connu, sinon inchangé. */
export function frenchMessage(message: string): string {
  for (const [pattern, text] of MESSAGES) {
    const match = message.match(pattern)
    if (match) return text(match)
  }
  return message
}

const CODES: Record<string, string> = {
  BAD_USER_INPUT: 'Saisie invalide',
  NOT_FOUND: 'Introuvable',
  CONFLICT: 'Conflit',
  UNAUTHENTICATED: 'Session expirée',
  DEPENDENCY_UNAVAILABLE: 'Service indisponible',
  INTERNAL_SERVER_ERROR: 'Erreur du service',
}

/** Le libellé français d'un code d'erreur GraphQL. */
export function frenchCode(code: string): string {
  return CODES[code] ?? code
}
