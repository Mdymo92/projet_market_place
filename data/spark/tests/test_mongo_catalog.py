"""Catalogue MongoDB -> raw -> staging -> curated -> consumption sur un Spark local.

Les documents imitent ce que lit le connecteur MongoDB Spark : des `attributes` imbriqués dont les clés changent d'un
produit à l'autre (pas de câble sur une souris sans fil, un poids entier ou décimal).
Ces tests échouent si le document n'est pas gardé entier dans raw, si un contrôle est retiré, ou si la jointure avec les
lignes de commande perd une ligne.
"""

import json
from datetime import date, datetime

import pytest

from conftest import load_job

extract = load_job("batch_mongo_to_raw")
staging = load_job("raw_to_staging")
cur = load_job("staging_to_curated")
con = load_job("curated_to_consumption")
D0, D1 = date(2026, 11, 30), date(2026, 12, 1)
T1 = datetime(2026, 12, 1, 6, 0)
RAW_COLUMNS = (
    "mongo_id string, product_id long, document string, _batch_id string, _extracted_at timestamp, "
    "_source string, ingest_date date"
)


def doc(product_id=1, **changes):
    body = {
        "product_id": product_id,
        "name": f"Souris {product_id}",
        "category": "Souris gamer filaire",
        "price_cents": 4999,
        "status": "active",
        "tags": ["souris", "gaming"],
        "description": "test",
        "attributes": {
            "marque": "AORUS",
            "connexion": "filaire",
            "prise_en_main": ["claw", "fingertip"],
            "poids_g": 76,
            "dpi_max": 6200,
            "polling_rate_hz": 1000,
            "boutons": 8,
            "capteur": "PixArt PMW3327",
            "type_capteur": "optique",
            "cable": "1.8m",
            "dimensions_mm": {"longueur": 117, "largeur": 63, "hauteur": 36},
        },
    }
    if product_id is None:
        body.pop("product_id")
    for key, value in changes.items():
        if key == "attributes":
            body["attributes"] = {**body["attributes"], **value}
        elif value is None:
            body.pop(key, None)
        else:
            body[key] = value
    return body


def raw_rows(spark, docs, extracted_at=T1, day=D1, batch="b1"):
    rows = [
        (f"oid{i}", d.get("product_id"), json.dumps(d), batch, extracted_at, "mongo:market.catalog", day)
        for i, d in enumerate(docs)
    ]
    return spark.createDataFrame(rows, RAW_COLUMNS)


# ---------------------------------------------------------------- MongoDB -> raw


def test_raw_keeps_the_whole_document_and_its_lineage(spark):
    # ce que donne le connecteur : _id en texte, attributes en struct fusionnée sur tous les documents
    docs = spark.createDataFrame(
        [("65a1", 7, "AORUS M2", 3999, ("AORUS", 76.0, None), datetime(2026, 12, 1, 5, 0))],
        "_id string, product_id int, name string, price_cents int, "
        "attributes struct<marque:string, poids_g:double, cable:string>, indexed_at timestamp",
    )
    row = extract.to_raw(docs, "catalog", "batch-1", datetime(2026, 12, 1, 6, 0)).first()
    assert row.mongo_id == "65a1" and row.product_id == 7
    document = json.loads(row.document)
    assert document["name"] == "AORUS M2" and document["attributes"]["marque"] == "AORUS"
    assert "cable" not in document["attributes"]  # un attribut que le produit n'a pas reste absent
    assert "_id" not in document
    assert row._source == "mongo:market.catalog" and row._batch_id == "batch-1"
    assert row.ingest_date == D1


def test_extract_uses_the_read_only_user_and_the_env_password():
    uri = extract.mongo_uri({"ANALYTICS_DB_PASSWORD": "p@ss/word"})
    assert uri == "mongodb://analytics_reader:p%40ss%2Fword@mongo:27017/market?authSource=market"
    with pytest.raises(SystemExit):
        extract.mongo_uri({})
    assert "counters" not in extract.COLLECTIONS


# ---------------------------------------------------------------- raw -> staging


@pytest.fixture(scope="module")
def staged_catalog(spark):
    docs = [
        doc(1),
        doc(2, attributes={"poids_g": 58.5, "connexion": "sans fil"}),  # poids décimal
        doc(3, attributes={"dpi_max": -5}),  # mauvais DPI
        doc(4, price_cents=-1),  # prix négatif
        doc(5, status="deleted"),  # absent de l'enum du validateur
        doc(6, name="  "),  # nom vide
        doc(7),
        doc(7, name="copy"),  # product_id deux fois dans un snapshot : les deux rejetés
        doc(None),  # pas de product_id
        doc(8, attributes={"poids_g": "lourd"}),  # poids qui n'est pas un nombre
    ]
    # un produit sans aucun des attributs optionnels est valide
    bare = doc(9)
    bare["attributes"] = {"marque": "Logitech"}
    older = raw_rows(spark, [doc(1, price_cents=1)], extracted_at=datetime(2026, 12, 1, 1, 0), batch="old")
    raw = raw_rows(spark, [*docs, bare]).unionByName(older)
    valid, rejected = staging.stage_catalog(raw)
    return {r.product_id: r for r in valid.collect()}, rejected.collect()


def test_catalog_valid_rows_are_typed(staged_catalog):
    valid, _ = staged_catalog
    assert set(valid) == {1, 2, 9}
    one = valid[1]
    assert one.price_cents == 4999  # le dernier snapshot du jour, pas celui de 01:00
    assert one.brand == "AORUS" and one.connection == "filaire" and one.weight_g == 76.0
    assert one.dpi_max == 6200 and one.polling_rate_hz == 1000 and one.buttons == 8
    assert one.grips == ["claw", "fingertip"]
    assert json.loads(one.attributes)["dimensions_mm"]["longueur"] == 117  # autres attributs gardés en JSON
    assert "cable" in one.attribute_keys and "poids_g" in one.attribute_keys
    assert valid[2].weight_g == 58.5 and valid[2].connection == "sans fil"
    assert one.snapshot_date == D1
    assert "document" not in valid[1].asDict()


def test_catalog_missing_attributes_are_null_not_rejected(staged_catalog):
    valid, _ = staged_catalog
    bare = valid[9]
    assert bare.brand == "Logitech" and bare.weight_g is None and bare.dpi_max is None
    assert bare.attribute_keys == ["marque"]


def test_catalog_rejected_rows_keep_their_reasons_and_document(staged_catalog):
    _, rejected = staged_catalog
    reasons = {}
    for r in rejected:
        reasons.setdefault(r.product_id, []).append(r.reasons)
        assert json.loads(r.document)  # le texte brut, pour le rejouer une fois corrigé
    assert reasons[3] == [["bad_dpi_max"]]
    assert reasons[4] == [["negative_price"]]
    assert reasons[5] == [["bad_status"]]
    assert reasons[6] == [["missing_name"]]
    assert reasons[7] == [["duplicate_key"], ["duplicate_key"]]
    assert reasons[8] == [["bad_weight_g"]]
    assert "missing_product_id" in reasons[None][0]
    assert len(rejected) == 8  # 11 lues = 3 valides + 8 en quarantaine, rien d'écarté


# ---------------------------------------------------------------- curated et consumption


@pytest.fixture(scope="module")
def products(spark, staged_catalog):
    rows = [
        (1, "AORUS M2", "Souris gamer filaire", "AORUS", 3999, "active", D0),
        (1, "AORUS M2", "Souris gamer filaire", "AORUS", 4999, "active", D1),
        (2, "G Pro", "Souris gamer sans fil", "Logitech", 9999, "inactive", D1),
    ]
    catalog = spark.createDataFrame(
        rows,
        "product_id long, name string, category string, brand string, price_cents long, status string, "
        "snapshot_date date",
    )
    for column, spark_type in [
        ("connection", "string"),
        ("weight_g", "double"),
        ("dpi_max", "long"),
        ("polling_rate_hz", "long"),
        ("buttons", "long"),
        ("sensor", "string"),
        ("sensor_type", "string"),
        ("grips", "array<string>"),
        ("tags", "array<string>"),
        ("attributes", "string"),
        ("attribute_keys", "array<string>"),
    ]:
        from pyspark.sql import functions as F

        catalog = catalog.withColumn(column, F.lit(None).cast(spark_type))
    return cur.build_products(catalog)


@pytest.fixture(scope="module")
def lines(spark):
    return spark.createDataFrame(
        [
            (10, 1, 2, 1000, 2000, True, D1),
            (11, 1, 1, 1000, 1000, True, D1),
            (11, 2, 1, 5000, 5000, True, D1),
            (12, 3, 1, 700, 700, True, D1),  # le produit 3 n'est pas dans le catalogue
            (13, 2, 9, 5000, 45000, False, D1),  # paiement échoué : pas de chiffre d'affaires
        ],
        "order_id long, product_id long, quantity long, unit_price_cents long, line_cents long, "
        "is_revenue boolean, order_date date",
    )


def test_curated_products_is_the_current_catalog(products):
    rows = {r.product_id: r for r in products.collect()}
    assert set(rows) == {1, 2}
    assert rows[1].price_cents == 4999  # dernier snapshot
    assert rows[1].is_active and not rows[2].is_active


def test_sales_by_category_joins_postgres_lines_and_the_mongo_catalog(lines, products):
    sales = {(r.category, r.brand): r for r in con.build_sales_by_category_daily(lines, products).collect()}
    wired = sales[("Souris gamer filaire", "AORUS")]
    assert (wired.orders, wired.products, wired.units, wired.revenue_cents) == (2, 1, 3, 3000)
    wireless = sales[("Souris gamer sans fil", "Logitech")]
    assert (wireless.units, wireless.revenue_cents) == (1, 5000)  # la commande échouée est laissée de côté
    assert sales[("inconnu", "inconnu")].revenue_cents == 700  # gardé, pas écarté par la jointure
    assert sum(r.revenue_cents for r in sales.values()) == 2000 + 1000 + 5000 + 700


def test_top_products_carry_the_catalog_names(lines, products):
    top = {r.product_id: r for r in con.build_top_products_daily(lines, products).collect()}
    assert top[2].product_name == "G Pro" and top[2].brand == "Logitech"
    assert top[3].product_name is None  # produit inconnu quand même classé
    assert top[2].rank == 1
