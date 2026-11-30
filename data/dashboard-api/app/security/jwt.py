"""Create (auth service) and check (every service) the JWT.

Claims: sub (user id, never the email: a JWT can be read), roles, iss (matched by Kong), iat, exp (15 min).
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
    # the raw token, to call another service on behalf of the caller (never logged: repr=False)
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
