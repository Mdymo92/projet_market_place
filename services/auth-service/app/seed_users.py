"""One test user per role (customer client36@example.com = "Client 36" of the orders seed, 3 orders)
+ the service accounts of the orders and catalog services. Passwords and API keys come from .env.

Runs at every container start (start.sh -> app/seed.py), so `make up` alone gives working accounts, also
right after `make clean`. Idempotent: an existing user is kept as it is (its password is not reset).
By hand: make seed   (docker compose exec auth-service python -m app.seed_users)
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

# service_account role: orders-service (Saga calls), catalog-service (stock lines of a new product, orders check)
SERVICE_ACCOUNTS = [("orders-service", "ORDERS_SERVICE_API_KEY"), ("catalog-service", "CATALOG_SERVICE_API_KEY")]


def main() -> None:
    with get_sessionmaker()() as session:
        users = UserRepository(session)
        for email, env_var, roles, name in USERS:
            if users.by_email(email):
                print(f"exists  {email}")
                continue
            if not os.environ.get(env_var):  # an older .env: say what to add instead of stopping the service
                print(f"skipped {email}: add {env_var} to .env (see .env.example)")
                continue
            users.create(email, hash_password(os.environ[env_var]), roles, name=name)
            print(f"created {email} {roles}")
        accounts = ServiceAccountRepository(session)
        for name, env_var in SERVICE_ACCOUNTS:
            if os.environ.get(env_var):
                accounts.upsert(name, sha256(os.environ[env_var]))
                print(f"service account {name} ready")
            else:  # an older .env: say what to add instead of failing the whole seed
                print(f"skipped service account {name}: add {env_var} to .env (see .env.example)")
        session.commit()


if __name__ == "__main__":
    main()
