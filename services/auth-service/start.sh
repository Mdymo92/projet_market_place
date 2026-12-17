#!/bin/sh
# Démarrage du conteneur : migrer notre schéma, charger les données de démo si vide, puis servir.
set -e
if [ -f alembic.ini ]; then alembic upgrade head; fi
if [ -f app/seed.py ]; then python -m app.seed; fi
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
