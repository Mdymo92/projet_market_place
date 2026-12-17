"""Crée (service auth) et vérifie (chaque service) le JWT.

Claims : sub (id de l'utilisateur, jamais l'email : un JWT peut être lu), roles, iss (vérifié par Kong), iat, exp
(15 min).
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import get_settings
from app.security.rbac import allowed


@dataclass(frozen=True)
class Principal:
    subject: str
    roles: tuple[str, ...]
    # le token brut, pour appeler un autre service au nom de l'appelant (jamais loggé : repr=False)
    token: str = field(default="", repr=False, compare=False)

    def can(self, action: str) -> bool:
        return allowed(action, self.roles)


def create_access_token(subject: str, roles: list[str], ttl_minutes: int | None = None) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    claims = {
        "sub": subject,
        "roles": roles,
        "iss": s.jwt_issuer,
        "iat": now,
        "exp": now + timedelta(minutes=ttl_minutes if ttl_minutes is not None else s.jwt_ttl_minutes),
    }
    return jwt.encode(claims, s.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> Principal:
    s = get_settings()
    claims = jwt.decode(
        token,
        s.jwt_secret,
        algorithms=["HS256"],
        issuer=s.jwt_issuer,
        options={"require": ["exp", "sub", "iss"]},
    )
    return Principal(subject=str(claims["sub"]), roles=tuple(claims.get("roles", [])), token=token)
