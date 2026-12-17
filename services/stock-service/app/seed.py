"""Données de démo du schéma inventory, chargées une fois au démarrage quand les tables sont vides.

Le fichier SQL est généré par scripts/import_mice.py à partir de la fiche technique des souris gamer.
"""

from pathlib import Path

from sqlalchemy import text

from app.core.database import get_engine

SQL_FILE = Path(__file__).parent / "seed_data" / "stock_seed.sql"


def main() -> None:
    with get_engine().begin() as conn:
        if conn.execute(text("SELECT count(*) FROM inventory.warehouses")).scalar():
            print("seed: data already there, nothing to do")
            return
        statements = [s.strip() for s in SQL_FILE.read_text(encoding="utf-8").split(";\n") if s.strip()]
        for statement in statements:
            if not all(line.startswith("--") for line in statement.splitlines()):
                conn.exec_driver_sql(statement)
    print(f"seed: {len(statements)} statements loaded from {SQL_FILE.name}")


if __name__ == "__main__":
    main()
