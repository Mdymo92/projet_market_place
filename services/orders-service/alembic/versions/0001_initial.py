"""schéma orders : clients, commandes partitionnées par mois, lignes de commande, clés d'idempotence, journal du saga

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

MONTHS = ["2026_09", "2026_10", "2026_11", "2026_12", "2027_01", "2027_02"]


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE orders.customers (
            id     serial PRIMARY KEY,
            name   text NOT NULL,
            email  text NOT NULL UNIQUE
        );

        CREATE SEQUENCE orders.orders_id_seq;
        CREATE TABLE orders.orders (
            id           bigint NOT NULL DEFAULT nextval('orders.orders_id_seq'),
            customer_id  integer NOT NULL REFERENCES orders.customers(id),
            status       text NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending', 'paid', 'preparing', 'payment_failed', 'delivered', 'cancelled')),
            total_cents  integer NOT NULL CHECK (total_cents >= 0),
            created_at   timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (id, created_at)  -- a partitioned table needs the partition key in its primary key
        ) PARTITION BY RANGE (created_at);
        ALTER SEQUENCE orders.orders_id_seq OWNED BY orders.orders.id;
        CREATE TABLE orders.orders_default PARTITION OF orders.orders DEFAULT;
        """
    )
    for month in MONTHS:
        year, mm = int(month[:4]), int(month[5:])
        nxt = f"{year + mm // 12}-{mm % 12 + 1:02d}-01"
        op.execute(
            f"CREATE TABLE orders.orders_{month} PARTITION OF orders.orders "
            f"FOR VALUES FROM ('{year}-{mm:02d}-01') TO ('{nxt}')"
        )
    op.execute(
        """
        CREATE TABLE orders.order_items (
            id                bigserial PRIMARY KEY,
            order_id          bigint NOT NULL,
            order_created_at  timestamptz NOT NULL,
            product_id        integer NOT NULL,
            quantity          integer NOT NULL CHECK (quantity > 0),
            unit_price_cents  integer NOT NULL CHECK (unit_price_cents >= 0),
            FOREIGN KEY (order_id, order_created_at) REFERENCES orders.orders (id, created_at) ON DELETE CASCADE
        );
        CREATE INDEX order_items_order_idx ON orders.order_items (order_id, order_created_at);

        CREATE TABLE orders.idempotency_keys (
            key               text PRIMARY KEY,
            order_id          bigint NOT NULL,
            order_created_at  timestamptz NOT NULL,
            created_at        timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE orders.saga_log (
            id         bigserial PRIMARY KEY,
            order_id   bigint NOT NULL,
            step       text NOT NULL CHECK (step IN ('reserve_stock', 'pay', 'release_stock', 'confirm')),
            outcome    text NOT NULL CHECK (outcome IN ('ok', 'failed', 'compensated')),
            detail     text,
            at         timestamptz NOT NULL DEFAULT now()
        );
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TABLE orders.saga_log, orders.idempotency_keys, orders.order_items, orders.orders, orders.customers"
    )
