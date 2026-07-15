"""Dashboard (human) authentication.

Batch 1 established JWT for dashboard users. This endpoint mints a token for
partner/ops login. Production should replace email-only minting with SSO / IdP;
the JWT shape (aud=dashboard) stays the same for the frontend.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, EmailStr, Field

from app.core.dependencies import CurrentDashboardUserDep, SettingsDep
from app.core.security import create_access_token

router = APIRouter(prefix="/auth", tags=["auth"])


class DashboardLoginRequest(BaseModel):
    email: EmailStr
    access_code: str | None = Field(
        default=None,
        description="Optional gate when DASHBOARD_ACCESS_CODE is set",
    )
    role: str = Field(default="partner", pattern="^(partner|compliance|admin)$")


class DashboardLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    email: str
    role: str


@router.post("/dashboard/login", response_model=DashboardLoginResponse)
async def dashboard_login(
    body: DashboardLoginRequest,
    settings: SettingsDep,
) -> DashboardLoginResponse:
    """Issue a dashboard JWT for partner/compliance operators."""
    expected = (settings.dashboard_access_code or "").strip()
    if expected:
        if not body.access_code or body.access_code != expected:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid access code",
            )

    token = create_access_token(
        subject=str(body.email).lower(),
        settings=settings,
        extra_claims={"role": body.role, "email": str(body.email).lower()},
    )
    return DashboardLoginResponse(
        access_token=token,
        expires_in_minutes=settings.jwt_access_token_expire_minutes,
        email=str(body.email).lower(),
        role=body.role,
    )


@router.get("/dashboard/me")
async def dashboard_me(user: CurrentDashboardUserDep) -> dict[str, Any]:
    """Return claims for the current dashboard JWT."""
    return {
        "sub": user.get("sub"),
        "email": user.get("email") or user.get("sub"),
        "role": user.get("role", "partner"),
        "typ": user.get("typ"),
        "aud": user.get("aud"),
    }
