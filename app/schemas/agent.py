"""Agent schemas (scaffold — no business endpoints yet)."""

from app.core.enums import EntityStatus
from app.schemas.common import ORMModel, StatusSchema, TimestampSchema


class AgentRead(TimestampSchema, StatusSchema):
    id: str
    name: str
    principal_ref: str | None
    is_active: bool
    description: str | None
    status: EntityStatus


class AgentCreate(ORMModel):
    name: str
    principal_ref: str | None = None
    description: str | None = None
