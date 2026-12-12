// Read-only MongoDB user for the lake batch (data/spark/jobs/batch_mongo_to_raw.py), like the PostgreSQL
// role analytics_reader: built-in role "read" on the market database only, password from ANALYTICS_DB_PASSWORD.
// Runs on a fresh volume (docker-entrypoint-initdb.d) and again on every start through the one-shot
// service mongo-users (docker-compose.yml), so an older volume, or a password changed in .env, heals
// itself: the user is created when missing, otherwise its password and role are set to the .env ones.
const market = db.getSiblingDB("market");
const password = process.env.ANALYTICS_DB_PASSWORD;

if (!password) {
  throw new Error("ANALYTICS_DB_PASSWORD is not set (see .env)");
}
if (market.getUser("analytics_reader")) {
  market.updateUser("analytics_reader", { pwd: password, roles: [{ role: "read", db: "market" }] });
  print("analytics_reader updated (password from .env, read on market)");
} else {
  market.createUser({ user: "analytics_reader", pwd: password, roles: [{ role: "read", db: "market" }] });
  print("analytics_reader created (read on market)");
}
