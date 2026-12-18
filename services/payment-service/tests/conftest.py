"""Préparation des tests de payment-service : variables d'environnement, une fabrique de tokens et un client HTTP de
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
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://test:test@localhost:1/test")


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
