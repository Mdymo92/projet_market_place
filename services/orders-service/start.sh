#!/bin/sh
# Démarrage du conteneur : migrer notre schéma, charger les données de démo si vide, puis servir.
set -e
if [ -f alembic.ini ]; then alembic upgrade head; fi
if [ -f app/seed.py ]; then python -m app.seed; fi
# sur docker stop (SIGTERM) : ne plus accepter, finir les appels en cours (8 s au plus, avant le
# SIGKILL de Docker à 10 s), puis sortir ; Kong envoie les appels suivants à l'autre instance
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 8
