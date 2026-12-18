"""JWT et rôles (volet 3). Kong refuse un token absent ou expiré (401) ; chaque route vérifie le rôle (403)."""

from app.security.dependencies import current_principal, require
from app.security.jwt import Principal, create_access_token, decode_token

__all__ = ["Principal", "create_access_token", "current_principal", "decode_token", "require"]
