// Catalogue MongoDB (volet 1). "attributes" flexibles par catégorie ; prix en centimes.
// product_id est le lien applicatif avec PostgreSQL (order_items, stock) : pas de FK, vérifié par le code.
const market = db.getSiblingDB("market");

market.createUser({
  user: "catalog_svc",
  pwd: process.env.CATALOG_DB_PASSWORD,
  roles: [{ role: "readWrite", db: "market" }],
});

market.createCollection("catalog", {
  validator: {
    $jsonSchema: {
      bsonType: "object",
      required: ["product_id", "name", "category", "price_cents", "status"],
      properties: {
        product_id: { bsonType: "int", minimum: 1 },
        name: { bsonType: "string", minLength: 1 },
        category: { bsonType: "string" },
        price_cents: { bsonType: "int", minimum: 0 },
        status: { enum: ["active", "inactive"] },
        tags: { bsonType: "array", items: { bsonType: "string" } },
        description: { bsonType: "string" },
        attributes: { bsonType: "object" },
        indexed_at: { bsonType: "date" },
      },
    },
  },
  validationLevel: "strict",
});

market.catalog.createIndex({ product_id: 1 }, { unique: true });
market.catalog.createIndex({ category: 1 });
market.catalog.createIndex({ name: "text", description: "text" });

// Souris gamer générées par scripts/import_mice.py (voir db/sources/README.md)
const fs = require("fs");
const now = new Date();
const products = JSON.parse(fs.readFileSync("/docker-entrypoint-initdb.d/catalog_mice.json", "utf8"));
market.catalog.insertMany(
  products.map((p) => ({ ...p, product_id: NumberInt(p.product_id), price_cents: NumberInt(p.price_cents), indexed_at: now })),
);

// product_id est attribué par le service catalogue à partir de ce compteur ($inc atomique)
market.counters.insertOne({ _id: "product_id", seq: NumberInt(products.length) });

print("catalog ready: " + market.catalog.countDocuments() + " products");
