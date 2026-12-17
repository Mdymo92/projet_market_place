"""Alembic tourne avec le rôle propre à ce service : il ne peut créer des tables que dans son propre schéma."""

from alembic import context
from sqlalchemy import create_engine

from app.core.config import get_settings
from app.models import Base

SCHEMA = Base.metadata.schema


def run_migrations() -> None:
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            version_table_schema=SCHEMA,  # alembic_version vit dans notre schéma, pas dans public
            include_schemas=True,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
