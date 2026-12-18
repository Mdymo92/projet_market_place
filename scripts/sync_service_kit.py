"""Copie les briques partagées d'orders-service vers tous les autres services.

Chaque service garde sa propre copie (un service = un dossier, voir ADR-007) ; ci/tests/test_service_kit.py
échoue si une copie diverge. À lancer après avoir changé un de ces fichiers dans orders-service :
    python scripts/sync_service_kit.py
"""

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ci" / "tests"))
from test_service_kit import KIT, REFERENCE  # noqa: E402

from conftest import SERVICES  # noqa: E402

for service in SERVICES:
    if service == REFERENCE:
        continue
    for rel in KIT:
        target = service / rel
        if target.exists() or rel.startswith(("app/security/", "app/exceptions/", "app/core/")):
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REFERENCE / rel, target)
print(f"kit copied from {REFERENCE.name} to {len(SERVICES) - 1} services")
