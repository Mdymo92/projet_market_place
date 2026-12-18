"""Un utilisateur de test par rôle (client client36@example.com = "Client 36" du seed des commandes, 3 commandes)
+ les comptes de service des services commandes et catalogue. Les mots de passe et clés d'API viennent de .env.

Tourne à chaque démarrage du conteneur (start.sh -> app/seed.py), donc `make up` seul donne des comptes qui
marchent, aussi
juste après `make clean`. Idempotent : un utilisateur existant est gardé tel quel (son mot de passe n'est pas
réinitialisé).
À la main : make seed   (docker compose exec auth-service python -m app.seed_users)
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
    # même email que "Client 36" dans le seed des commandes : le service commandes les relie au premier appel
    ("client36@example.com", "SEED_CUSTOMER_PASSWORD", ["customer"], "Client 36"),
]

# rôle service_account : orders-service (appels du Saga), catalog-service (lignes de stock d'un nouveau produit,
# vérification des commandes)
SERVICE_ACCOUNTS = [("orders-service", "ORDERS_SERVICE_API_KEY"), ("catalog-service", "CATALOG_SERVICE_API_KEY")]


def main() -> None:
    with get_sessionmaker()() as session:
        users = UserRepository(session)
        for email, env_var, roles, name in USERS:
            if users.by_email(email):
                print(f"exists  {email}")
                continue
            if not os.environ.get(env_var):  # un .env plus ancien : dire quoi ajouter au lieu d'arrêter le service
                print(f"skipped {email}: add {env_var} to .env (see .env.example)")
                continue
            users.create(email, hash_password(os.environ[env_var]), roles, name=name)
            print(f"created {email} {roles}")
        accounts = ServiceAccountRepository(session)
        for name, env_var in SERVICE_ACCOUNTS:
            if os.environ.get(env_var):
                accounts.upsert(name, sha256(os.environ[env_var]))
                print(f"service account {name} ready")
            else:  # un .env plus ancien : dire quoi ajouter au lieu de faire échouer tout le seed
                print(f"skipped service account {name}: add {env_var} to .env (see .env.example)")
        session.commit()


if __name__ == "__main__":
    main()
