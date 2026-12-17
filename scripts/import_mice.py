"""Construit le catalogue Market de souris gamer à partir de la fiche technique communautaire.

Source : data/sources/gaming_mouse_specs.xlsx ("Gaming Mouse Spec-sheets", r/MouseReview, mise à jour le 2021-01-29).
Sorties (toutes générées, ne pas modifier à la main) :
  services/catalog-service/mongo/catalog_mice.json          produits chargés par mongo/01_catalog.js
  services/stock-service/app/seed_data/stock_seed.sql       entrepôts et stock par produit
  services/orders-service/app/seed_data/orders_seed.sql     clients et commandes d'exemple
  data/generator/products.json                              id, prix, marque, connexion, poids pour le générateur

Règles :
  - seules les souris avec un prix sont gardées (une boutique ne peut pas vendre un produit sans prix)
  - le prix public en USD est utilisé comme prix en EUR, stocké en centimes entiers
  - "-" et les cellules vides deviennent null ; yes/no deviennent des booléens
  - product_id suit l'ordre de la fiche, à partir de 1

Lancement : python scripts/import_mice.py   (nécessite openpyxl)
"""

import json
import random
from datetime import UTC, datetime
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "sources" / "gaming_mouse_specs.xlsx"

MULTI_WORD_BRANDS = ["Cooler Master", "Dream Machines", "Digital Alliance", "Sharkoon Light", "Vaxee"]
# nom, taux de remplissage visé : Marseille démarre presque saturé (> 90 %) pour pouvoir montrer l'alerte logistique
WAREHOUSES = [("Paris Nord - Gonesse", 0.62), ("Lyon Saint-Priest", 0.78), ("Marseille Vitrolles", 0.93)]

COLUMNS = {
    "name": 0,
    "grip": 1,
    "interface": 2,
    "finish": 3,
    "weight_g": 4,
    "length_mm": 5,
    "width_mm": 6,
    "height_mm": 7,
    "cable": 8,
    "buttons": 9,
    "onboard_memory": 10,
    "software": 11,
    "ptfe_glides": 12,
    "switch": 13,
    "switch_durability_mclicks": 14,
    "sensor": 15,
    "sensor_type": 16,
    "max_dpi": 17,
    "max_ips": 18,
    "max_accel_g": 19,
    "polling_rate_hz": 20,
    "features": 21,
    "msrp_usd": 22,
    "product_page": 23,
}


def clean(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if value in ("", "-", "?", "N/A"):
            return None
        if value.lower() in ("yes", "no"):
            return value.lower() == "yes"
    return value


def number(value):
    value = clean(value)
    if isinstance(value, bool) or value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else round(f, 2)


CONNEXION = {"Wired": "filaire", "Wireless": "sans fil", "Wired/Wireless": "filaire et sans fil"}
SENSOR_TYPE = {"Optical": "optique", "Laser": "laser"}


def brand_of(name: str) -> str:
    for brand in MULTI_WORD_BRANDS:
        if name.lower().startswith(brand.lower()):
            return brand
    return name.split()[0]


def category_of(interface: str | None) -> str:
    if interface and "wireless" in interface.lower():
        return "Souris gamer sans fil"
    return "Souris gamer filaire"


def to_product(product_id: int, row: tuple) -> dict:
    get = {k: clean(row[i]) for k, i in COLUMNS.items()}
    name = str(get["name"])
    brand = brand_of(name)
    weight = number(row[COLUMNS["weight_g"]])
    grips = [g.strip().lower() for g in str(get["grip"]).split(",")] if get["grip"] else []
    tags = ["souris", "gaming", brand.lower()] + [f"grip-{g}" for g in grips]
    if weight is not None and weight < 70:
        tags.append("ultra-legere")

    attributes = {
        "marque": brand,
        "connexion": CONNEXION.get(get["interface"], get["interface"]),
        "prise_en_main": grips,
        "finition": get["finish"],
        "poids_g": weight,
        "dimensions_mm": {
            "longueur": number(row[COLUMNS["length_mm"]]),
            "largeur": number(row[COLUMNS["width_mm"]]),
            "hauteur": number(row[COLUMNS["height_mm"]]),
        },
        "cable": get["cable"],
        "boutons": number(row[COLUMNS["buttons"]]),
        "memoire_embarquee": get["onboard_memory"] if isinstance(get["onboard_memory"], bool) else None,
        "logiciel": get["software"] if isinstance(get["software"], bool) else None,
        "patins_ptfe": get["ptfe_glides"] if isinstance(get["ptfe_glides"], bool) else None,
        "switchs": get["switch"],
        "durabilite_switchs_millions_clics": number(row[COLUMNS["switch_durability_mclicks"]]),
        "capteur": get["sensor"],
        "type_capteur": SENSOR_TYPE.get(get["sensor_type"], get["sensor_type"]),
        "dpi_max": number(row[COLUMNS["max_dpi"]]),
        "vitesse_max_ips": number(row[COLUMNS["max_ips"]]),
        "acceleration_max_g": number(row[COLUMNS["max_accel_g"]]),
        "polling_rate_hz": number(row[COLUMNS["polling_rate_hz"]]),
        "fonctions": get["features"],
        "page_produit": get["product_page"],
    }
    attributes = {k: v for k, v in attributes.items() if v not in (None, [], "")}
    parts = [
        p
        for p in (
            get["sensor"],
            f"{attributes['dpi_max']} DPI" if "dpi_max" in attributes else None,
            f"{weight} g" if weight else None,
            attributes.get("connexion"),
        )
        if p
    ]
    return {
        "product_id": product_id,
        "name": name,
        "category": category_of(get["interface"]),
        "price_cents": round(float(row[COLUMNS["msrp_usd"]]) * 100),
        "status": "active",
        "tags": tags,
        "description": f"Souris gamer {name} : " + ", ".join(str(p) for p in parts) + ".",
        "attributes": attributes,
    }


def load_products() -> list[dict]:
    ws = openpyxl.load_workbook(SOURCE, data_only=True)["Spec-sheets"]
    rows = [r for r in ws.iter_rows(min_row=2, values_only=True) if r[0]]
    priced = [r for r in rows if number(r[COLUMNS["msrp_usd"]]) is not None]
    return [to_product(i, r) for i, r in enumerate(priced, 1)]


def generator_entry(product: dict) -> dict:
    """Ce dont le générateur d'événements a besoin : le prix, et la marque, la connexion et le poids pour naviguer
    comme une personne
    (un visiteur qui regarde une souris sans fil légère regarde souvent des souris semblables ensuite)."""
    a = product["attributes"]
    return {
        "product_id": product["product_id"],
        "price_cents": product["price_cents"],
        "brand": a.get("marque"),
        "wireless": "sans fil" in product["category"].lower(),
        "weight_g": a.get("poids_g"),
    }


HEADER = "-- GENERATED by scripts/import_mice.py from the gaming mouse spec sheet. Do not edit by hand."


def seed_sql(products: list[dict]) -> tuple[str, str]:
    """Renvoie (seed du stock, seed des commandes). Chaque service charge son propre fichier dans son propre schéma."""
    rng = random.Random(42)  # même graine à chaque lancement : données reproductibles
    lines = [
        HEADER,
        f"-- {len(products)} products (product_id 1..{len(products)}) matching the catalog in MongoDB.",
        "",
    ]
    stock, totals = [], [0] * len(WAREHOUSES)
    for p in products:
        for w in range(len(WAREHOUSES)):
            # environ 5 % des lignes presque vides, pour déclencher l'alerte "rupture proche\"
            qty = rng.randint(0, 4) if rng.random() < 0.05 else rng.randint(20, 150)
            totals[w] += qty
            stock.append(f"  ({p['product_id']}, {w + 1}, {qty})")
    lines += [
        "-- Capacity is set so each warehouse starts at its target fill rate",
        "INSERT INTO inventory.warehouses (name, capacity_units) VALUES",
        ",\n".join(f"  ('{n}', {round(totals[i] / rate)})" for i, (n, rate) in enumerate(WAREHOUSES)) + ";",
        "",
        "INSERT INTO inventory.stock (product_id, warehouse_id, quantity) VALUES",
        ",\n".join(stock) + ";",
    ]
    stock_sql = "\n".join(lines) + "\n"
    lines = [
        HEADER,
        "",
        "INSERT INTO orders.customers (name, email)",
        "SELECT 'Client ' || i, 'client' || i || '@example.com' FROM generate_series(1, 50) AS i;",
        "",
        "-- 60 past orders over the last days, 1 to 3 mice each, real catalog prices",
    ]
    statuses = ["paid", "preparing", "delivered", "payment_failed"]
    for i in range(1, 61):
        # la plupart des paniers contiennent une souris ; les plus gros paniers au-dessus de 200 EUR finissent en
        # payment_failed (règle du paiement)
        items = rng.sample(products, rng.choices([1, 2, 3], weights=[70, 25, 5])[0])
        qty = [rng.choices([1, 2], weights=[85, 15])[0] for _ in items]
        total = sum(p["price_cents"] * q for p, q in zip(items, qty, strict=True))
        status = "payment_failed" if total > 20_000 else rng.choice(statuses[:3])
        values = ", ".join(f"({p['product_id']}, {q}, {p['price_cents']})" for p, q in zip(items, qty, strict=True))
        lines.append(
            f"WITH o AS (INSERT INTO orders.orders (customer_id, status, total_cents, created_at) "
            f"VALUES ({rng.randint(1, 50)}, '{status}', {total}, now() - interval '{i * 3} hours') "
            f"RETURNING id, created_at)\n"
            f"INSERT INTO orders.order_items (order_id, order_created_at, product_id, quantity, unit_price_cents)\n"
            f"SELECT o.id, o.created_at, v.p, v.q, v.u FROM o, (VALUES {values}) AS v(p, q, u);"
        )
    return stock_sql, "\n".join(lines) + "\n"


def main() -> None:
    products = load_products()
    stamp = datetime.now(UTC).date().isoformat()
    (ROOT / "services" / "catalog-service" / "mongo" / "catalog_mice.json").write_text(
        json.dumps(products, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    stock_sql, orders_sql = seed_sql(products)
    for service, name, sql in (
        ("stock-service", "stock_seed.sql", stock_sql),
        ("orders-service", "orders_seed.sql", orders_sql),
    ):
        target = ROOT / "services" / service / "app" / "seed_data" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(sql, encoding="utf-8")
    (ROOT / "data" / "generator" / "products.json").write_text(
        json.dumps([generator_entry(p) for p in products], ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"{len(products)} gaming mice written ({stamp})")


if __name__ == "__main__":
    main()
