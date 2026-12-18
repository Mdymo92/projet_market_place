"""outbox pour les événements de stock ; une Idempotency-Key par demande de réservation, pas par ligne

Une demande peut réserver plusieurs lignes (plusieurs produits, ou un produit réparti sur deux entrepôts) : chaque
ligne garde la clé de la demande, donc la clé est indexée au lieu d'être unique. Le service stock vérifie la clé
après avoir verrouillé les lignes de stock, ce qui fait que deux demandes identiques s'attendent l'une l'autre.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE inventory.outbox (
            id            bigserial PRIMARY KEY,
            event_id      uuid NOT NULL UNIQUE,
            topic         text NOT NULL,
            key           text NOT NULL,
            value         jsonb NOT NULL,
            created_at    timestamptz NOT NULL DEFAULT now(),
            published_at  timestamptz
        );
        -- the relay only reads the rows not yet published: a small partial index stays small
        CREATE INDEX outbox_pending_idx ON inventory.outbox (id) WHERE published_at IS NULL;
        ALTER TABLE inventory.reservations DROP CONSTRAINT reservations_idempotency_key_key;
        CREATE INDEX reservations_key_idx ON inventory.reservations (idempotency_key);
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TABLE inventory.outbox; DROP INDEX inventory.reservations_key_idx; "
        "ALTER TABLE inventory.reservations ADD CONSTRAINT reservations_idempotency_key_key UNIQUE (idempotency_key)"
    )
