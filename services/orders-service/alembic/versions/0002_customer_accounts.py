"""relier un client de la boutique à son compte dans le service auth (customers.user_id = id utilisateur auth)

Pas de clé étrangère : auth.users est le schéma d'un autre service. Le service commandes remplit user_id la première
fois
qu'un client l'appelle (GET /v1/auth/me avec le token du client, puis correspondance sur l'email ou création de la
ligne).

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE orders.customers ADD COLUMN user_id integer UNIQUE")


def downgrade() -> None:
    op.execute("ALTER TABLE orders.customers DROP COLUMN user_id")
