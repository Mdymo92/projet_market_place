from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    # chaque table de ce service vit dans le schéma "inventory" (un schéma et un rôle par service)
    metadata = MetaData(schema="inventory")
