"""x402 server-side endpoints: gated resources + facilitator verify/settle.

Provider partners become x402-payable through these routes. Our platform acts
as facilitator: verify PAYMENT-SIGNATURE, settle, then grant access.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.config import Settings
from app.core.dependencies import CurrentAgentDep, DbSessionDep, SettingsDep
from app.core.enums import ComplianceState, EntityStatus
from app.core.logging import get_logger
from app.core.security import generate_api_key, generate_hmac_secret, hash_api_key
from app.models.agent import Agent
from app.models.provider import Provider
from app.services.settlement.chains.base_evm import BaseEvmChainAdapter
from app.services.settlement.chains.interface import TokenConfig
from app.services.settlement.client import X402Client
from app.services.settlement.facilitator import (
    HTTPFacilitatorClient,
    LocalFacilitator,
)
from app.services.settlement.protocol import (
    HEADER_PAYMENT_SIGNATURE,
    PaymentAccept,
    PaymentPayload,
    SettlementResponse,
    VerifyResponse,
)
from app.services.compliance.gate import SettlementDeniedError
from app.services.settlement.service import SettlementService

logger = get_logger(__name__)

router = APIRouter(prefix="/x402", tags=["x402"])


def _build_adapter(settings: Settings) -> BaseEvmChainAdapter:
    adapter = BaseEvmChainAdapter(
        chain_id=settings.x402_chain_id,
        network_id=settings.x402_network,
        usdc_address=settings.x402_usdc_address,
        rpc_url=settings.x402_rpc_url,
    )
    # Align EIP-712 domain with configured USDC name/version
    adapter._token = TokenConfig(  # noqa: SLF001 — intentional config injection
        symbol="USDC",
        address=settings.x402_usdc_address,
        decimals=6,
        eip712_name=settings.x402_usdc_eip712_name,
        eip712_version=settings.x402_usdc_eip712_version,
    )
    return adapter


def _build_facilitator(settings: Settings, request: Request):
    # Prefer app-state mock in tests
    mock = getattr(request.app.state, "x402_facilitator", None)
    if mock is not None:
        return mock

    if settings.x402_facilitator_url:
        return HTTPFacilitatorClient(settings.x402_facilitator_url)

    adapter = _build_adapter(settings)
    return LocalFacilitator(
        adapter,
        submit_onchain=settings.x402_submit_onchain,
        facilitator_private_key=settings.x402_facilitator_private_key or None,
    )


def _settlement_service(
    session,
    settings: Settings,
    request: Request,
) -> SettlementService:
    return SettlementService(
        session,
        _build_facilitator(settings, request),
        default_network=settings.x402_network,
        default_asset=settings.x402_usdc_address,
        pay_to=settings.x402_pay_to_address,
    )


async def _ensure_demo_entities(session) -> tuple[Agent, Provider]:
    """Ensure a system agent + demo provider exist for server-side demo routes.

    Demo provider is pre-marked CLEARED for local scaffold only. Production
    providers must pass ComplianceService.run_provider_onboarding before the
    settlement gate will authorize payments.
    """
    provider = (
        await session.execute(select(Provider).where(Provider.slug == "x402-demo"))
    ).scalar_one_or_none()
    if provider is None:
        provider = Provider(
            name="x402 Demo Provider",
            slug="x402-demo",
            description="Scaffold provider for x402-payable demo resource",
            legal_name="x402 Demo Provider (scaffold)",
            jurisdiction="NG",
            compliance_state=ComplianceState.CLEARED.value,
            status=EntityStatus.COMPLETED,
        )
        session.add(provider)
        await session.flush()
    elif provider.compliance_state != ComplianceState.CLEARED.value:
        # Keep demo usable after compliance module was introduced
        provider.compliance_state = ComplianceState.CLEARED.value
        provider.status = EntityStatus.COMPLETED

    agent = (
        await session.execute(select(Agent).where(Agent.name == "x402-system-payer"))
    ).scalar_one_or_none()
    if agent is None:
        raw_key = generate_api_key()
        agent = Agent(
            name="x402-system-payer",
            api_key_hash=hash_api_key(raw_key),
            hmac_secret=generate_hmac_secret(),
            is_active=True,
            status=EntityStatus.COMPLETED,
            description="Internal agent for x402 settlement records",
        )
        session.add(agent)
        await session.flush()

    return agent, provider


# ---------------------------------------------------------------------------
# Facilitator API (platform as facilitator for partners)
# ---------------------------------------------------------------------------


class FacilitatorVerifyBody(BaseModel):
    x402Version: int = 2
    paymentPayload: dict[str, Any]
    paymentRequirements: dict[str, Any]


class FacilitatorSettleBody(BaseModel):
    x402Version: int = 2
    paymentPayload: dict[str, Any]
    paymentRequirements: dict[str, Any]


@router.post("/facilitator/verify", response_model=VerifyResponse)
async def facilitator_verify(
    body: FacilitatorVerifyBody,
    request: Request,
    settings: SettingsDep,
) -> VerifyResponse:
    """Verify a PAYMENT-SIGNATURE payload against requirements (no on-chain settle)."""
    fac = _build_facilitator(settings, request)
    payload = PaymentPayload.model_validate(body.paymentPayload)
    requirements = PaymentAccept.model_validate(body.paymentRequirements)
    return await fac.verify(payload, requirements)


@router.post("/facilitator/settle", response_model=SettlementResponse)
async def facilitator_settle(
    body: FacilitatorSettleBody,
    request: Request,
    settings: SettingsDep,
    db: DbSessionDep,
) -> SettlementResponse:
    """Settle a verified payment (on-chain when X402_SUBMIT_ONCHAIN=true)."""
    fac = _build_facilitator(settings, request)
    payload = PaymentPayload.model_validate(body.paymentPayload)
    requirements = PaymentAccept.model_validate(body.paymentRequirements)
    result = await fac.settle(payload, requirements)
    # Audit-only record without full transaction path when called directly
    logger.info(
        "facilitator_settle_endpoint",
        success=result.success,
        tx=result.transaction,
        network=result.network,
    )
    return result


# ---------------------------------------------------------------------------
# Gated resource (partners become x402-payable via our facilitator)
# ---------------------------------------------------------------------------


@router.get("/resources/premium-data")
async def premium_data(
    request: Request,
    response: Response,
    settings: SettingsDep,
    db: DbSessionDep,
    payment_signature: str | None = Header(
        default=None,
        alias=HEADER_PAYMENT_SIGNATURE,
    ),
) -> Any:
    """Example x402-payable resource.

    Without PAYMENT-SIGNATURE → HTTP 402 + PAYMENT-REQUIRED.
    With valid signature → verify/settle via facilitator → 200 + PAYMENT-RESPONSE.
    """
    agent, provider = await _ensure_demo_entities(db)
    svc = _settlement_service(db, settings, request)
    resource_url = str(request.url)

    requirements = svc.build_payment_required(
        resource_url=resource_url,
        amount_atomic=settings.x402_default_price_atomic,
        description="Premium market data sample",
    )

    granted, settlement, tx, extra_headers = await svc.handle_server_payment(
        payment_signature_header=payment_signature,
        requirements=requirements,
        agent_id=str(agent.id),
        provider_id=str(provider.id),
        resource_url=resource_url,
    )

    for key, value in extra_headers.items():
        response.headers[key] = value

    if not granted:
        # HTTP 402 Payment Required — body mirrors PAYMENT-REQUIRED for convenience
        response.status_code = status.HTTP_402_PAYMENT_REQUIRED
        body = requirements.model_dump_protocol()
        if settlement and settlement.error_reason:
            body["error"] = settlement.error_reason
        if tx:
            body["transactionId"] = str(tx.id)
        return body

    return {
        "data": {
            "pair": "USD/NGN",
            "rate": 1600.25,
            "source": "demo",
        },
        "paid": True,
        "settlement": settlement.model_dump_protocol() if settlement else None,
        "transactionId": str(tx.id) if tx else None,
    }


# ---------------------------------------------------------------------------
# Client-side: platform pays an external x402 resource
# ---------------------------------------------------------------------------


class ClientPayRequest(BaseModel):
    url: str = Field(description="External x402-protected resource URL")
    method: str = "GET"
    provider_id: str | None = None


@router.post("/client/pay")
async def client_pay_resource(
    body: ClientPayRequest,
    request: Request,
    settings: SettingsDep,
    db: DbSessionDep,
    agent: CurrentAgentDep,
) -> dict[str, Any]:
    """Agent-authenticated: pay an external x402 resource (buyer flow).

    Requires X402_SIGNER_PRIVATE_KEY. Uses testnet by default.
    """
    if not settings.x402_signer_private_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="X402_SIGNER_PRIVATE_KEY not configured",
        )

    provider_id = body.provider_id
    if not provider_id:
        _, provider = await _ensure_demo_entities(db)
        provider_id = str(provider.id)

    adapter = _build_adapter(settings)

    x402_client = X402Client(
        adapter=adapter,
        private_key=settings.x402_signer_private_key,
    )
    svc = _settlement_service(db, settings, request)
    try:
        result, tx = await svc.pay_resource(
            client=x402_client,
            agent_id=str(agent.id),
            provider_id=provider_id,
            method=body.method.upper(),
            url=body.url,
        )
    except SettlementDeniedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    finally:
        await x402_client.aclose()

    return {
        "success": result.success,
        "statusCode": result.status_code,
        "transactionId": str(tx.id),
        "payloadHash": result.payload_hash,
        "onchainTxHash": tx.onchain_tx_hash,
        "timing": {
            "requestAt": tx.request_at.isoformat() if tx.request_at else None,
            "paymentAt": tx.payment_at.isoformat() if tx.payment_at else None,
            "confirmedAt": tx.confirmed_at.isoformat() if tx.confirmed_at else None,
        },
        "error": result.error,
        "bodyPreview": result.body[:500].decode("utf-8", errors="replace"),
    }


@router.get("/config")
async def x402_public_config(settings: SettingsDep) -> dict[str, Any]:
    """Non-secret x402 network config (for partner integration)."""
    return {
        "network": settings.x402_network,
        "chainId": settings.x402_chain_id,
        "asset": settings.x402_usdc_address,
        "payTo": settings.x402_pay_to_address,
        "defaultPriceAtomic": settings.x402_default_price_atomic,
        "scheme": "exact",
        "assetTransferMethod": "eip3009",
        "headers": {
            "paymentRequired": "PAYMENT-REQUIRED",
            "paymentSignature": "PAYMENT-SIGNATURE",
            "paymentResponse": "PAYMENT-RESPONSE",
        },
        # Explicit note for operators
        "mainnetNote": (
            "Defaults are Base Sepolia testnet. To use Base mainnet, set "
            "X402_NETWORK=eip155:8453 and X402_USDC_ADDRESS to mainnet USDC "
            "(see chains/base_evm.py MAINNET SWAP POINT). Never use mainnet in tests."
        ),
    }
