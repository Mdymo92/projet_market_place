"""Paiement : enregistré même refusé, idempotent sur la clé, un événement par nouveau paiement, contrat respecté."""

import json
from pathlib import Path

import jsonschema

from app.schemas.payment import PaymentCreate
from app.services.payment_service import PaymentService

CONTRACT = json.loads((Path(__file__).resolve().parents[3] / "contracts/events/payment.json").read_text())


class FakeRepository:
    def __init__(self):
        self.payments, self.events = [], []

    def by_idempotency_key(self, key):
        return next((p for p in self.payments if p.idempotency_key == key), None)

    def of_order(self, order_id):
        return [p for p in self.payments if p.order_id == order_id]

    def add(self, payment, event_for):
        from datetime import UTC, datetime

        payment.id, payment.created_at = len(self.payments) + 1, datetime.now(UTC)
        self.payments.append(payment)
        self.events.append(event_for(payment))
        return payment


def test_refused_payment_is_stored_with_its_reason():
    repo = FakeRepository()
    out, created = PaymentService(repo).pay(PaymentCreate(order_id=5, amount_cents=25_000), "order-5:pay")
    assert created and (out.status, out.failure_reason) == ("failed", "amount_above_limit")
    assert repo.events[0]["event_type"] == "payment_failed"


def test_same_key_never_charges_twice():
    repo = FakeRepository()
    service = PaymentService(repo)
    first, _ = service.pay(PaymentCreate(order_id=6, amount_cents=4999), "order-6:pay")
    again, created = service.pay(PaymentCreate(order_id=6, amount_cents=4999), "order-6:pay")
    assert not created and again.id == first.id
    assert len(repo.payments) == 1 and len(repo.events) == 1
    assert [p.id for p in service.payments_of(6)] == [first.id]


def test_payment_events_follow_the_contract():
    repo = FakeRepository()
    service = PaymentService(repo)
    service.pay(PaymentCreate(order_id=7, amount_cents=4999), "order-7:pay")
    service.pay(PaymentCreate(order_id=8, amount_cents=30_000), "order-8:pay")
    assert [e["event_type"] for e in repo.events] == ["payment_succeeded", "payment_failed"]
    for event in repo.events:
        jsonschema.validate(event, CONTRACT)
