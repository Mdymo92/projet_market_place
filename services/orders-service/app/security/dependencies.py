"""FastAPI dependencies. Usage in a router:

    @router.get("/v1/orders")
    def list_orders(_: Principal = Depends(require("orders:read"))): ...

- no token, bad signature, expired token -> 401
- valid token but role not allowed for the action -> 403
Every refusal is logged with who, what and when.
"""

import logging

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.security.jwt import Principal, decode_token
from app.security.rbac import MATRIX, allowed

log = logging.getLogger("security")
_bearer = HTTPBearer(auto_error=False)


def _refuse(request: Request, code: int, detail: str, subject: str | None = None) -> HTTPException:
    log.warning(
        "access refused",
        extra={"status_code": code, "subject": subject, "action": f"{request.method} {request.url.path}"},
    )
    headers = {"WWW-Authenticate": "Bearer"} if code == status.HTTP_401_UNAUTHORIZED else None
    return HTTPException(status_code=code, detail=detail, headers=headers)


def current_principal(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Principal:
    if creds is None:
        raise _refuse(request, 401, "missing bearer token")
    try:
        return decode_token(creds.credentials)
    except jwt.ExpiredSignatureError:
        raise _refuse(request, 401, "token expired") from None
    except jwt.PyJWTError:
        raise _refuse(request, 401, "invalid token") from None


def require(*actions: str):
    """The caller must hold a role allowed for at least one of `actions` in the rights matrix.

    Several actions, e.g. require("orders:read", "orders:read_own"): the route then narrows the result
    for the weaker one (a customer only gets their own orders).
    """
    for action in actions:
        if action not in MATRIX:
            raise ValueError(f"unknown action {action!r}, add it to app/security/rbac.py")

    def checker(request: Request, principal: Principal = Depends(current_principal)) -> Principal:
        if not any(allowed(action, principal.roles) for action in actions):
            raise _refuse(request, 403, f"role not allowed for {' or '.join(actions)}", principal.subject)
        return principal

    return checker
