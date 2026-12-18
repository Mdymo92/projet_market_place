#!/usr/bin/env bash
# Démo du contrôle des rôles : se connecter, puis montrer la réponse brute de la Dashboard API via Kong.
# Utilisation : scripts/dashboard_as.sh <email> <variable du mot de passe dans .env>
set -a; . ./.env; set +a
PASSWORD=${!2}

TOKEN=$(curl -s -X POST http://localhost:8000/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d "{\"email\":\"$1\",\"password\":\"$PASSWORD\"}" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')

echo "TOKEN=$TOKEN"
echo
curl -si http://localhost:8000/v1/dashboard/summary -H "Authorization: Bearer $TOKEN"
echo
