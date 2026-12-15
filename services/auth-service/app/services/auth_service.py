"""Business logic of the auth service: tokens, users, roles."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.exceptions import Conflict, NotFound, Unauthorized
from app.repositories.user_repository import ServiceAccountRepository, TokenRepository, UserRepository
from app.schemas.auth import TokenPair, UserCreate, UserOut
from app.security import Principal, create_access_token
from app.security.passwords import hash_password, verify_password


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def to_out(user) -> UserOut:
    return UserOut(id=user.id, email=user.email, name=user.name, roles=user.role_names)


class AuthService:
    def __init__(self, session: Session):
        self.session = session
        self.users = UserRepository(session)
        self.tokens = TokenRepository(session)
        self.accounts = ServiceAccountRepository(session)

    def _issue_pair(self, user) -> TokenPair:
        s = get_settings()
        refresh = secrets.token_urlsafe(48)
        self.tokens.store(user.id, sha256(refresh), datetime.now(UTC) + timedelta(days=s.refresh_ttl_days))
        self.session.commit()
        # sub = user id: the email is not put in the token (a JWT can be read)
        access = create_access_token(str(user.id), user.role_names)
        return TokenPair(access_token=access, refresh_token=refresh, expires_in=s.jwt_ttl_minutes * 60)

    def login(self, email: str, password: str) -> TokenPair:
        user = self.users.by_email(email)
        # same answer whether the email or the password is wrong
        if not user or not user.is_active or not verify_password(password, user.password_hash):
            raise Unauthorized("invalid credentials")
        return self._issue_pair(user)

    def register(self, email: str, password: str, name: str) -> TokenPair:
        """Customer sign-up: always role customer (staff accounts are created by an admin)."""
        if self.users.by_email(email):
            raise Conflict("email already used")
        user = self.users.create(email, hash_password(password), ["customer"], name=name)
        return self._issue_pair(user)  # commits the user and the refresh token together

    def refresh(self, refresh_token: str) -> TokenPair:
        user_id = self.tokens.consume(sha256(refresh_token))
        if user_id is None:
            self.session.rollback()
            raise Unauthorized("invalid or expired refresh token")
        return self._issue_pair(self.users.by_id(user_id))

    def service_token(self, client_id: str, api_key: str) -> TokenPair:
        account = self.accounts.by_name(client_id)
        if not account or not secrets.compare_digest(account.api_key_hash, sha256(api_key)):
            raise Unauthorized("invalid service credentials")
        s = get_settings()
        token = create_access_token(f"svc:{client_id}", [account.role.name])
        return TokenPair(access_token=token, expires_in=s.jwt_ttl_minutes * 60)

    def me(self, principal: Principal) -> UserOut:
        if principal.subject.startswith("svc:"):
            return UserOut(id=None, email=None, roles=list(principal.roles))
        user = self.users.by_id(int(principal.subject))
        if not user:
            raise Unauthorized("unknown user")
        return to_out(user)

    def list_users(self) -> list[UserOut]:
        return [to_out(u) for u in self.users.all()]

    def create_user(self, body: UserCreate) -> UserOut:
        if self.users.by_email(body.email):
            raise Conflict("email already used")
        user = self.users.create(body.email, hash_password(body.password), body.roles)
        self.session.commit()
        return to_out(user)

    def delete_user(self, user_id: int, by_subject: str) -> None:
        """Roles and refresh tokens go with it (ON DELETE CASCADE). An admin cannot remove their own account."""
        if str(user_id) == by_subject:
            raise Conflict("you cannot delete your own account")
        user = self.users.by_id(user_id)
        if not user:
            raise NotFound(f"user {user_id} not found")
        self.users.delete(user)
        self.session.commit()

    def assign_roles(self, user_id: int, roles: list[str]) -> UserOut:
        user = self.users.by_id(user_id)
        if not user:
            raise NotFound("unknown user")
        user.roles = self.users.roles_named(roles)
        self.session.commit()
        return to_out(user)
