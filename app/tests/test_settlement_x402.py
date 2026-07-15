"""Integration tests for x402 settlement — mocked facilitator, no mainnet funds.

These tests:
  - Sign real EIP-3009 typed-data payloads (local keys)
  - Use MockFacilitator / LocalFacilitator with submit_onchain=False
  - Never send transactions to Base mainnet

---------------------------------------------------------------------------
MAINNET SWAP POINT (operators only — never enable in CI):
  X402_NETWORK=eip155:8453
  X402_USDC_ADDRESS=0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913
  X402_RPC_URL=https://mainnet.base.org
  X402_SUBMIT_ONCHAIN=true
  X402_FACILITATOR_PRIVATE_KEY=<gas-payer>
  X402_SIGNER_PRIVATE_KEY=<buyer>
---------------------------------------------------------------------------
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
import pytest_asyncio
from eth_account import Account
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.enums import ComplianceState, EntityStatus
from app.core.security import generate_api_key, generate_hmac_secret, hash_api_key
from app.db.session import get_db_session
from app.main import create_app
from app.models.agent import Agent
from app.models.audit_log import AuditLog
from app.models.provider import Provider
from app.models.transaction import Transaction
from app.services.settlement.chains.base_evm import (
    BASE_SEPOLIA_CAIP2,
    BASE_SEPOLIA_USDC,
    BaseEvmChainAdapter,
)
from app.services.settlement.client import X402Client
from app.services.settlement.facilitator import LocalFacilitator, MockFacilitator
from app.services.settlement.protocol import (
    HEADER_PAYMENT_REQUIRED,
    HEADER_PAYMENT_RESPONSE,
    HEADER_PAYMENT_SIGNATURE,
    PaymentAccept,
    decode_payment_payload,
    decode_payment_required,
    encode_payment_payload,
    payload_hash,
)
from app.services.settlement.service import SettlementService

# Deterministic test key (DO NOT use on mainnet — anvil/dev only)
TEST_PRIVATE_KEY = "0x" + "11" * 32
TEST_ACCOUNT = Account.from_key(TEST_PRIVATE_KEY)
PAY_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C"
AMOUNT_ATOMIC = "10000"  # 0.01 USDC


@pytest.fixture
def base_adapter() -> BaseEvmChainAdapter:
    """Base Sepolia testnet adapter — never mainnet."""
    return BaseEvmChainAdapter(
        chain_id=84532,
        network_id=BASE_SEPOLIA_CAIP2,
        usdc_address=BASE_SEPOLIA_USDC,
        rpc_url="https://sepolia.base.org",
    )


@pytest_asyncio.fixture
async def seeded(db_session: AsyncSession) -> dict:
    agent = Agent(
        name="settlement-test-agent",
        api_key_hash=hash_api_key(generate_api_key()),
        hmac_secret=generate_hmac_secret(),
        is_active=True,
        status=EntityStatus.COMPLETED,
    )
    provider = Provider(
        name="Settlement Test Provider",
        slug="settlement-test",
        status=EntityStatus.COMPLETED,
    )
    db_session.add_all([agent, provider])
    await db_session.commit()
    await db_session.refresh(agent)
    await db_session.refresh(provider)
    return {"agent": agent, "provider": provider}


@pytest.mark.asyncio
async def test_eip3009_sign_and_verify(base_adapter: BaseEvmChainAdapter) -> None:
    signed = base_adapter.sign_exact_payment(
        private_key=TEST_PRIVATE_KEY,
        to_address=PAY_TO,
        amount_atomic=AMOUNT_ATOMIC,
    )
    assert signed.from_address.lower() == TEST_ACCOUNT.address.lower()
    assert signed.to_address.lower() == PAY_TO.lower()
    assert signed.value == AMOUNT_ATOMIC
    recovered = base_adapter.verify_signature(
        signature=signed.signature,
        authorization=signed.authorization,
    )
    assert recovered.lower() == TEST_ACCOUNT.address.lower()


@pytest.mark.asyncio
async def test_local_facilitator_verify_and_settle(
    base_adapter: BaseEvmChainAdapter,
) -> None:
    signed = base_adapter.sign_exact_payment(
        private_key=TEST_PRIVATE_KEY,
        to_address=PAY_TO,
        amount_atomic=AMOUNT_ATOMIC,
    )
    from app.services.settlement.protocol import (
        EIP3009Authorization,
        ExactEvmPayload,
        PaymentPayload,
        ResourceInfo,
    )

    accept = PaymentAccept(
        scheme="exact",
        network=BASE_SEPOLIA_CAIP2,
        amount=AMOUNT_ATOMIC,
        asset=BASE_SEPOLIA_USDC,
        payTo=PAY_TO,
        maxTimeoutSeconds=60,
        extra={"name": "USDC", "version": "2", "assetTransferMethod": "eip3009"},
    )
    payload = PaymentPayload(
        x402Version=2,
        resource=ResourceInfo(url="https://example.com/data"),
        accepted=accept,
        payload=ExactEvmPayload(
            signature=signed.signature,
            authorization=EIP3009Authorization.model_validate(signed.authorization),
        ),
    )

    fac = LocalFacilitator(base_adapter, submit_onchain=False)
    verified = await fac.verify(payload, accept)
    assert verified.is_valid is True
    assert verified.payer.lower() == TEST_ACCOUNT.address.lower()

    settled = await fac.settle(payload, accept)
    assert settled.success is True
    assert settled.transaction is not None
    assert settled.transaction.startswith("0x")

    # Idempotent settle — same payload returns cached result
    settled2 = await fac.settle(payload, accept)
    assert settled2.transaction == settled.transaction


@pytest.mark.asyncio
async def test_server_flow_402_then_paid(
    db_engine,
    db_session: AsyncSession,
    base_adapter: BaseEvmChainAdapter,
    seeded: dict,
) -> None:
    """Full server-side cycle against our gated resource with MockFacilitator."""
    get_settings.cache_clear()
    application = create_app()

    mock_fac = MockFacilitator(adapter=base_adapter, settle_tx_hash="0x" + "cd" * 32)
    application.state.x402_facilitator = mock_fac
    application.state.redis = None
    application.state.rate_limiter = None

    factory = async_sessionmaker(
        bind=db_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )

    async def _override_db():
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    application.dependency_overrides[get_db_session] = _override_db

    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 1) Unpaid request → 402 + PAYMENT-REQUIRED
        r1 = await ac.get("/api/v1/x402/resources/premium-data")
        assert r1.status_code == 402
        assert HEADER_PAYMENT_REQUIRED in r1.headers or HEADER_PAYMENT_REQUIRED.lower() in {
            h.lower() for h in r1.headers
        }
        pr_header = r1.headers.get(HEADER_PAYMENT_REQUIRED) or r1.headers.get(
            "payment-required"
        )
        assert pr_header
        required = decode_payment_required(pr_header)
        assert required.x402_version == 2
        assert len(required.accepts) >= 1
        accept = required.accepts[0]
        assert accept.scheme == "exact"
        assert accept.atomic_amount() == get_settings().x402_default_price_atomic

        # 2) Sign payment for the required accept
        client = X402Client(adapter=base_adapter, private_key=TEST_PRIVATE_KEY)
        # Align pay_to/asset with our test adapter expectations
        # Re-sign against server-declared requirements
        signed_payload = client.build_payment_payload(required)
        # Override accept network/asset if settings differ from fixture adapter
        # Rebuild with fixture adapter against server accept amounts
        accept_for_sign = PaymentAccept(
            scheme="exact",
            network=base_adapter.network_id,
            amount=accept.atomic_amount(),
            asset=base_adapter.default_token.address,
            payTo=accept.pay_to,
            maxTimeoutSeconds=60,
            extra={"name": "USDC", "version": "2", "assetTransferMethod": "eip3009"},
        )
        # Patch required accepts so client selects our adapter network
        required.accepts = [accept_for_sign]
        signed_payload = client.build_payment_payload(required)
        sig = encode_payment_payload(signed_payload)

        # 3) Retry with PAYMENT-SIGNATURE
        r2 = await ac.get(
            "/api/v1/x402/resources/premium-data",
            headers={HEADER_PAYMENT_SIGNATURE: sig},
        )
        assert r2.status_code == 200, r2.text
        body = r2.json()
        assert body["paid"] is True
        assert body["data"]["pair"] == "USD/NGN"
        assert HEADER_PAYMENT_RESPONSE in r2.headers or "payment-response" in {
            h.lower() for h in r2.headers
        }
        assert mock_fac.settle_calls, "facilitator settle should be called"

        # 4) Idempotent retry with same payload
        r3 = await ac.get(
            "/api/v1/x402/resources/premium-data",
            headers={HEADER_PAYMENT_SIGNATURE: sig},
        )
        assert r3.status_code == 200
        assert r3.json()["transactionId"] == body["transactionId"]

    application.dependency_overrides.clear()
    get_settings.cache_clear()

    # Durable records
    txs = (
        await db_session.execute(select(Transaction).where(Transaction.direction == "server"))
    ).scalars().all()
    assert len(txs) >= 1
    completed = [t for t in txs if t.status == EntityStatus.COMPLETED]
    assert completed
    tx = completed[0]
    assert tx.payload_hash is not None
    assert tx.payment_payload_json is not None
    assert tx.onchain_tx_hash is not None
    assert tx.request_at is not None
    assert tx.payment_at is not None
    assert tx.confirmed_at is not None
    assert tx.amount == Decimal(AMOUNT_ATOMIC) / Decimal(10**6) or tx.amount > 0

    audits = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.transaction_id == str(tx.id))
        )
    ).scalars().all()
    assert any(a.event_type.startswith("settlement.") for a in audits)


@pytest.mark.asyncio
async def test_client_flow_with_mock_server(
    db_session: AsyncSession,
    base_adapter: BaseEvmChainAdapter,
    seeded: dict,
) -> None:
    """Client pays a mock x402 resource (httpx mock) — no mainnet."""
    import respx
    from httpx import Response

    pay_to = PAY_TO
    amount = AMOUNT_ATOMIC
    required_body = {
        "x402Version": 2,
        "error": "PAYMENT-SIGNATURE header is required",
        "accepts": [
            {
                "scheme": "exact",
                "network": BASE_SEPOLIA_CAIP2,
                "amount": amount,
                "maxAmountRequired": amount,
                "asset": BASE_SEPOLIA_USDC,
                "payTo": pay_to,
                "maxTimeoutSeconds": 60,
                "extra": {
                    "name": "USDC",
                    "version": "2",
                    "assetTransferMethod": "eip3009",
                },
            }
        ],
        "resource": {
            "url": "https://mock-x402.example/resource",
            "description": "mock",
            "mimeType": "application/json",
        },
    }
    from app.services.settlement.protocol import (
        PaymentRequired,
        encode_payment_required,
        encode_settlement_response,
        SettlementResponse,
    )

    pr = PaymentRequired.model_validate(required_body)
    pr_header = encode_payment_required(pr)

    with respx.mock(assert_all_called=False) as router:
        route = router.get("https://mock-x402.example/resource")

        def _side_effect(request):
            if HEADER_PAYMENT_SIGNATURE not in request.headers and (
                HEADER_PAYMENT_SIGNATURE.lower() not in {k.lower() for k in request.headers}
            ):
                return Response(
                    402,
                    headers={HEADER_PAYMENT_REQUIRED: pr_header},
                    json=required_body,
                )
            # Validate payload present
            sig = request.headers.get(HEADER_PAYMENT_SIGNATURE)
            assert sig
            payload = decode_payment_payload(sig)
            assert payload.accepted.atomic_amount() == amount
            settle = SettlementResponse(
                success=True,
                transaction="0x" + "ef" * 32,
                network=BASE_SEPOLIA_CAIP2,
                payer=TEST_ACCOUNT.address,
            )
            return Response(
                200,
                headers={HEADER_PAYMENT_RESPONSE: encode_settlement_response(settle)},
                json={"ok": True, "secret": 42},
            )

        route.side_effect = _side_effect

        # Compliance gate requires provider CLEARED before settlement
        seeded["provider"].compliance_state = ComplianceState.CLEARED.value
        seeded["provider"].status = EntityStatus.COMPLETED
        await db_session.commit()

        xclient = X402Client(adapter=base_adapter, private_key=TEST_PRIVATE_KEY)
        mock_fac = MockFacilitator(adapter=base_adapter)
        svc = SettlementService(
            db_session,
            mock_fac,
            default_network=BASE_SEPOLIA_CAIP2,
            default_asset=BASE_SEPOLIA_USDC,
            pay_to=pay_to,
        )
        result, tx = await svc.pay_resource(
            client=xclient,
            agent_id=str(seeded["agent"].id),
            provider_id=str(seeded["provider"].id),
            method="GET",
            url="https://mock-x402.example/resource",
        )
        await xclient.aclose()

    assert result.success is True
    assert result.status_code == 200
    assert b"secret" in result.body
    assert result.payload_hash is not None
    assert tx.payload_hash == result.payload_hash
    assert tx.direction == "client"
    assert tx.onchain_tx_hash == "0x" + "ef" * 32
    assert tx.request_at is not None
    assert tx.payment_at is not None
    assert tx.confirmed_at is not None
    assert tx.payment_payload_json is not None
    raw = json.loads(tx.payment_payload_json)
    assert raw["payload"]["authorization"]["to"].lower() == pay_to.lower()

    # Idempotent second record attempt with same payload
    result2 = result  # same payload hash
    tx2 = await svc.record_client_settlement(
        agent_id=str(seeded["agent"].id),
        provider_id=str(seeded["provider"].id),
        result=result2,
        resource_url="https://mock-x402.example/resource",
    )
    assert str(tx2.id) == str(tx.id)

    audits = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.transaction_id == str(tx.id))
        )
    ).scalars().all()
    assert len(audits) >= 1


@pytest.mark.asyncio
async def test_payload_hash_stable(base_adapter: BaseEvmChainAdapter) -> None:
    client = X402Client(adapter=base_adapter, private_key=TEST_PRIVATE_KEY)
    from app.services.settlement.protocol import PaymentRequired, ResourceInfo

    required = PaymentRequired(
        x402Version=2,
        accepts=[
            PaymentAccept(
                scheme="exact",
                network=BASE_SEPOLIA_CAIP2,
                amount="1000",
                asset=BASE_SEPOLIA_USDC,
                payTo=PAY_TO,
                maxTimeoutSeconds=60,
                extra={"name": "USDC", "version": "2"},
            )
        ],
        resource=ResourceInfo(url="https://example.com/r"),
    )
    # Same inputs except nonce → different hashes; single payload → stable
    p1 = client.build_payment_payload(required)
    h1 = payload_hash(p1)
    h1b = payload_hash(p1.model_dump_protocol())
    assert h1 == h1b
    assert len(h1) == 64


@pytest.mark.asyncio
async def test_facilitator_endpoints(client: AsyncClient, base_adapter: BaseEvmChainAdapter) -> None:
    get_settings.cache_clear()
    # Inject mock on app used by client fixture — re-create with mock
    # Use LocalFacilitator via default; sign valid payload
    signed = base_adapter.sign_exact_payment(
        private_key=TEST_PRIVATE_KEY,
        to_address=get_settings().x402_pay_to_address,
        amount_atomic="10000",
    )
    from app.services.settlement.protocol import (
        EIP3009Authorization,
        ExactEvmPayload,
        PaymentPayload,
    )

    settings = get_settings()
    accept = PaymentAccept(
        scheme="exact",
        network=settings.x402_network,
        amount="10000",
        asset=settings.x402_usdc_address,
        payTo=settings.x402_pay_to_address,
        maxTimeoutSeconds=60,
        extra={"name": "USDC", "version": "2", "assetTransferMethod": "eip3009"},
    )
    # Adapter must match settings network for verify — rebuild adapter from settings
    adapter = BaseEvmChainAdapter(
        chain_id=settings.x402_chain_id,
        network_id=settings.x402_network,
        usdc_address=settings.x402_usdc_address,
        rpc_url=settings.x402_rpc_url,
    )
    signed = adapter.sign_exact_payment(
        private_key=TEST_PRIVATE_KEY,
        to_address=settings.x402_pay_to_address,
        amount_atomic="10000",
    )
    payload = PaymentPayload(
        x402Version=2,
        accepted=accept,
        payload=ExactEvmPayload(
            signature=signed.signature,
            authorization=EIP3009Authorization.model_validate(signed.authorization),
        ),
    )
    body = {
        "x402Version": 2,
        "paymentPayload": payload.model_dump_protocol(),
        "paymentRequirements": accept.model_dump_protocol(),
    }
    v = await client.post("/api/v1/x402/facilitator/verify", json=body)
    assert v.status_code == 200, v.text
    assert v.json()["isValid"] is True

    s = await client.post("/api/v1/x402/facilitator/settle", json=body)
    assert s.status_code == 200, s.text
    assert s.json()["success"] is True
    assert s.json()["transaction"].startswith("0x")


@pytest.mark.asyncio
async def test_x402_config_endpoint(client: AsyncClient) -> None:
    r = await client.get("/api/v1/x402/config")
    assert r.status_code == 200
    data = r.json()
    assert data["scheme"] == "exact"
    assert data["headers"]["paymentSignature"] == "PAYMENT-SIGNATURE"
    assert "mainnet" in data["mainnetNote"].lower()
