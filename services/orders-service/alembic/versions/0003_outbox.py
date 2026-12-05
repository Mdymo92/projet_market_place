"""outbox: order events written in the same transaction as the order, published to Kafka by a relay

See app/core/events.py. Also an index to find the orders whose Saga stopped half way (status pending).

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE orders.outbox (
            id            bigserial PRIMARY KEY,
            event_id      uuid NOT NULL UNIQUE,
            topic         text NOT NULL,
            key           text NOT NULL,
            value         jsonb NOT NULL,
            created_at    timestamptz NOT NULL DEFAULT now(),
            published_at  timestamptz
        );
        -- the relay only reads the rows not yet published: a small partial index stays small
        CREATE INDEX outbox_pending_idx ON orders.outbox (id) WHERE published_at IS NULL;
        CREATE INDEX orders_pending_idx ON orders.orders (created_at) WHERE status = 'pending';
        CREATE INDEX saga_log_order_idx ON orders.saga_log (order_id);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE orders.outbox; DROP INDEX orders.orders_pending_idx; DROP INDEX orders.saga_log_order_idx")
