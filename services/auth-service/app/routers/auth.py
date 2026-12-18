"""/v1/auth : login, refresh, tokens de service, utilisateur courant (contrat : contracts/openapi/auth.yaml)."""

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.core.database import get_session
from app.schemas.auth import LoginRequest, RefreshRequest, RegisterRequest, TokenPair, TokenRequest, UserOut
from app.security import Principal, current_principal
from app.services.auth_service import AuthService

router = APIRouter(prefix="/v1/auth", tags=["auth"])


def get_auth_service(session: Session = Depends(get_session)) -> AuthService:
    return AuthService(session)


@router.post("/login", response_model=TokenPair, response_model_exclude_none=True)
def login(body: LoginRequest, service: AuthService = Depends(get_auth_service)):
    return service.login(body.email, body.password)


@router.post("/register", status_code=201, response_model=TokenPair, response_model_exclude_none=True)
def register(body: RegisterRequest, service: AuthService = Depends(get_auth_service)):
    return service.register(body.email, body.password, body.name)


@router.post("/refresh", response_model=TokenPair, response_model_exclude_none=True)
def refresh(body: RefreshRequest, service: AuthService = Depends(get_auth_service)):
    return service.refresh(body.refresh_token)


@router.post("/token", response_model=TokenPair, response_model_exclude_none=True)
def service_token(
    body: TokenRequest,
    x_api_key: str = Header(alias="X-API-Key"),
    service: AuthService = Depends(get_auth_service),
):
    return service.service_token(body.client_id, x_api_key)


@router.get("/me", response_model=UserOut)
def me(principal: Principal = Depends(current_principal), service: AuthService = Depends(get_auth_service)):
    return service.me(principal)
