"""Dépendances FastAPI. Utilisation dans un router :

    @router.get("/v1/orders")
    def list_orders(_: Principal = Depends(require("orders:read"))): ...

- pas de token, mauvaise signature, token expiré -> 401
- token valide mais rôle non autorisé pour l'action -> 403
Chaque refus est loggé avec qui, quoi et quand.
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
    """L'appelant doit avoir un rôle autorisé pour au moins une des `actions` dans la matrice des droits.

    Plusieurs actions, par exemple require("orders:read", "orders:read_own") : la route restreint alors le résultat
    pour la plus faible (un client n'obtient que ses propres commandes).
    """
    for action in actions:
        if action not in MATRIX:
            raise ValueError(f"unknown action {action!r}, add it to app/security/rbac.py")

    def checker(request: Request, principal: Principal = Depends(current_principal)) -> Principal:
        if not any(allowed(action, principal.roles) for action in actions):
            raise _refuse(request, 403, f"role not allowed for {' or '.join(actions)}", principal.subject)
        return principal

    return checker
