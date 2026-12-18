"""Métriques Prometheus de l'équipe catalogue (rôle catalog_manager dans le tableau streaming du sujet).

Le sujet demande deux indicateurs pour ce rôle : les erreurs 4xx et 5xx des mutations, et le temps que met un changement
de prix à être pris en compte (cible < 1 min). GraphQL répond 200 même quand une mutation échoue, donc les
métriques HTTP ne voient pas ces erreurs : chaque mutation compte son propre résultat. Un changement atteint les
autres équipes
par son événement product_updated (Kafka, puis le lake) : le relais mesure le temps entre le changement et
l'événement acquitté par Kafka.
"""

from prometheus_client import Counter, Histogram

MUTATIONS = Counter(
    "catalog_mutations_total",
    "Catalog GraphQL mutations by outcome: ok, 4xx (the caller's fault) or 5xx (a service down, a bug)",
    ["mutation", "outcome"],
)
# la faute de l'appelant : 4xx
CLIENT_ERRORS = {"UNAUTHENTICATED", "FORBIDDEN", "BAD_USER_INPUT", "NOT_FOUND", "CONFLICT"}

EVENT_DELAY = Histogram(
    "catalog_product_event_delay_seconds",
    "Time from a product change to its product_updated event acknowledged by Kafka",
    buckets=(0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120, 300),
)


def outcome(error: Exception | None) -> str:
    """ok, 4xx quand l'appelant est en faute (code GraphQL dans CLIENT_ERRORS), 5xx sinon."""
    if error is None:
        return "ok"
    code = (getattr(error, "extensions", None) or {}).get("code")
    return "4xx" if code in CLIENT_ERRORS else "5xx"
