"""Scaffold tests: health endpoints respond correctly."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_liveness(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_health_check_responds(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] in {"ok", "degraded"}
    assert body["database"] == "ok"
    assert body["redis"] in {"ok", "skipped", "error"}
    assert "version" in body
    assert "app" in body
    assert "timestamp" in body


@pytest.mark.asyncio
async def test_health_returns_request_id_header(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/health/live",
        headers={"X-Request-Id": "test-request-id-123"},
    )
    assert response.status_code == 200
    assert response.headers.get("X-Request-Id") == "test-request-id-123"


@pytest.mark.asyncio
async def test_root(client: AsyncClient) -> None:
    response = await client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert "health" in body
    assert body["health"] == "/api/v1/health"
