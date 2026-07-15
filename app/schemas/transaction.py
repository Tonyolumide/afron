"""Transaction schemas (scaffold)."""

from decimal import Decimal

from app.core.enums import EntityStatus
from app.schemas.common import ORMModel, StatusSchema, TimestampSchema


class TransactionRead(TimestampSchema, StatusSchema):
    id: str
    agent_id: str
    provider_id: str
    idempotency_key: str
    amount: Decimal
    currency: str
    network: str | None
    x402_payment_ref: str | None
    status: EntityStatus


class TransactionCreate(ORMModel):
    provider_id: str
    idempotency_key: str
    amount: Decimal
    currency: str = "USDC"
    network: str | None = None
    metadata_json: str | None = None
