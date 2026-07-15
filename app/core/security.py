"""Authentication primitives: agent API-key + HMAC, and dashboard JWT."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import Settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Header names for machine clients
HEADER_API_KEY = "X-API-Key"
HEADER_TIMESTAMP = "X-Timestamp"
HEADER_SIGNATURE = "X-Signature"
HEADER_AGENT_ID = "X-Agent-Id"


def hash_api_key(raw_key: str) -> str:
    """Store only hashes of agent API keys."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_api_key() -> str:
    return secrets.token_urlsafe(32)


def generate_hmac_secret() -> str:
    return secrets.token_urlsafe(32)


def build_hmac_message(
    method: str,
    path: str,
    timestamp: str,
    body: bytes,
) -> bytes:
    """Canonical string for HMAC:

    METHOD\\nPATH\\nTIMESTAMP\\nSHA256(body)
    """
    body_hash = hashlib.sha256(body).hexdigest()
    message = f"{method.upper()}\n{path}\n{timestamp}\n{body_hash}"
    return message.encode("utf-8")


def sign_request(
    secret: str,
    method: str,
    path: str,
    timestamp: str,
    body: bytes = b"",
) -> str:
    """Produce hex HMAC-SHA256 signature for an agent request."""
    msg = build_hmac_message(method, path, timestamp, body)
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_hmac_signature(
    secret: str,
    method: str,
    path: str,
    timestamp: str,
    body: bytes,
    provided_signature: str,
) -> bool:
    expected = sign_request(secret, method, path, timestamp, body)
    return hmac.compare_digest(expected, provided_signature)


def is_timestamp_fresh(timestamp: str, tolerance_seconds: int) -> bool:
    """Reject replayed requests outside the allowed window."""
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    now = int(time.time())
    return abs(now - ts) <= tolerance_seconds


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_access_token(
    subject: str,
    settings: Settings,
    extra_claims: dict[str, Any] | None = None,
    expires_minutes: int | None = None,
) -> str:
    """Create a JWT for dashboard (human) users."""
    expire = datetime.now(UTC) + timedelta(
        minutes=expires_minutes or settings.jwt_access_token_expire_minutes
    )
    payload: dict[str, Any] = {
        "sub": subject,
        "exp": expire,
        "iat": datetime.now(UTC),
        "typ": "access",
        "aud": "dashboard",
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Decode and validate a dashboard JWT. Raises JWTError on failure."""
    return jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        audience="dashboard",
    )


class TokenValidationError(Exception):
    """Raised when a JWT is invalid or expired."""


def safe_decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    try:
        return decode_access_token(token, settings)
    except JWTError as exc:
        raise TokenValidationError(str(exc)) from exc
