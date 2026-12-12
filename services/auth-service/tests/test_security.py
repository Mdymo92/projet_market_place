from app.security.passwords import hash_password, verify_password


def test_admin_routes_need_a_token(client):
    assert client.get("/v1/admin/users").status_code == 401


def test_admin_routes_refuse_other_roles(client, token):
    assert client.get("/v1/admin/users", headers=token("analyst")).status_code == 403
    r = client.post("/v1/admin/roles", json={"user_id": 1, "roles": ["admin"]}, headers=token("catalog_manager"))
    assert r.status_code == 403


def test_passwords_are_hashed():
    hashed = hash_password("a-long-password")
    assert hashed != "a-long-password" and hashed.startswith("$2")
    assert verify_password("a-long-password", hashed)
    assert not verify_password("wrong-password", hashed)


def test_token_carries_the_id_not_the_email():
    import jwt

    from app.security import create_access_token

    claims = jwt.decode(create_access_token("42", ["analyst"]), options={"verify_signature": False})
    assert claims["sub"] == "42" and "@" not in str(claims)
