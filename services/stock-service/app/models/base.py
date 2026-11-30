from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    # every table of this service lives in the "inventory" schema (one schema and one role per service)
    metadata = MetaData(schema="inventory")
