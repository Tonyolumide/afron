"""Provider schemas (scaffold)."""

from app.core.enums import EntityStatus
from app.schemas.common import ORMModel, StatusSchema, TimestampSchema


class ProviderRead(TimestampSchema, StatusSchema):
    id: str
    name: str
    slug: str
    description: str | None
    status: EntityStatus


class ProviderCreate(ORMModel):
    name: str
    slug: str
    description: str | None = None
    settlement_config: str | None = None
