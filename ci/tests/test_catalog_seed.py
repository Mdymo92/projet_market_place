"""Le catalogue de souris gamer est cohérent entre MongoDB, le seed du stock et le générateur."""

import json
import re

from conftest import ROOT

CATALOG = json.loads((ROOT / "services/catalog-service/mongo/catalog_mice.json").read_text(encoding="utf-8"))
STOCK_SQL = (ROOT / "services/stock-service/app/seed_data/stock_seed.sql").read_text(encoding="utf-8")
ORDERS_SQL = (ROOT / "services/orders-service/app/seed_data/orders_seed.sql").read_text(encoding="utf-8")
GENERATOR = json.loads((ROOT / "data/generator/products.json").read_text())


def test_products_match_the_mongo_validator():
    for p in CATALOG:
        assert isinstance(p["product_id"], int) and p["product_id"] >= 1
        assert isinstance(p["name"], str) and p["name"]
        assert isinstance(p["category"], str)
        assert isinstance(p["price_cents"], int) and p["price_cents"] >= 0
        assert p["status"] in ("active", "inactive")
        assert isinstance(p["attributes"], dict)


def test_product_ids_are_unique_and_contiguous():
    assert [p["product_id"] for p in CATALOG] == list(range(1, len(CATALOG) + 1))


def test_every_product_has_stock_in_every_warehouse():
    lines = re.findall(r"^\s+\((\d+), (\d+), (\d+)\)", STOCK_SQL, re.M)
    assert {(int(p), int(w)) for p, w, _ in lines} == {(p["product_id"], w) for p in CATALOG for w in (1, 2, 3)}


def test_each_seed_stays_in_its_own_schema():
    assert "orders." not in STOCK_SQL and "inventory." in STOCK_SQL
    assert "inventory." not in ORDERS_SQL and "orders." in ORDERS_SQL


def test_generator_uses_catalog_prices():
    assert {g["product_id"]: g["price_cents"] for g in GENERATOR} == {
        p["product_id"]: p["price_cents"] for p in CATALOG
    }


def test_demo_customer_account_has_orders():
    # make seed crée le compte client client36@example.com : le seed des commandes doit lui en donner
    seed_users = (ROOT / "services/auth-service/app/seed_users.py").read_text(encoding="utf-8")
    assert '"client36@example.com"' in seed_users
    assert "SELECT 'Client ' || i, 'client' || i || '@example.com' FROM generate_series(1, 50)" in ORDERS_SQL
    assert ORDERS_SQL.count("created_at) VALUES (36, ") == 3  # rbac.md et le smoke test attendent 3 commandes
