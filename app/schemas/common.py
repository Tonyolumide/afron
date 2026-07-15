"""Shared API schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import EntityStatus


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MessageResponse(BaseModel):
    message: str


class HealthResponse(BaseModel):
    status: str = Field(description="overall | ok when healthy")
    app: str
    env: str
    version: str
    database: str = Field(description="ok | error")
    redis: str = Field(description="ok | error | skipped")
    timestamp: datetime


class TimestampSchema(ORMModel):
    created_at: datetime
    updated_at: datetime


class StatusSchema(ORMModel):
    status: EntityStatus


class ErrorResponse(BaseModel):
    detail: str
    request_id: str | None = None
    extra: dict[str, Any] | None = None
