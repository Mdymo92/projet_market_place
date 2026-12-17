#!/usr/bin/env bash
# Demo of the role check: log in, then show the raw response of the Dashboard API through Kong.
# Usage: scripts/dashboard_as.sh <email> <password variable in .env>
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
