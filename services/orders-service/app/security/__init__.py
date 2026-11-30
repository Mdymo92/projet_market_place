"""JWT and roles (volet 3). Kong refuses a missing or expired token (401); each route checks the role (403)."""

from app.security.dependencies import current_principal, require
from app.security.jwt import Principal, create_access_token, decode_token

__all__ = ["Principal", "create_access_token", "current_principal", "decode_token", "require"]
