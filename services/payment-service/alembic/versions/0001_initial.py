"""schéma payments : paiements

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
        CREATE TABLE payments.payments (
            id               serial PRIMARY KEY,
            order_id         bigint NOT NULL,
            amount_cents     integer NOT NULL CHECK (amount_cents >= 0),
            status           text NOT NULL CHECK (status IN ('succeeded', 'failed', 'refunded')),
            failure_reason   text,
            idempotency_key  text NOT NULL UNIQUE,
            created_at       timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX payments_order_idx ON payments.payments (order_id);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE payments.payments")
