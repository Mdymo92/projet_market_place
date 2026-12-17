-- Un schéma par service, possédé par le rôle de ce service (volet 1).
-- Les tables sont créées par chaque service avec ses propres migrations Alembic (services/*/alembic) :
-- propriétaire de son schéma, un service peut créer ses tables, et rien dans les autres schémas.

CREATE SCHEMA auth      AUTHORIZATION auth_svc;
CREATE SCHEMA orders    AUTHORIZATION orders_svc;
CREATE SCHEMA inventory AUTHORIZATION inventory_svc;
CREATE SCHEMA payments  AUTHORIZATION payments_svc;

ALTER ROLE auth_svc      SET search_path = auth;
ALTER ROLE orders_svc    SET search_path = orders;
ALTER ROLE inventory_svc SET search_path = inventory;
ALTER ROLE payments_svc  SET search_path = payments;

-- analytics_reader : lecture seule sur les schémas métier (jamais auth), utilisé seulement par l'extraction
-- batch Spark vers le lake (ADR-003). Les privilèges par défaut couvrent les tables que les services créent plus tard.
GRANT USAGE ON SCHEMA orders, inventory, payments TO analytics_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE orders_svc    IN SCHEMA orders    GRANT SELECT ON TABLES TO analytics_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE inventory_svc IN SCHEMA inventory GRANT SELECT ON TABLES TO analytics_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE payments_svc  IN SCHEMA payments  GRANT SELECT ON TABLES TO analytics_reader;

-- Vérification de l'isolation : se connecter en orders_svc et lancer SELECT * FROM inventory.stock; -> permission denied.
