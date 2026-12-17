// Utilisateur MongoDB en lecture seule pour le batch du lake (data/spark/jobs/batch_mongo_to_raw.py), comme le rôle
// PostgreSQL analytics_reader : rôle intégré "read" sur la base market seulement, mot de passe depuis ANALYTICS_DB_PASSWORD.
// Tourne sur un volume neuf (docker-entrypoint-initdb.d) et de nouveau à chaque démarrage via le service ponctuel
// mongo-users (docker-compose.yml), donc un volume plus ancien, ou un mot de passe changé dans .env, se répare
// tout seul : l'utilisateur est créé s'il manque, sinon son mot de passe et son rôle sont remis à ceux du .env.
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
