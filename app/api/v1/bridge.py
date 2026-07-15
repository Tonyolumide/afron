"""NGN bridge ops API — JWT dashboard for preference, payouts, reconciliation."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import select

from app.core.dependencies import CurrentDashboardUserDep, DbSessionDep, SettingsDep
from app.core.enums import NgnPayoutState, SettlementPreference
from app.core.logging import get_logger
from app.models.provider import Provider
from app.schemas.bridge import (
    BridgePolicyInfo,
    NgnPayoutRead,
    ProviderSettlementPreferenceUpdate,
    ReconciliationReportResponse,
)
from app.services.bridge.report import ReconciliationReportGenerator
from app.services.bridge.service import BridgeService
from app.services.bridge.state_machine import (
    ALLOWED_TRANSITIONS,
    InvalidNgnPayoutTransition,
    NgnPayoutStateMachine,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/admin/bridge", tags=["admin-bridge"])


def _actor(user: dict) -> str:
    sub = user.get("sub") or "unknown"
    return f"operator:{sub}"


async def _read_payout(db, payout) -> NgnPayoutRead:
    await db.refresh(payout)
    for s in payout.sources:
        await db.refresh(s)
    return NgnPayoutRead.model_validate(payout)


@router.get("/policy", response_model=BridgePolicyInfo)
async def bridge_policy(
    user: CurrentDashboardUserDep,
    settings: SettingsDep,
) -> BridgePolicyInfo:
    return BridgePolicyInfo(
        states=[s.value for s in NgnPayoutState],
        preferences=[p.value for p in SettlementPreference],
        legal_hold=(
            "NGN off-ramp is MOCKED. This platform orchestrates and reconciles; "
            "it is not a money transmitter. Connect a licensed Nigerian off-ramp "
            "partner before real customer NGN movement."
        ),
        mock_fx_rate=settings.bridge_mock_fx_rate,
        max_retries=settings.bridge_max_retries,
    )


@router.patch("/providers/{provider_id}/preference")
async def update_provider_preference(
    provider_id: str,
    body: ProviderSettlementPreferenceUpdate,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
) -> dict:
    """Set hold_usdc vs auto_convert_ngn and NGN destination refs."""
    provider = (
        await db.execute(select(Provider).where(Provider.id == provider_id))
    ).scalar_one_or_none()
    if provider is None:
        raise HTTPException(status_code=404, detail="Provider not found")

    if body.settlement_preference == SettlementPreference.AUTO_CONVERT_NGN.value:
        dest = body.ngn_destination_ref or provider.ngn_destination_ref
        if not dest:
            raise HTTPException(
                status_code=400,
                detail="ngn_destination_ref required for auto_convert_ngn",
            )

    provider.settlement_preference = body.settlement_preference
    if body.ngn_destination_ref is not None:
        provider.ngn_destination_ref = body.ngn_destination_ref
    if body.ngn_account_name is not None:
        provider.ngn_account_name = body.ngn_account_name
    await db.flush()
    logger.info(
        "provider_settlement_preference_updated",
        provider_id=provider_id,
        preference=body.settlement_preference,
        actor=_actor(user),
    )
    return {
        "provider_id": str(provider.id),
        "settlement_preference": provider.settlement_preference,
        "ngn_destination_ref": provider.ngn_destination_ref,
        "ngn_account_name": provider.ngn_account_name,
    }


@router.get("/payouts", response_model=list[NgnPayoutRead])
async def list_payouts(
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    state: str | None = None,
    provider_id: str | None = None,
    limit: int = Query(default=50, le=200),
) -> list[NgnPayoutRead]:
    svc = BridgeService(db, settings)
    states = [state] if state else None
    items = await svc.list_payouts(states=states, provider_id=provider_id, limit=limit)
    return [await _read_payout(db, p) for p in items]


@router.get("/payouts/{payout_id}", response_model=NgnPayoutRead)
async def get_payout(
    payout_id: str,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> NgnPayoutRead:
    svc = BridgeService(db, settings)
    payout = await svc.get_payout(payout_id)
    if payout is None:
        raise HTTPException(status_code=404, detail="Payout not found")
    return await _read_payout(db, payout)


@router.post("/payouts/{payout_id}/retry", response_model=NgnPayoutRead)
async def retry_payout(
    payout_id: str,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> NgnPayoutRead:
    """Explicit retry from ngn_payout_failed_retry (logged)."""
    svc = BridgeService(db, settings)
    try:
        payout = await svc.retry_payout(payout_id, actor=_actor(user))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidNgnPayoutTransition as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _read_payout(db, payout)


@router.post("/payouts/{payout_id}/submit", response_model=NgnPayoutRead)
async def submit_payout(
    payout_id: str,
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> NgnPayoutRead:
    """Manually start convert for a settled_usdc payout (e.g. after switching pref)."""
    svc = BridgeService(db, settings)
    payout = await svc.get_payout(payout_id)
    if payout is None:
        raise HTTPException(status_code=404, detail="Payout not found")
    try:
        payout = await svc.submit_ngn_payout(payout, actor=_actor(user))
    except InvalidNgnPayoutTransition as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _read_payout(db, payout)


@router.post("/retries/process", response_model=list[NgnPayoutRead])
async def process_retries(
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
) -> list[NgnPayoutRead]:
    """Process due automatic retries (worker-compatible endpoint)."""
    svc = BridgeService(db, settings)
    items = await svc.process_due_retries(actor=_actor(user))
    return [await _read_payout(db, p) for p in items]


@router.get("/reconciliation", response_model=ReconciliationReportResponse)
async def reconciliation_json(
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    start: datetime = Query(..., description="Period start (ISO)"),
    end: datetime = Query(..., description="Period end (ISO)"),
) -> ReconciliationReportResponse:
    """JSON reconciliation report for auditors / compliance officers."""
    gen = ReconciliationReportGenerator(db)
    report = await gen.generate(start=start, end=end)
    return ReconciliationReportResponse(**report.to_dict())


@router.get("/reconciliation/export")
async def reconciliation_export(
    user: CurrentDashboardUserDep,
    db: DbSessionDep,
    start: datetime = Query(...),
    end: datetime = Query(...),
    format: str = Query(default="json", pattern="^(json|csv)$"),
) -> Response:
    """Download reconciliation artifact as JSON or CSV."""
    gen = ReconciliationReportGenerator(db)
    report = await gen.generate(start=start, end=end)
    if format == "csv":
        return Response(
            content=report.to_csv(),
            media_type="text/csv",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="reconciliation_'
                    f'{start.date()}_{end.date()}.csv"'
                )
            },
        )
    return Response(
        content=report.to_json(),
        media_type="application/json",
        headers={
            "Content-Disposition": (
                f'attachment; filename="reconciliation_'
                f'{start.date()}_{end.date()}.json"'
            )
        },
    )


@router.get("/states/{state}/transitions")
async def payout_transitions(
    state: str,
    user: CurrentDashboardUserDep,
) -> dict:
    try:
        NgnPayoutStateMachine.parse(state)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Unknown state") from exc
    return {
        "state": state,
        "allowed_targets": NgnPayoutStateMachine.allowed_targets(state),
        "terminal": NgnPayoutStateMachine.is_terminal(state),
        "graph": {k.value: sorted(s.value for s in v) for k, v in ALLOWED_TRANSITIONS.items()},
    }
