"""One test user per role (customer client36@example.com = "Client 36" of the orders seed, 5 orders)
+ the orders service account. Passwords come from .env.

Run with: make seed   (docker compose exec auth-service python -m app.seed_users)
"""

import os

from app.core.database import get_sessionmaker
from app.repositories.user_repository import ServiceAccountRepository, UserRepository
from app.security.passwords import hash_password
from app.services.auth_service import sha256

USERS = [
    ("admin@market.local", "SEED_ADMIN_PASSWORD", ["admin"], "Admin Market"),
    ("catalog@market.local", "SEED_CATALOG_MANAGER_PASSWORD", ["catalog_manager"], "Equipe catalogue"),
    ("analyst@market.local", "SEED_ANALYST_PASSWORD", ["analyst"], "Analyste BI"),
    ("logistics@market.local", "SEED_LOGISTICS_PASSWORD", ["logistics"], "Equipe logistique"),
    # same email as "Client 36" in the orders seed: the orders service links them on the first call
    ("client36@example.com", "SEED_CUSTOMER_PASSWORD", ["customer"], "Client 36"),
]


def main() -> None:
    with get_sessionmaker()() as session:
        users = UserRepository(session)
        for email, env_var, roles, name in USERS:
            if users.by_email(email):
                print(f"exists  {email}")
                continue
            users.create(email, hash_password(os.environ[env_var]), roles, name=name)
            print(f"created {email} {roles}")
        ServiceAccountRepository(session).upsert("orders-service", sha256(os.environ["ORDERS_SERVICE_API_KEY"]))
        session.commit()
    print("service account orders-service ready")


if __name__ == "__main__":
    main()
