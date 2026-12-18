"""Matrice des droits (volet 3), copiée du tableau du sujet "Qui a le droit d'appeler quoi",
plus le rôle customer ajouté par la note de l'enseignant sur l'authentification.

Documentée dans docs/rbac.md et vérifiée ligne par ligne par ci/tests/test_rbac_matrix.py.
"""

ADMIN = "admin"
CATALOG_MANAGER = "catalog_manager"
ANALYST = "analyst"
LOGISTICS = "logistics"
SERVICE = "service_account"
CUSTOMER = "customer"  # client de la boutique : navigue sans compte, se connecte pour commander
# pas un rôle en base : un visiteur sans token, donné seulement par le service catalogue (lectures publiques)
ANONYMOUS = "anonymous"

ALL_ROLES = (ADMIN, CATALOG_MANAGER, ANALYST, LOGISTICS, SERVICE, CUSTOMER)
STAFF_ROLES = (ADMIN, CATALOG_MANAGER, ANALYST, LOGISTICS)  # doit se connecter avant tout le reste

# action -> rôles autorisés
MATRIX: dict[str, tuple[str, ...]] = {
    # auth
    "users:read": (ADMIN,),
    "users:write": (ADMIN,),
    "roles:write": (ADMIN,),
    # commandes
    "orders:read": (ADMIN, ANALYST, LOGISTICS, SERVICE),  # toutes les commandes
    "orders:read_own": (CUSTOMER,),  # seulement les commandes de l'appelant, filtrées par le service commandes
    "orders:create": (ADMIN, SERVICE, CUSTOMER),  # un client ne commande que pour lui-même
    # catalogue
    "catalog:read": (*ALL_ROLES, ANONYMOUS),
    "catalog:write": (ADMIN, CATALOG_MANAGER),
    # stock
    "stock:read": (ADMIN, LOGISTICS, ANALYST, SERVICE),  # SERVICE : le catalogue montre le stock par produit
    "stock:write": (ADMIN, LOGISTICS, SERVICE),
    "stock:reserve": (ADMIN, SERVICE),
    # paiements
    "payments:create": (SERVICE,),
    "payments:read": (ADMIN, ANALYST),
    # dashboard
    "dashboard:read": STAFF_ROLES,
    "dashboard:ops": (ADMIN, ANALYST, LOGISTICS),
    "observability:read": (ADMIN,),
}


def allowed(action: str, roles: list[str] | tuple[str, ...]) -> bool:
    return any(role in MATRIX[action] for role in roles)
