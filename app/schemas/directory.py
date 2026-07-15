"""Directory API schemas."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class DirectoryListResponse(BaseModel):
    items: list[dict[str, Any]]
    count: int
    offset: int
    limit: int
    filters: dict[str, Any]
    categories: list[str]
    cache: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class ProviderListingUpdate(BaseModel):
    category: str | None = None
    price_usdc_per_call: Decimal | None = None
    resource_url: str | None = None
    is_listed: bool | None = None
    listing_summary: str | None = None
    description: str | None = None


class ReputationRefreshResponse(BaseModel):
    providers_updated: int
    message: str
