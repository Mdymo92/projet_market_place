"""Entrées et sorties de l'API, comme dans contracts/openapi/auth.yaml."""

from pydantic import BaseModel, Field

EMAIL = r"^[^@\s]+@[^@\s]+$"


class LoginRequest(BaseModel):
    email: str = Field(pattern=EMAIL)
    password: str = Field(min_length=8)


class RegisterRequest(BaseModel):
    email: str = Field(pattern=EMAIL)
    password: str = Field(min_length=12)
    name: str = Field(min_length=1, max_length=100)


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenRequest(BaseModel):
    client_id: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int


class UserOut(BaseModel):
    id: int | None
    email: str | None
    name: str | None = None
    roles: list[str]


class UserCreate(BaseModel):
    email: str = Field(pattern=EMAIL)
    password: str = Field(min_length=12)
    roles: list[str] = Field(min_length=1)


class RolesAssign(BaseModel):
    user_id: int
    roles: list[str] = Field(min_length=1)
