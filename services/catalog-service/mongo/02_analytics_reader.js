// Read-only MongoDB user for the lake batch (data/spark/jobs/batch_mongo_to_raw.py), like the PostgreSQL
// role analytics_reader: built-in role "read" on the market database only, password from ANALYTICS_DB_PASSWORD.
// Runs once on a fresh volume (docker-entrypoint-initdb.d). On an existing volume, run it by hand
// (docker compose exec mongo ..., see data/README.md): it does nothing when the user already exists.
const market = db.getSiblingDB("market");
const password = process.env.ANALYTICS_DB_PASSWORD;

if (!password) {
  throw new Error("ANALYTICS_DB_PASSWORD is not set (see .env)");
}
if (market.getUser("analytics_reader")) {
  print("analytics_reader already exists");
} else {
  market.createUser({ user: "analytics_reader", pwd: password, roles: [{ role: "read", db: "market" }] });
  print("analytics_reader created (read on market)");
}
