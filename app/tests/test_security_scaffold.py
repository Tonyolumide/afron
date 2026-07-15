"""Scaffold tests: auth helpers work (no business endpoints yet)."""

from __future__ import annotations

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    generate_api_key,
    hash_api_key,
    safe_decode_access_token,
    sign_request,
    verify_hmac_signature,
)


def test_hmac_roundtrip() -> None:
    secret = "test-hmac-secret"
    sig = sign_request(secret, "POST", "/api/v1/payments", "1710000000", b'{"a":1}')
    assert verify_hmac_signature(
        secret, "POST", "/api/v1/payments", "1710000000", b'{"a":1}', sig
    )
    assert not verify_hmac_signature(
        secret, "POST", "/api/v1/payments", "1710000000", b'{"a":2}', sig
    )


def test_api_key_hash_stable() -> None:
    key = generate_api_key()
    assert hash_api_key(key) == hash_api_key(key)
    assert len(hash_api_key(key)) == 64


def test_jwt_roundtrip() -> None:
    get_settings.cache_clear()
    settings = get_settings()
    token = create_access_token("admin@example.com", settings, extra_claims={"role": "admin"})
    payload = safe_decode_access_token(token, settings)
    assert payload["sub"] == "admin@example.com"
    assert payload["aud"] == "dashboard"
    assert payload["role"] == "admin"
