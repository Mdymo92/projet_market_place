"""Accès au schéma auth seulement (rôle auth_svc)."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RefreshToken, Role, ServiceAccount, User


class UserRepository:
    def __init__(self, session: Session):
        self.session = session

    def by_email(self, email: str) -> User | None:
        return self.session.scalars(select(User).where(User.email == email)).first()

    def by_id(self, user_id: int) -> User | None:
        return self.session.get(User, user_id)

    def all(self) -> list[User]:
        return list(self.session.scalars(select(User).order_by(User.id)))

    def roles_named(self, names: list[str]) -> list[Role]:
        return list(self.session.scalars(select(Role).where(Role.name.in_(names))))

    def create(self, email: str, password_hash: str, role_names: list[str], name: str | None = None) -> User:
        user = User(email=email, name=name, password_hash=password_hash, roles=self.roles_named(role_names))
        self.session.add(user)
        self.session.flush()
        return user

    def delete(self, user: User) -> None:
        self.session.delete(user)
        self.session.flush()


class TokenRepository:
    def __init__(self, session: Session):
        self.session = session

    def store(self, user_id: int, token_hash: str, expires_at: datetime) -> None:
        self.session.add(RefreshToken(user_id=user_id, token_hash=token_hash, expires_at=expires_at))

    def consume(self, token_hash: str) -> int | None:
        """Usage unique : révoque le token et renvoie l'id de son utilisateur, ou None s'il est inconnu, déjà utilisé
        ou expiré."""
        token = self.session.scalars(
            select(RefreshToken)
            .where(
                RefreshToken.token_hash == token_hash,
                ~RefreshToken.revoked,
                RefreshToken.expires_at > datetime.now(UTC),
            )
            .with_for_update()
        ).first()
        if token is None:
            return None
        token.revoked = True
        return token.user_id


class ServiceAccountRepository:
    def __init__(self, session: Session):
        self.session = session

    def by_name(self, name: str) -> ServiceAccount | None:
        return self.session.scalars(select(ServiceAccount).where(ServiceAccount.name == name)).first()

    def upsert(self, name: str, api_key_hash: str) -> None:
        account = self.by_name(name)
        if account:
            account.api_key_hash = api_key_hash
            return
        role = self.session.scalars(select(Role).where(Role.name == "service_account")).one()
        self.session.add(ServiceAccount(name=name, api_key_hash=api_key_hash, role_id=role.id))
