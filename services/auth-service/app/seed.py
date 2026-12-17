"""Démarrage du conteneur (start.sh) : crée les comptes de test s'ils manquent, avant de servir.

Même code que `make seed` (app/seed_users.py), idempotent, pour qu'on puisse se connecter à une stack neuve
(`make up` après `make clean`) sans deuxième commande.
"""

from app.seed_users import main

if __name__ == "__main__":
    main()
