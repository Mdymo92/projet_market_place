"""/v1/admin : utilisateurs et rôles, admin seulement."""

from fastapi import APIRouter, Depends, Response

from app.routers.auth import get_auth_service
from app.schemas.auth import RolesAssign, UserCreate, UserOut
from app.security import Principal, require
from app.services.auth_service import AuthService

router = APIRouter(prefix="/v1/admin", tags=["admin"])


@router.get("/users", response_model=list[UserOut])
def list_users(_: Principal = Depends(require("users:read")), service: AuthService = Depends(get_auth_service)):
    return service.list_users()


@router.post("/users", status_code=201, response_model=UserOut)
def create_user(
    body: UserCreate,
    _: Principal = Depends(require("users:write")),
    service: AuthService = Depends(get_auth_service),
):
    return service.create_user(body)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(
    user_id: int,
    principal: Principal = Depends(require("users:write")),
    service: AuthService = Depends(get_auth_service),
):
    service.delete_user(user_id, principal.subject)
    return Response(status_code=204)


@router.post("/roles", response_model=UserOut)
def assign_roles(
    body: RolesAssign,
    _: Principal = Depends(require("roles:write")),
    service: AuthService = Depends(get_auth_service),
):
    return service.assign_roles(body.user_id, body.roles)
