"""Prometheus metrics of the catalog team (catalog_manager role in the streaming table of the brief).

The brief asks two indicators for this role: the 4xx and 5xx errors of the mutations, and how long a price
change takes to be taken into account (target < 1 min). GraphQL answers 200 even when a mutation fails, so the
HTTP metrics cannot see those errors: each mutation counts its own outcome. A change reaches the other teams
through its product_updated event (Kafka, then the lake): the relay measures the time from the change to the
event acknowledged by Kafka.
"""

from prometheus_client import Counter, Histogram

MUTATIONS = Counter(
    "catalog_mutations_total",
    "Catalog GraphQL mutations by outcome: ok, 4xx (the caller's fault) or 5xx (a service down, a bug)",
    ["mutation", "outcome"],
)
CLIENT_ERRORS = {"UNAUTHENTICATED", "FORBIDDEN", "BAD_USER_INPUT", "NOT_FOUND", "CONFLICT"}  # the caller's fault: 4xx

EVENT_DELAY = Histogram(
    "catalog_product_event_delay_seconds",
    "Time from a product change to its product_updated event acknowledged by Kafka",
    buckets=(0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120, 300),
)


def outcome(error: Exception | None) -> str:
    """ok, 4xx when the caller is at fault (GraphQL code in CLIENT_ERRORS), 5xx otherwise."""
    if error is None:
        return "ok"
    code = (getattr(error, "extensions", None) or {}).get("code")
    return "4xx" if code in CLIENT_ERRORS else "5xx"
