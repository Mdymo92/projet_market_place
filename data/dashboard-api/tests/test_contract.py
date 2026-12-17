"""Contrat d'abord : chaque chemin de contracts/openapi/dashboard.yaml existe dans ce service."""

import yaml

from tests.conftest import REPO_ROOT


def test_routes_match_the_openapi_contract():
    from app.main import app

    contract = yaml.safe_load((REPO_ROOT / "contracts" / "openapi" / "dashboard.yaml").read_text())
    routes = {(m, r.path) for r in app.routes for m in getattr(r, "methods", set())}
    for path, operations in contract["paths"].items():
        for method in operations:
            assert (method.upper(), path) in routes, f"{method.upper()} {path} is in the contract but not in the code"


def test_health_and_metrics_are_open(client):
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/metrics").status_code == 200
