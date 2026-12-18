"""Routes REST /v1/payments (contrat : contracts/openapi/payment.yaml)."""

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy.orm import Session

from app.core.database import get_session
from app.repositories.payment_repository import PaymentRepository
from app.schemas.payment import PaymentCreate, PaymentOut
from app.security import Principal, require
from app.services.payment_service import PaymentService

router = APIRouter(prefix="/v1/payments", tags=["payments"])


def get_payment_service(session: Session = Depends(get_session)) -> PaymentService:
    return PaymentService(PaymentRepository(session))


@router.post("", status_code=201, response_model=PaymentOut)
def pay(
    body: PaymentCreate,
    response: Response,
    _: Principal = Depends(require("payments:create")),
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=80),
    service: PaymentService = Depends(get_payment_service),
):
    payment, created = service.pay(body, idempotency_key)
    if not created:
        response.status_code = 200  # même clé à nouveau : le même paiement, jamais débité deux fois
    return payment


@router.get("", response_model=list[PaymentOut])
def list_payments(
    order_id: int,
    _: Principal = Depends(require("payments:read")),
    service: PaymentService = Depends(get_payment_service),
):
    return service.payments_of(order_id)
