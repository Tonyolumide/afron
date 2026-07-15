"""Public endpoints for landing page and lead capture (no auth)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import case, func, select

from app.core.dependencies import DbSessionDep, SettingsDep
from app.core.enums import EntityStatus
from app.core.logging import get_logger, get_request_id
from app.models.audit_log import AuditLog
from app.models.provider import Provider
from app.models.transaction import Transaction

logger = get_logger(__name__)

router = APIRouter(prefix="/public", tags=["public"])


class PlatformStats(BaseModel):
    """Live(ish) platform metrics from real DB aggregates — not marketing mocks."""

    registered_providers: int
    listed_providers: int
    cleared_providers: int
    total_transactions: int
    completed_transactions: int
    total_settled_usdc: str
    average_settlement_ms: int | None
    average_settlement_seconds: float | None
    as_of: str
    note: str = (
        "Aggregated from production database tables. Early numbers may be small; "
        "they are real, not fabricated demo metrics."
    )


class LeadRequest(BaseModel):
    funnel: str = Field(..., pattern="^(provider|fintech)$")
    email: EmailStr
    name: str = Field(..., min_length=1, max_length=255)
    company: str | None = Field(default=None, max_length=255)
    message: str | None = Field(default=None, max_length=2000)
    # Provider-specific
    service_category: str | None = None
    # Fintech-specific
    integration_interest: str | None = None


class LeadResponse(BaseModel):
    ok: bool
    reference: str
    message: str


@router.get("/stats", response_model=PlatformStats)
async def platform_stats(db: DbSessionDep) -> PlatformStats:
    """Landing-page stats from real Provider + Transaction rows."""
    providers_total = int(
        (await db.execute(select(func.count()).select_from(Provider))).scalar_one() or 0
    )
    listed = int(
        (
            await db.execute(
                select(func.count()).select_from(Provider).where(Provider.is_listed.is_(True))
            )
        ).scalar_one()
        or 0
    )
    cleared = int(
        (
            await db.execute(
                select(func.count())
                .select_from(Provider)
                .where(Provider.compliance_state == "cleared")
            )
        ).scalar_one()
        or 0
    )

    tx_stats = (
        await db.execute(
            select(
                func.count().label("total"),
                func.sum(
                    case((Transaction.status == EntityStatus.COMPLETED, 1), else_=0)
                ).label("completed"),
                func.coalesce(
                    func.sum(
                        case(
                            (Transaction.status == EntityStatus.COMPLETED, Transaction.amount),
                            else_=0,
                        )
                    ),
                    0,
                ).label("volume"),
            )
        )
    ).one()

    total_tx = int(tx_stats.total or 0)
    completed_tx = int(tx_stats.completed or 0)
    volume = Decimal(str(tx_stats.volume or 0))

    # Average settlement latency from request_at → confirmed_at (completed only)
    lat_rows = (
        await db.execute(
            select(Transaction.request_at, Transaction.confirmed_at).where(
                Transaction.status == EntityStatus.COMPLETED,
                Transaction.request_at.is_not(None),
                Transaction.confirmed_at.is_not(None),
            )
        )
    ).all()
    samples: list[float] = []
    for req_at, conf_at in lat_rows:
        if req_at is None or conf_at is None:
            continue
        if req_at.tzinfo is None:
            req_at = req_at.replace(tzinfo=UTC)
        if conf_at.tzinfo is None:
            conf_at = conf_at.replace(tzinfo=UTC)
        ms = (conf_at - req_at).total_seconds() * 1000.0
        if ms >= 0:
            samples.append(ms)
    avg_ms = int(round(sum(samples) / len(samples))) if samples else None

    return PlatformStats(
        registered_providers=providers_total,
        listed_providers=listed,
        cleared_providers=cleared,
        total_transactions=total_tx,
        completed_transactions=completed_tx,
        total_settled_usdc=str(volume),
        average_settlement_ms=avg_ms,
        average_settlement_seconds=(round(avg_ms / 1000.0, 3) if avg_ms is not None else None),
        as_of=datetime.now(UTC).isoformat(),
    )


@router.post("/leads", response_model=LeadResponse, status_code=status.HTTP_201_CREATED)
async def capture_lead(
    body: LeadRequest,
    db: DbSessionDep,
    settings: SettingsDep,
) -> LeadResponse:
    """Capture provider vs fintech interest from landing CTAs (audit-backed)."""
    ref = f"lead-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}-{body.funnel}"
    payload: dict[str, Any] = {
        "funnel": body.funnel,
        "email": str(body.email).lower(),
        "name": body.name,
        "company": body.company,
        "message": body.message,
        "service_category": body.service_category,
        "integration_interest": body.integration_interest,
        "reference": ref,
        "app": settings.app_name,
    }
    entry = AuditLog(
        event_type=f"lead.{body.funnel}",
        actor=f"lead:{body.email}",
        subject_type="lead",
        subject_id=ref,
        request_id=get_request_id(),
        transaction_id=None,
        payload=json.dumps(payload),
        status=EntityStatus.COMPLETED,
    )
    db.add(entry)
    await db.flush()
    logger.info("lead_captured", funnel=body.funnel, reference=ref)
    return LeadResponse(
        ok=True,
        reference=ref,
        message=(
            "Thanks — we recorded your interest. Our team will follow up. "
            f"Reference: {ref}"
        ),
    )
