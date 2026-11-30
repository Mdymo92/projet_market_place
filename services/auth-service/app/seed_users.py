"""One test user per role + the orders service account. Passwords come from .env.

Run with: make seed   (docker compose exec auth-service python -m app.seed_users)
"""

import os

from app.core.database import get_sessionmaker
from app.repositories.user_repository import ServiceAccountRepository, UserRepository
from app.security.passwords import hash_password
from app.services.auth_service import sha256

USERS = [
    ("admin@market.local", "SEED_ADMIN_PASSWORD", ["admin"]),
    ("catalog@market.local", "SEED_CATALOG_MANAGER_PASSWORD", ["catalog_manager"]),
    ("analyst@market.local", "SEED_ANALYST_PASSWORD", ["analyst"]),
    ("logistics@market.local", "SEED_LOGISTICS_PASSWORD", ["logistics"]),
]


def main() -> None:
    with get_sessionmaker()() as session:
        users = UserRepository(session)
        for email, env_var, roles in USERS:
            if users.by_email(email):
                print(f"exists  {email}")
                continue
            users.create(email, hash_password(os.environ[env_var]), roles)
            print(f"created {email} {roles}")
        ServiceAccountRepository(session).upsert("orders-service", sha256(os.environ["ORDERS_SERVICE_API_KEY"]))
        session.commit()
    print("service account orders-service ready")


if __name__ == "__main__":
    main()
