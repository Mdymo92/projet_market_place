"""Les comptes de test créés au démarrage du conteneur : idempotent, et un mot de passe manquant fait sauter
l'utilisateur."""

import app.seed_users as seed


class FakeUsers:
    def __init__(self, existing=()):
        self.emails = set(existing)
        self.created = []

    def by_email(self, email):
        return email in self.emails

    def create(self, email, password_hash, roles, name):
        self.emails.add(email)
        self.created.append(email)


class FakeAccounts:
    def __init__(self):
        self.names = []

    def upsert(self, name, key_hash):
        self.names.append(name)


class FakeSession:
    committed = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def commit(self):
        self.committed = True


def run(monkeypatch, users, env):
    for _, var, _, _ in seed.USERS:
        monkeypatch.delenv(var, raising=False)
    for var in ("ORDERS_SERVICE_API_KEY", "CATALOG_SERVICE_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    session, accounts = FakeSession(), FakeAccounts()
    monkeypatch.setattr(seed, "get_sessionmaker", lambda: lambda: session)
    monkeypatch.setattr(seed, "UserRepository", lambda s: users)
    monkeypatch.setattr(seed, "ServiceAccountRepository", lambda s: accounts)
    monkeypatch.setattr(seed, "hash_password", lambda p: "hash:" + p)
    seed.main()
    return session, accounts


ALL_PASSWORDS = {var: "pw-" + var for _, var, _, _ in seed.USERS}


def test_creates_every_missing_user(monkeypatch):
    users = FakeUsers()
    session, _ = run(monkeypatch, users, ALL_PASSWORDS)
    assert users.created == [email for email, _, _, _ in seed.USERS]
    assert session.committed


def test_second_run_creates_nothing(monkeypatch):
    users = FakeUsers(existing=[email for email, _, _, _ in seed.USERS])
    run(monkeypatch, users, ALL_PASSWORDS)
    assert users.created == []


def test_missing_password_skips_the_user_without_failing(monkeypatch):
    env = dict(ALL_PASSWORDS)
    del env["SEED_ADMIN_PASSWORD"]
    users = FakeUsers()
    session, _ = run(monkeypatch, users, env)
    assert "admin@market.local" not in users.created
    assert "client36@example.com" in users.created
    assert session.committed
