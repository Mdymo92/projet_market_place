"""The rights matrix matches the brief table "Qui a le droit d'appeler quoi", row by row."""

import importlib.util

from conftest import ROOT

spec = importlib.util.spec_from_file_location("rbac", ROOT / "services/orders-service/app/security/rbac.py")
rbac = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rbac)


def test_every_action_uses_known_roles():
    for action, roles in rbac.MATRIX.items():
        assert set(roles) <= set(rbac.ALL_ROLES), action


def test_matrix_matches_the_brief_table():
    expected = {
        "orders:read": {"admin", "analyst", "logistics", "service_account"},
        "orders:create": {"admin", "service_account"},
        "catalog:read": {"admin", "catalog_manager", "analyst", "logistics", "service_account"},
        "catalog:write": {"admin", "catalog_manager"},
        "stock:read": {"admin", "analyst", "logistics"},
        "stock:write": {"admin", "logistics", "service_account"},
        "dashboard:read": {"admin", "catalog_manager", "analyst", "logistics"},
        "users:write": {"admin"},
        "roles:write": {"admin"},
    }
    for action, roles in expected.items():
        assert set(rbac.MATRIX[action]) == roles, action
