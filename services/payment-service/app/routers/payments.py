"""REST endpoints /v1/payments (contract: contracts/openapi/payment.yaml)."""

from fastapi import APIRouter, Depends, Header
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
    _: Principal = Depends(require("payments:create")),
    idempotency_key: str = Header(alias="Idempotency-Key"),
    service: PaymentService = Depends(get_payment_service),
):
    return service.pay(body, idempotency_key)


@router.get("", response_model=list[PaymentOut])
def list_payments(
    order_id: int,
    _: Principal = Depends(require("payments:read")),
    service: PaymentService = Depends(get_payment_service),
):
    return service.payments_of(order_id)
