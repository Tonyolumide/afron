"""Pytest fixtures for scaffold tests (SQLite async + optional Postgres)."""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure settings load before app import
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("APP_DEBUG", "true")
os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-not-for-production")
os.environ.setdefault(
    "DATABASE_URL",
    "sqlite+aiosqlite:///:memory:",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("LOG_LEVEL", "WARNING")
os.environ.setdefault("LOG_JSON", "true")
os.environ.setdefault("DIRECTORY_SCHEDULER_ENABLED", "false")
os.environ.setdefault("DIRECTORY_REPUTATION_RUN_ON_STARTUP", "false")

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_db_session
from app.main import create_app

# Import models so metadata is registered
import app.models  # noqa: F401, E402


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest_asyncio.fixture
async def db_engine():
    """Shared in-memory SQLite async engine for unit-level scaffold tests."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Point the app global session factory at this same engine (not a new :memory:)
    from app.db import session as session_mod

    session_mod._engine = engine  # noqa: SLF001
    session_mod._session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    try:
        yield engine
    finally:
        await engine.dispose()
        session_mod._engine = None  # noqa: SLF001
        session_mod._session_factory = None  # noqa: SLF001


@pytest_asyncio.fixture
async def db_session(db_engine) -> AsyncGenerator[AsyncSession, None]:
    factory = async_sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    async with factory() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def client(db_engine) -> AsyncGenerator[AsyncClient, None]:
    """HTTP client against the app with DB overridden to the test engine."""
    get_settings.cache_clear()
    application = create_app()

    factory = async_sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async def _override_db() -> AsyncGenerator[AsyncSession, None]:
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

    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    application.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.fixture
def postgres_url() -> str | None:
    """Optional real Postgres URL for migration tests."""
    return os.environ.get("TEST_DATABASE_URL")
