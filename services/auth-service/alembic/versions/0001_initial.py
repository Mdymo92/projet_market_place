"""schéma auth : users, roles, user_roles, refresh tokens, comptes de service, journal d'accès ; les 5 rôles

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE auth.users (
            id             serial PRIMARY KEY,
            email          text NOT NULL UNIQUE,
            password_hash  text NOT NULL,
            is_active      boolean NOT NULL DEFAULT true,
            created_at     timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE auth.roles (
            id           serial PRIMARY KEY,
            name         text NOT NULL UNIQUE,
            description  text
        );

        CREATE TABLE auth.user_roles (
            user_id  integer NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
            role_id  integer NOT NULL REFERENCES auth.roles(id) ON DELETE RESTRICT,
            PRIMARY KEY (user_id, role_id)
        );

        CREATE TABLE auth.refresh_tokens (
            id          serial PRIMARY KEY,
            user_id     integer NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
            token_hash  text NOT NULL UNIQUE,
            expires_at  timestamptz NOT NULL,
            revoked     boolean NOT NULL DEFAULT false,
            created_at  timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE auth.service_accounts (
            id            serial PRIMARY KEY,
            name          text NOT NULL UNIQUE,
            api_key_hash  text NOT NULL,
            role_id       integer NOT NULL REFERENCES auth.roles(id),
            created_at    timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE auth.access_log (
            id           serial PRIMARY KEY,
            at           timestamptz NOT NULL DEFAULT now(),
            subject      text,
            action       text NOT NULL,
            status_code  smallint NOT NULL CHECK (status_code IN (401, 403))
        );

        INSERT INTO auth.roles (name, description) VALUES
          ('admin',           'Platform owner: read and write everything, manage users'),
          ('catalog_manager', 'Catalog team: create and edit products and prices'),
          ('analyst',         'BI and marketing: read only'),
          ('logistics',       'Logistics team: read orders, update stock and warehouses'),
          ('service_account', 'Technical account used by another service');
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TABLE auth.access_log, auth.service_accounts, auth.refresh_tokens, "
        "auth.user_roles, auth.roles, auth.users"
    )
