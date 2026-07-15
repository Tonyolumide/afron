"""Directory / Agent.market tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.enums import ComplianceState, EntityStatus, ProviderCategory
from app.core.security import create_access_token, generate_api_key, generate_hmac_secret, hash_api_key
from app.db.session import get_db_session
from app.main import create_app
from app.models.agent import Agent
from app.models.compliance_check import ComplianceCheck
from app.models.provider import Provider
from app.models.transaction import Transaction
from app.services.directory.cache import cache_get, cache_key, cache_set
from app.services.directory.reputation import ReputationService
from app.services.directory.service import DirectoryQuery, DirectoryService


@pytest_asyncio.fixture
async def catalog(db_session: AsyncSession) -> dict:
    agent = Agent(
        name="dir-agent",
        api_key_hash=hash_api_key(generate_api_key()),
        hmac_secret=generate_hmac_secret(),
        is_active=True,
        status=EntityStatus.COMPLETED,
    )
    fx = Provider(
        name="Lagos FX Oracle",
        slug="lagos-fx-oracle",
        description="Real-time NGN pairs",
        listing_summary="Low-latency USD/NGN for agents",
        category=ProviderCategory.FX_DATA.value,
        price_usdc_per_call=Decimal("0.001"),
        resource_url="https://example.com/fx",
        is_listed=True,
        compliance_state=ComplianceState.CLEARED.value,
        compliance_cleared_at=datetime.now(UTC),
        status=EntityStatus.COMPLETED,
        reputation_score=0,
    )
    credit = Provider(
        name="CreditScore NG",
        slug="credit-score-ng",
        category=ProviderCategory.CREDIT_SCORING.value,
        price_usdc_per_call=Decimal("0.01"),
        is_listed=True,
        compliance_state=ComplianceState.CLEARED.value,
        status=EntityStatus.COMPLETED,
        reputation_score=0,
    )
    hidden = Provider(
        name="Unlisted Co",
        slug="unlisted-co",
        category=ProviderCategory.OTHER.value,
        is_listed=False,
        compliance_state=ComplianceState.CLEARED.value,
        status=EntityStatus.COMPLETED,
    )
    uncleared = Provider(
        name="Pending Biz",
        slug="pending-biz",
        category=ProviderCategory.MARKET_DATA.value,
        is_listed=True,
        compliance_state=ComplianceState.PENDING_REVIEW.value,
        status=EntityStatus.PENDING,
    )
    db_session.add_all([agent, fx, credit, hidden, uncleared])
    await db_session.commit()
    for p in (fx, credit, hidden, uncleared):
        await db_session.refresh(p)
    await db_session.refresh(agent)

    # Settlement history for FX: mostly success, fast
    now = datetime.now(UTC)
    for i in range(8):
        db_session.add(
            Transaction(
                agent_id=str(agent.id),
                provider_id=str(fx.id),
                idempotency_key=f"fx-{i}",
                amount=Decimal("0.001"),
                currency="USDC",
                status=EntityStatus.COMPLETED,
                request_at=now - timedelta(seconds=2),
                confirmed_at=now,
            )
        )
    db_session.add(
        Transaction(
            agent_id=str(agent.id),
            provider_id=str(fx.id),
            idempotency_key="fx-fail",
            amount=Decimal("0.001"),
            currency="USDC",
            status=EntityStatus.FAILED,
            request_at=now - timedelta(seconds=1),
            confirmed_at=now,
        )
    )
    # Credit: fewer txs, one fail
    db_session.add(
        Transaction(
            agent_id=str(agent.id),
            provider_id=str(credit.id),
            idempotency_key="cr-1",
            amount=Decimal("0.01"),
            currency="USDC",
            status=EntityStatus.COMPLETED,
            request_at=now - timedelta(seconds=5),
            confirmed_at=now,
        )
    )
    await db_session.commit()
    return {"agent": agent, "fx": fx, "credit": credit, "hidden": hidden}


@pytest.mark.asyncio
async def test_reputation_recompute(db_session: AsyncSession, catalog: dict) -> None:
    svc = ReputationService(db_session, get_settings())
    count = await svc.recompute_all()
    await db_session.commit()
    assert count >= 4

    await db_session.refresh(catalog["fx"])
    await db_session.refresh(catalog["credit"])

    assert catalog["fx"].total_transactions == 9
    assert catalog["fx"].completed_transactions == 8
    assert catalog["fx"].failed_transactions == 1
    assert catalog["fx"].success_rate is not None
    assert float(catalog["fx"].success_rate) > 0.8
    assert catalog["fx"].avg_response_ms is not None
    assert catalog["fx"].reputation_score > catalog["credit"].reputation_score
    assert catalog["fx"].reputation_updated_at is not None


@pytest.mark.asyncio
async def test_directory_search_filters(db_session: AsyncSession, catalog: dict) -> None:
    rep = ReputationService(db_session, get_settings())
    await rep.recompute_all()
    await db_session.commit()

    svc = DirectoryService(db_session, get_settings(), redis=None)
    all_listed = await svc.search(
        DirectoryQuery(listed_only=True, require_cleared=True, limit=50),
        audience="agent",
        use_cache=False,
    )
    slugs = {i["slug"] for i in all_listed["items"]}
    assert "lagos-fx-oracle" in slugs
    assert "credit-score-ng" in slugs
    assert "unlisted-co" not in slugs
    assert "pending-biz" not in slugs

    fx_only = await svc.search(
        DirectoryQuery(
            category=ProviderCategory.FX_DATA.value,
            listed_only=True,
            require_cleared=True,
        ),
        audience="agent",
        use_cache=False,
    )
    assert fx_only["count"] == 1
    assert fx_only["items"][0]["slug"] == "lagos-fx-oracle"
    assert fx_only["items"][0]["pricing"]["per_call"] is not None
    assert fx_only["items"][0]["reputation"]["score"] >= 0

    # High min reputation may filter some out depending on scores
    high = await svc.search(
        DirectoryQuery(min_reputation=1, listed_only=True, require_cleared=True),
        audience="agent",
        use_cache=False,
    )
    assert all(i["reputation"]["score"] >= 1 for i in high["items"])


@pytest.mark.asyncio
async def test_human_payload_has_labels(db_session: AsyncSession, catalog: dict) -> None:
    await ReputationService(db_session).recompute_all()
    await db_session.commit()
    svc = DirectoryService(db_session, get_settings())
    data = await svc.search(
        DirectoryQuery(listed_only=True, require_cleared=True),
        audience="human",
        use_cache=False,
    )
    assert data["items"]
    assert "human" in data["items"][0]
    assert "headline" in data["items"][0]["human"]


@pytest.mark.asyncio
async def test_in_memory_cache_roundtrip() -> None:
    class FakeRedis:
        def __init__(self) -> None:
            self.store: dict[str, str] = {}

        async def get(self, key: str):
            return self.store.get(key)

        async def set(self, key: str, value: str, ex: int | None = None):
            self.store[key] = value

    r = FakeRedis()
    key = cache_key(
        category="fx_data",
        min_reputation=0,
        limit=10,
        offset=0,
        listed_only=True,
        audience="agent",
    )
    await cache_set(r, key, {"items": [], "count": 0}, ttl_seconds=60)
    got = await cache_get(r, key)
    assert got == {"items": [], "count": 0}


@pytest.mark.asyncio
async def test_public_directory_api(db_engine, catalog_via_engine=None) -> None:
    get_settings.cache_clear()
    application = create_app()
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
    application.state.redis = None
    application.state.rate_limiter = None

    # Seed inside same engine
    async with factory() as session:
        agent = Agent(
            name="api-dir-agent",
            api_key_hash=hash_api_key(generate_api_key()),
            hmac_secret=generate_hmac_secret(),
            is_active=True,
            status=EntityStatus.COMPLETED,
        )
        provider = Provider(
            name="Market Feed NG",
            slug="market-feed-ng",
            category=ProviderCategory.MARKET_DATA.value,
            price_usdc_per_call=Decimal("0.002"),
            resource_url="/api/v1/x402/resources/premium-data",
            is_listed=True,
            listing_summary="Equities + FX snapshots",
            compliance_state=ComplianceState.CLEARED.value,
            status=EntityStatus.COMPLETED,
        )
        session.add_all([agent, provider])
        await session.commit()
        await session.refresh(agent)
        await session.refresh(provider)
        now = datetime.now(UTC)
        session.add(
            Transaction(
                agent_id=str(agent.id),
                provider_id=str(provider.id),
                idempotency_key="md-1",
                amount=Decimal("0.002"),
                currency="USDC",
                status=EntityStatus.COMPLETED,
                request_at=now - timedelta(milliseconds=800),
                confirmed_at=now,
            )
        )
        await session.commit()
        await ReputationService(session).recompute_all()
        await session.commit()
        provider_id = str(provider.id)

    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # No auth
        r = await ac.get("/api/v1/directory/providers")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["count"] >= 1
        assert any(i["slug"] == "market-feed-ng" for i in body["items"])
        item = next(i for i in body["items"] if i["slug"] == "market-feed-ng")
        assert item["pricing"]["currency"] == "USDC"
        assert "reputation" in item
        assert item["compliance"]["cleared"] is True

        # Category filter
        r2 = await ac.get(
            "/api/v1/directory/providers",
            params={"category": "market_data", "min_reputation": 0},
        )
        assert r2.status_code == 200
        assert all(i["category"] == "market_data" for i in r2.json()["items"])

        # Human shape
        h = await ac.get("/api/v1/directory/human/providers")
        assert h.status_code == 200
        assert "human" in h.json()["items"][0]

        # Categories
        cats = await ac.get("/api/v1/directory/categories")
        assert cats.status_code == 200
        assert any(c["id"] == "fx_data" for c in cats.json()["categories"])

        # Admin refresh requires JWT
        deny = await ac.post("/api/v1/directory/admin/reputation/refresh")
        assert deny.status_code == 401

        token = create_access_token("dir.admin@example.com", get_settings())
        headers = {"Authorization": f"Bearer {token}"}
        ref = await ac.post(
            "/api/v1/directory/admin/reputation/refresh",
            headers=headers,
        )
        assert ref.status_code == 200
        assert ref.json()["providers_updated"] >= 1

        patch = await ac.patch(
            f"/api/v1/directory/admin/providers/{provider_id}",
            headers=headers,
            json={
                "listing_summary": "Updated blurb for fintechs",
                "price_usdc_per_call": "0.003",
            },
        )
        assert patch.status_code == 200, patch.text
        assert patch.json()["listing_summary"] == "Updated blurb for fintechs"

    application.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_public_list_no_auth_needed(client: AsyncClient) -> None:
    r = await client.get("/api/v1/directory/providers")
    assert r.status_code == 200
    assert "items" in r.json()
