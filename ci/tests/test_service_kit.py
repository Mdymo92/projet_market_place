"""Each service carries its own copy of the shared building blocks (one service = one folder, see ADR-007).

This test keeps the copies identical: change one, run `python scripts/sync_service_kit.py`, commit.
"""

from conftest import ROOT, SERVICES

KIT = [
    "app/core/logging.py",
    "app/core/observability.py",
    "app/security/__init__.py",
    "app/security/jwt.py",
    "app/security/rbac.py",
    "app/security/dependencies.py",
    "app/exceptions/__init__.py",
    "app/exceptions/errors.py",
    "app/exceptions/handlers.py",
    "app/clients/resilience.py",
    "app/core/events.py",
]
REFERENCE = ROOT / "services" / "orders-service"


def test_every_service_has_the_teacher_layout():
    for service in SERVICES:
        for part in (
            "Dockerfile",
            "requirements.txt",
            ".env.example",
            "app/main.py",
            "app/routers",
            "app/schemas",
            "app/services",
            "app/repositories",
            "app/models",
            "app/security",
            "app/core",
            "app/exceptions",
            "tests",
        ):
            assert (service / part).exists(), f"{service.name}: {part} missing"


def test_shared_files_are_identical():
    for rel in KIT:
        reference = (REFERENCE / rel).read_text()
        for service in SERVICES:
            copy = service / rel
            if copy.exists():
                assert copy.read_text() == reference, f"{service.name}/{rel} differs from orders-service"
