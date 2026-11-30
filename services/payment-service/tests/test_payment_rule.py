from app.services.payment_service import decide


def test_payment_limit_is_200_eur():
    assert decide(20_000) == ("succeeded", None)
    assert decide(20_001) == ("failed", "amount_above_limit")
    assert decide(0) == ("succeeded", None)


def test_only_the_orders_service_can_pay(client, token):
    body = {"order_id": 1, "amount_cents": 100}
    r = client.post("/v1/payments", json=body, headers=token("admin") | {"Idempotency-Key": "k-1"})
    assert r.status_code == 403
