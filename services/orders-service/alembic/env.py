"""Alembic runs with this service's own role: it can only create tables in its own schema."""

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
            version_table_schema=SCHEMA,  # alembic_version lives in our schema, not in public
            include_schemas=True,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
