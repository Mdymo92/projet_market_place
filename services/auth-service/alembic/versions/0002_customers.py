"""rôle customer et nom du client (note de l'enseignant : les clients de la boutique se connectent pour commander)

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE auth.users ADD COLUMN name text")
    op.execute(
        """
        INSERT INTO auth.roles (name, description)
        VALUES ('customer', 'Shop customer: reads the catalog, places and reads their own orders')
        ON CONFLICT (name) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM auth.roles WHERE name = 'customer'")
    op.execute("ALTER TABLE auth.users DROP COLUMN name")
