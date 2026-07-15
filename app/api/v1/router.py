"""Aggregate API v1 routers."""

from fastapi import APIRouter

from app.api.v1 import (
    admin_compliance,
    admin_ops,
    auth,
    bridge,
    directory,
    health,
    public,
    x402,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(public.router)
api_v1_router.include_router(x402.router)
api_v1_router.include_router(admin_compliance.router)
api_v1_router.include_router(bridge.router)
api_v1_router.include_router(directory.router)
api_v1_router.include_router(admin_ops.router)
