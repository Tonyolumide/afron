"""Schemas for NGN bridge admin/ops API."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class NgnPayoutSourceRead(ORMModel):
    id: str
    transaction_id: str
    usdc_amount: Decimal
    onchain_tx_hash: str | None = None


class NgnPayoutRead(ORMModel):
    id: str
    provider_id: str
    payout_state: str
    usdc_amount: Decimal
    ngn_amount: Decimal | None = None
    exchange_rate: Decimal | None = None
    rate_timestamp: datetime | None = None
    rate_source: str | None = None
    off_ramp_provider: str | None = None
    off_ramp_ref: str | None = None
    destination_ref: str | None = None
    retry_count: int
    max_retries: int
    last_error: str | None = None
    initiated_at: datetime | None = None
    completed_at: datetime | None = None
    next_retry_at: datetime | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    sources: list[NgnPayoutSourceRead] = Field(default_factory=list)


class ProviderSettlementPreferenceUpdate(BaseModel):
    settlement_preference: str = Field(
        ...,
        pattern="^(hold_usdc|auto_convert_ngn)$",
    )
    ngn_destination_ref: str | None = None
    ngn_account_name: str | None = None


class ReconciliationReportResponse(BaseModel):
    generated_at: str
    period_start: str
    period_end: str
    total_usdc_settled: str
    total_ngn_paid_out: str
    completed_payout_count: int
    pending_payout_count: int
    failed_retry_count: int
    held_usdc_count: int
    exchange_rates_used: list[dict[str, Any]]
    pending_items: list[dict[str, Any]]
    failed_items: list[dict[str, Any]]
    lines: list[dict[str, Any]]
    notes: list[str]


class BridgePolicyInfo(BaseModel):
    states: list[str]
    preferences: list[str]
    legal_hold: str
    mock_fx_rate: float
    max_retries: int
