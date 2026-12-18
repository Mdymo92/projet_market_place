def test_no_token_is_401(client):
    assert client.get("/v1/warehouses").status_code == 401


def test_catalog_manager_cannot_read_stock(client, token):
    assert client.get("/v1/warehouses", headers=token("catalog_manager")).status_code == 403


def test_analyst_cannot_change_stock(client, token):
    r = client.put("/v1/inventory/1", json={"warehouse_id": 1, "quantity": 5}, headers=token("analyst"))
    assert r.status_code == 403


def test_only_saga_roles_can_reserve(client, token):
    body = {"order_id": 1, "items": [{"product_id": 1, "quantity": 1}]}
    r = client.post("/v1/inventory/reservations", json=body, headers=token("logistics") | {"Idempotency-Key": "k-1"})
    assert r.status_code == 403


def test_catalog_manager_cannot_remove_stock_lines(client, token):
    assert client.delete("/v1/inventory/1", headers=token("catalog_manager")).status_code == 403
