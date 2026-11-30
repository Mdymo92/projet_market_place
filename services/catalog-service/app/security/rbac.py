"""Rights matrix (volet 3), copied from the brief table "Qui a le droit d'appeler quoi".

Documented in docs/rbac.md and checked row by row by ci/tests/test_rbac_matrix.py.
"""

ADMIN = "admin"
CATALOG_MANAGER = "catalog_manager"
ANALYST = "analyst"
LOGISTICS = "logistics"
SERVICE = "service_account"

ALL_ROLES = (ADMIN, CATALOG_MANAGER, ANALYST, LOGISTICS, SERVICE)
HUMAN_ROLES = (ADMIN, CATALOG_MANAGER, ANALYST, LOGISTICS)

# action -> roles allowed
MATRIX: dict[str, tuple[str, ...]] = {
    # auth
    "users:read": (ADMIN,),
    "users:write": (ADMIN,),
    "roles:write": (ADMIN,),
    # orders
    "orders:read": (ADMIN, ANALYST, LOGISTICS, SERVICE),
    "orders:create": (ADMIN, SERVICE),
    # catalog
    "catalog:read": ALL_ROLES,
    "catalog:write": (ADMIN, CATALOG_MANAGER),
    # stock
    "stock:read": (ADMIN, LOGISTICS, ANALYST),
    "stock:write": (ADMIN, LOGISTICS, SERVICE),
    "stock:reserve": (ADMIN, SERVICE),
    # payments
    "payments:create": (SERVICE,),
    "payments:read": (ADMIN, ANALYST),
    # dashboard
    "dashboard:read": HUMAN_ROLES,
    "dashboard:ops": (ADMIN, ANALYST, LOGISTICS),
    "observability:read": (ADMIN,),
}


def allowed(action: str, roles: list[str] | tuple[str, ...]) -> bool:
    return any(role in MATRIX[action] for role in roles)
