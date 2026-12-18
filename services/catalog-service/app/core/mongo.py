"""Connexion MongoDB (collection catalog, rôle catalog_svc : readWrite sur la base market seulement)."""

from functools import lru_cache

from pymongo import MongoClient
from pymongo.database import Database

from app.core.config import get_settings


@lru_cache
def get_database() -> Database:
    s = get_settings()
    return MongoClient(s.mongo_url, serverSelectionTimeoutMS=2000)[s.mongo_database]
