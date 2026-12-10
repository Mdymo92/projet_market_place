"""Rights matrix (volet 3), copied from the brief table "Qui a le droit d'appeler quoi",
plus the customer role added by the teacher's note on authentication.

Documented in docs/rbac.md and checked row by row by ci/tests/test_rbac_matrix.py.
"""

ADMIN = "admin"
CATALOG_MANAGER = "catalog_manager"
ANALYST = "analyst"
LOGISTICS = "logistics"
SERVICE = "service_account"
CUSTOMER = "customer"  # shop customer: browses without an account, logs in to order
# not a role in the database: a visitor without a token, given only by the catalog service (public reads)
ANONYMOUS = "anonymous"

ALL_ROLES = (ADMIN, CATALOG_MANAGER, ANALYST, LOGISTICS, SERVICE, CUSTOMER)
STAFF_ROLES = (ADMIN, CATALOG_MANAGER, ANALYST, LOGISTICS)  # must log in before anything else

# action -> roles allowed
MATRIX: dict[str, tuple[str, ...]] = {
    # auth
    "users:read": (ADMIN,),
    "users:write": (ADMIN,),
    "roles:write": (ADMIN,),
    # orders
    "orders:read": (ADMIN, ANALYST, LOGISTICS, SERVICE),  # all orders
    "orders:read_own": (CUSTOMER,),  # only the caller's orders, filtered by the orders service
    "orders:create": (ADMIN, SERVICE, CUSTOMER),  # a customer orders for themself only
    # catalog
    "catalog:read": (*ALL_ROLES, ANONYMOUS),
    "catalog:write": (ADMIN, CATALOG_MANAGER),
    # stock
    "stock:read": (ADMIN, LOGISTICS, ANALYST, SERVICE),  # SERVICE: the catalog shows the stock per product
    "stock:write": (ADMIN, LOGISTICS, SERVICE),
    "stock:reserve": (ADMIN, SERVICE),
    # payments
    "payments:create": (SERVICE,),
    "payments:read": (ADMIN, ANALYST),
    # dashboard
    "dashboard:read": STAFF_ROLES,
    "dashboard:ops": (ADMIN, ANALYST, LOGISTICS),
    "observability:read": (ADMIN,),
}


def allowed(action: str, roles: list[str] | tuple[str, ...]) -> bool:
    return any(role in MATRIX[action] for role in roles)
