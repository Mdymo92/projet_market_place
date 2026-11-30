"""The generated gaming mouse catalog is consistent across MongoDB, PostgreSQL and the generator."""

import json
import re

from tests.conftest import ROOT

CATALOG = json.loads((ROOT / "db" / "mongo" / "init" / "catalog_mice.json").read_text(encoding="utf-8"))
SEED_SQL = (ROOT / "db" / "postgres" / "init" / "10_seed.sql").read_text(encoding="utf-8")
GENERATOR = json.loads((ROOT / "streaming" / "generator" / "products.json").read_text())


def test_products_match_the_mongo_validator():
    # same required fields and types as the $jsonSchema in db/mongo/init/01_catalog.js
    for p in CATALOG:
        assert isinstance(p["product_id"], int) and p["product_id"] >= 1
        assert isinstance(p["name"], str) and p["name"]
        assert isinstance(p["category"], str)
        assert isinstance(p["price_cents"], int) and p["price_cents"] >= 0
        assert p["status"] in ("active", "inactive")
        assert isinstance(p["attributes"], dict)


def test_product_ids_are_unique_and_contiguous():
    ids = [p["product_id"] for p in CATALOG]
    assert ids == list(range(1, len(CATALOG) + 1))


def test_every_product_has_stock_in_every_warehouse():
    lines = re.findall(r"^\s+\((\d+), (\d+), (\d+)\)", SEED_SQL, re.M)
    pairs = {(int(p), int(w)) for p, w, _ in lines}
    assert pairs == {(p["product_id"], w) for p in CATALOG for w in (1, 2, 3)}


def test_generator_uses_catalog_prices():
    assert {g["product_id"]: g["price_cents"] for g in GENERATOR} == {
        p["product_id"]: p["price_cents"] for p in CATALOG
    }
