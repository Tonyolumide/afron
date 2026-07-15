"""Pydantic schemas for compliance admin API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.core.enums import ComplianceState
from app.schemas.common import ORMModel


class ComplianceCheckRead(ORMModel):
    id: str
    transaction_id: str | None = None
    provider_id: str | None = None
    agent_id: str | None = None
    check_type: str
    compliance_state: str
    decision: str | None = None
    policy_version: str | None = None
    screening_provider: str | None = None
    provider_ref: str | None = None
    reasons: str | None = None
    risk_score: int | None = None
    blocks_settlement: bool
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    review_notes: str | None = None
    status: str
    created_at: datetime
    updated_at: datetime


class ProviderOnboardRequest(BaseModel):
    legal_name: str | None = None
    business_registration_ref: str | None = None
    jurisdiction: str = "NG"
    # Optional: create provider if only registration fields supplied via admin
    name: str | None = None
    slug: str | None = None
    description: str | None = None


class ProviderOnboardResponse(BaseModel):
    provider_id: str
    check: ComplianceCheckRead
    compliance_state: str
    message: str


class PatternCheckRequest(BaseModel):
    agent_id: str
    provider_id: str | None = None
    transaction_id: str | None = None


class AdminDecisionRequest(BaseModel):
    notes: str = Field(..., min_length=3, description="Required rational for audit")
    # clear | block | manual_review
    action: str = Field(..., pattern="^(clear|block|manual_review)$")


class ReviewQueueResponse(BaseModel):
    items: list[ComplianceCheckRead]
    count: int
    policy_version: str
    state_machine: dict[str, list[str]]
    why: dict[str, str]


class SettlementGateResponse(BaseModel):
    allowed: bool
    reasons: list[str]
    provider_state: str | None = None
    agent_active: bool | None = None
    policy_version: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class CompliancePolicyInfo(BaseModel):
    """Public-ish explanation for dashboard / counsel."""

    policy_version: str
    states: list[str]
    check_types: dict[str, str]
    legal_hold: str
    auto_block_threshold: int
    flag_threshold: int
