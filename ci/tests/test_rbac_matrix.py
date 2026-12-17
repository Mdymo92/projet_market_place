"""La matrice des droits correspond au tableau du sujet "Qui a le droit d'appeler quoi", ligne par ligne."""

import importlib.util

from conftest import ROOT

spec = importlib.util.spec_from_file_location("rbac", ROOT / "services/orders-service/app/security/rbac.py")
rbac = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rbac)


def test_every_action_uses_known_roles():
    for action, roles in rbac.MATRIX.items():
        assert set(roles) <= {*rbac.ALL_ROLES, rbac.ANONYMOUS}, action


def test_anonymous_only_reads_the_catalog():
    assert [a for a, roles in rbac.MATRIX.items() if rbac.ANONYMOUS in roles] == ["catalog:read"]


def test_customer_rights_follow_the_teacher_note():
    # "lire le catalogue, creer une commande, lire uniquement ses propres commandes"
    assert sorted(a for a, roles in rbac.MATRIX.items() if "customer" in roles) == [
        "catalog:read",
        "orders:create",
        "orders:read_own",
    ]


def test_matrix_matches_the_brief_table():
    expected = {
        "orders:read": {"admin", "analyst", "logistics", "service_account"},
        "orders:read_own": {"customer"},
        "orders:create": {"admin", "service_account", "customer"},
        "catalog:read": {
            "admin",
            "catalog_manager",
            "analyst",
            "logistics",
            "service_account",
            "customer",
            "anonymous",
        },
        "catalog:write": {"admin", "catalog_manager"},
        "stock:read": {"admin", "analyst", "logistics", "service_account"},
        "stock:write": {"admin", "logistics", "service_account"},
        "dashboard:read": {"admin", "catalog_manager", "analyst", "logistics"},
        "users:write": {"admin"},
        "roles:write": {"admin"},
    }
    for action, roles in expected.items():
        assert set(rbac.MATRIX[action]) == roles, action
