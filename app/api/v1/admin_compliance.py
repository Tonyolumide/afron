"""Admin compliance API — JWT (dashboard humans) only.

WHY JWT / NOT AGENT AUTH
------------------------
Compliance review is a human accountability function. Agents authenticate with
API keys + HMAC for machine speed; reviewers use short-lived dashboard JWTs so
access can be revoked, attributed to a person, and audited as operator:* actors.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.core.dependencies import CurrentDashboardUserDep, DbSessionDep, SettingsDep
from app.core.enums import ComplianceState, EntityStatus
from app.core.logging import get_logger
from app.models.provider import Provider
from app.schemas.compliance import (
    AdminDecisionRequest,
    ComplianceCheckRead,
    CompliancePolicyInfo,
    PatternCheckRequest,
    ProviderOnboardRequest,
    ProviderOnboardResponse,
    ReviewQueueResponse,
    SettlementGateResponse,
)
from app.services.compliance.gate import SettlementGate
from app.services.compliance.service import POLICY_DOC, ComplianceService
from app.services.compliance.state_machine import (
    ALLOWED_TRANSITIONS,
    ComplianceStateMachine,
    InvalidComplianceTransition,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/admin/compliance", tags=["admin-compliance"])


def _actor(user: dict) -> str:
    sub = user.get("sub") or user.get("email") or "unknown"
    return f"operator:{sub}"


def _svc(db, settings) -> ComplianceService:
    return ComplianceService(db, settings)


async def _read_check(db, check) -> ComplianceCheckRead:
    """Refresh so server-side timestamp columns are loaded for response."""
    await db.refresh(check)
    return ComplianceCheckRead.model_validate(check)


@router.get("/policy", response_model=CompliancePolicyInfo)
async def get_policy(settings: SettingsDep) -> CompliancePolicyInfo:
    """Plain-language policy summary for dashboard and counsel handoff."""
    return CompliancePolicyInfo(
        policy_version=settings.compliance_policy_version,
        states=[s.value for s in ComplianceState],
        check_types=POLICY_DOC,
        legal_hold=(
            "Real BVN/NIN and sanctions APIs are NOT connected. "
            "Mock providers only until legal review completes. "
            "Do not process real customer funds against this design without counsel sign-off."
        ),
        auto_block_threshold=settings.compliance_pattern_auto_block_threshold,
        flag_threshold=settings.compliance_pattern_flag_threshold,
    )


@router.get("/queue", response_model=ReviewQueueResponse)
async def review_queue(
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    limit: int = 50,
) -> ReviewQueueResponse:
    """List checks needing attention (flagged / manual_review / pending)."""
    svc = _svc(db, settings)
    items = await svc.list_review_queue(limit=limit)
    reads: list[ComplianceCheckRead] = []
    for i in items:
        await db.refresh(i)
        reads.append(ComplianceCheckRead.model_validate(i))
    return ReviewQueueResponse(
        items=reads,
        count=len(reads),
        policy_version=settings.compliance_policy_version,
        state_machine={
            k.value: sorted(s.value for s in v) for k, v in ALLOWED_TRANSITIONS.items()
        },
        why=POLICY_DOC,
    )


@router.get("/checks/{check_id}", response_model=ComplianceCheckRead)
async def get_check(
    check_id: str,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> ComplianceCheckRead:
    svc = _svc(db, settings)
    check = await svc.get_check(check_id)
    if check is None:
        raise HTTPException(status_code=404, detail="Compliance check not found")
    return await _read_check(db, check)


@router.post("/checks/{check_id}/decision", response_model=ComplianceCheckRead)
async def decide_check(
    check_id: str,
    body: AdminDecisionRequest,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> ComplianceCheckRead:
    """Clear, block, or move a check into manual_review. Always requires notes."""
    svc = _svc(db, settings)
    check = await svc.get_check(check_id)
    if check is None:
        raise HTTPException(status_code=404, detail="Compliance check not found")
    actor = _actor(user)
    try:
        if body.action == "manual_review":
            check = await svc.enqueue_manual_review(
                check, actor=actor, reason=body.notes
            )
        elif body.action == "clear":
            check = await svc.admin_clear(check, actor=actor, notes=body.notes)
        elif body.action == "block":
            check = await svc.admin_block(check, actor=actor, notes=body.notes)
        else:
            raise HTTPException(status_code=400, detail="Invalid action")
    except (InvalidComplianceTransition, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _read_check(db, check)


@router.post(
    "/providers/{provider_id}/onboard",
    response_model=ProviderOnboardResponse,
)
async def onboard_provider(
    provider_id: str,
    body: ProviderOnboardRequest,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> ProviderOnboardResponse:
    """Run provider onboarding identity + sanctions (mock until legal review)."""
    provider = (
        await db.execute(select(Provider).where(Provider.id == provider_id))
    ).scalar_one_or_none()
    if provider is None:
        raise HTTPException(status_code=404, detail="Provider not found")

    svc = _svc(db, settings)
    check = await svc.run_provider_onboarding(
        provider,
        actor=_actor(user),
        legal_name=body.legal_name,
        registration_ref=body.business_registration_ref,
        jurisdiction=body.jurisdiction,
    )
    return ProviderOnboardResponse(
        provider_id=str(provider.id),
        check=await _read_check(db, check),
        compliance_state=provider.compliance_state,
        message=(
            "Onboarding check completed using MOCK providers only. "
            "Not valid for production funds."
        ),
    )


@router.post("/providers", response_model=ProviderOnboardResponse)
async def register_and_onboard_provider(
    body: ProviderOnboardRequest,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> ProviderOnboardResponse:
    """Create a provider row and immediately run onboarding checks."""
    if not body.name or not body.slug:
        raise HTTPException(
            status_code=400,
            detail="name and slug are required when creating a provider",
        )
    existing = (
        await db.execute(select(Provider).where(Provider.slug == body.slug))
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Provider slug already exists")

    provider = Provider(
        name=body.name,
        slug=body.slug,
        description=body.description,
        legal_name=body.legal_name or body.name,
        business_registration_ref=body.business_registration_ref,
        jurisdiction=body.jurisdiction,
        compliance_state=ComplianceState.PENDING_REVIEW.value,
        status=EntityStatus.PENDING,
    )
    db.add(provider)
    await db.flush()

    svc = _svc(db, settings)
    check = await svc.run_provider_onboarding(
        provider,
        actor=_actor(user),
        legal_name=body.legal_name or body.name,
        registration_ref=body.business_registration_ref,
        jurisdiction=body.jurisdiction,
    )
    return ProviderOnboardResponse(
        provider_id=str(provider.id),
        check=await _read_check(db, check),
        compliance_state=provider.compliance_state,
        message="Provider created and onboarding run (MOCK screening only).",
    )


@router.post("/patterns/run", response_model=ComplianceCheckRead)
async def run_pattern_check(
    body: PatternCheckRequest,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> ComplianceCheckRead:
    """Manually trigger async transaction-pattern analysis for an agent."""
    svc = _svc(db, settings)
    try:
        check = await svc.run_transaction_pattern_check(
            agent_id=body.agent_id,
            provider_id=body.provider_id,
            transaction_id=body.transaction_id,
            actor=_actor(user),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return await _read_check(db, check)


@router.get("/gate", response_model=SettlementGateResponse)
async def check_settlement_gate(
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    provider_id: str | None = None,
    agent_id: str | None = None,
) -> SettlementGateResponse:
    """Preview whether settlement would be authorized for provider/agent."""
    gate = SettlementGate(db, settings)
    auth = await gate.authorize(provider_id=provider_id, agent_id=agent_id)
    return SettlementGateResponse(
        allowed=auth.allowed,
        reasons=auth.reasons,
        provider_state=auth.provider_state,
        agent_active=auth.agent_active,
        policy_version=auth.policy_version,
        details=auth.details,
    )


@router.get("/states/{state}/transitions")
async def list_transitions(
    state: str,
    user: CurrentDashboardUserDep,
) -> dict:
    try:
        ComplianceStateMachine.parse(state)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Unknown state") from exc
    return {
        "state": state,
        "allowed_targets": ComplianceStateMachine.allowed_targets(state),
        "terminal": ComplianceStateMachine.is_terminal(state),
    }
