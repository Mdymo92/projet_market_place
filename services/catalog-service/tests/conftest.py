"""Préparation des tests de catalog-service : variables d'environnement, une fabrique de tokens et un client HTTP de
test."""

import os
import sys
from pathlib import Path

import pytest

SERVICE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SERVICE_ROOT.parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-test-secret-123")
os.environ.setdefault("JWT_ISSUER", "market-auth")
os.environ.setdefault("LOG_FORMAT", "text")
os.environ.setdefault("MONGO_URL", "mongodb://test:test@localhost:1/market")


@pytest.fixture
def token():
    from app.security import create_access_token

    def make(*roles: str, ttl_minutes: int = 15) -> dict:
        return {"Authorization": f"Bearer {create_access_token('1', list(roles), ttl_minutes)}"}

    return make


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


class NoStock:
    """Par défaut pour chaque test : le service inventory n'est pas interrogé (les tests qui vérifient le stock posent
    le leur)."""

    async def of(self, product_id):
        return None


@pytest.fixture(autouse=True)
def no_stock_service(monkeypatch):
    from app.routers import graphql

    monkeypatch.setattr(graphql, "stock_totals", lambda: NoStock())
