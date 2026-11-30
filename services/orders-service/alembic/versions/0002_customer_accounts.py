"""link a shop customer to their account in the auth service (customers.user_id = auth user id)

No foreign key: auth.users is another service's schema. The orders service fills user_id the first time
a customer calls it (GET /v1/auth/me with the customer's token, then match on email or create the row).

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
