"""inventory schema: warehouses, stock per product and warehouse, reservations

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
        CREATE TABLE inventory.warehouses (
            id              serial PRIMARY KEY,
            name            text NOT NULL UNIQUE,
            capacity_units  integer NOT NULL CHECK (capacity_units > 0)
        );

        CREATE TABLE inventory.stock (
            product_id    integer NOT NULL,
            warehouse_id  integer NOT NULL REFERENCES inventory.warehouses(id),
            quantity      integer NOT NULL CONSTRAINT stock_quantity_check CHECK (quantity >= 0),
            updated_at    timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (product_id, warehouse_id)
        );
        CREATE INDEX stock_warehouse_idx ON inventory.stock (warehouse_id);

        CREATE TABLE inventory.reservations (
            id               bigserial PRIMARY KEY,
            order_id         bigint NOT NULL,
            product_id       integer NOT NULL,
            warehouse_id     integer NOT NULL REFERENCES inventory.warehouses(id),
            quantity         integer NOT NULL CHECK (quantity > 0),
            status           text NOT NULL DEFAULT 'reserved' CHECK (status IN ('reserved', 'committed', 'released')),
            idempotency_key  text NOT NULL UNIQUE,
            created_at       timestamptz NOT NULL DEFAULT now(),
            updated_at       timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX reservations_order_idx ON inventory.reservations (order_id);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE inventory.reservations, inventory.stock, inventory.warehouses")
