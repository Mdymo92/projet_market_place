-- One schema per service, owned by that service's role (volet 1).
-- The tables are created by each service with its own Alembic migrations (services/*/alembic):
-- as owner of its schema, a service can create its tables, and nothing in the other schemas.

CREATE SCHEMA auth      AUTHORIZATION auth_svc;
CREATE SCHEMA orders    AUTHORIZATION orders_svc;
CREATE SCHEMA inventory AUTHORIZATION inventory_svc;
CREATE SCHEMA payments  AUTHORIZATION payments_svc;

ALTER ROLE auth_svc      SET search_path = auth;
ALTER ROLE orders_svc    SET search_path = orders;
ALTER ROLE inventory_svc SET search_path = inventory;
ALTER ROLE payments_svc  SET search_path = payments;

-- analytics_reader: read only on business schemas (never auth), used only by the Spark batch
-- extraction to the lake (ADR-003). Default privileges cover the tables the services create later.
GRANT USAGE ON SCHEMA orders, inventory, payments TO analytics_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE orders_svc    IN SCHEMA orders    GRANT SELECT ON TABLES TO analytics_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE inventory_svc IN SCHEMA inventory GRANT SELECT ON TABLES TO analytics_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE payments_svc  IN SCHEMA payments  GRANT SELECT ON TABLES TO analytics_reader;

-- Isolation check: connect as orders_svc and run SELECT * FROM inventory.stock; -> permission denied.
