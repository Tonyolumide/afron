"""Environment-based application settings via pydantic-settings."""

from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_database_url(url: str) -> str:
    """Make hosted Postgres URLs work with SQLAlchemy async + asyncpg.

    Railway / Heroku / Neon often inject:
      postgresql://...  or  postgres://...
    We need:
      postgresql+asyncpg://...
    and SSL for non-local hosts.
    """
    if not url:
        return url
    raw = url.strip()

    # Railway / standard Postgres schemes → asyncpg
    if raw.startswith("postgres://"):
        raw = "postgresql+asyncpg://" + raw[len("postgres://") :]
    elif raw.startswith("postgresql://") and not raw.startswith("postgresql+"):
        raw = "postgresql+asyncpg://" + raw[len("postgresql://") :]
    elif raw.startswith("postgresql+psycopg2://"):
        raw = "postgresql+asyncpg://" + raw[len("postgresql+psycopg2://") :]
    elif raw.startswith("postgresql+psycopg://"):
        raw = "postgresql+asyncpg://" + raw[len("postgresql+psycopg://") :]

    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    is_local = host in {"localhost", "127.0.0.1", "postgres", ""}

    # Ensure SSL for remote DBs (Railway public proxy requires it)
    if not is_local and parsed.scheme.startswith("postgresql"):
        q = dict(parse_qsl(parsed.query, keep_blank_values=True))
        # asyncpg accepts ssl=true / require via query in many setups
        if "ssl" not in q and "sslmode" not in q:
            q["ssl"] = "require"
        raw = urlunparse(parsed._replace(query=urlencode(q)))

    return raw


class Settings(BaseSettings):
    """All configuration is loaded from environment variables (or .env).

    Secrets are never hardcoded — populate via environment / secrets manager.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application ---
    app_env: Literal["dev", "staging", "prod"] = Field(default="dev", alias="APP_ENV")
    app_name: str = Field(default="Afron", alias="APP_NAME")
    app_debug: bool = Field(default=False, alias="APP_DEBUG")
    app_host: str = Field(default="0.0.0.0", alias="APP_HOST")
    app_port: int = Field(default=8000, alias="APP_PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_json: bool = Field(default=False, alias="LOG_JSON")

    # --- Database ---
    # Railway injects DATABASE_URL when Postgres is linked (often postgresql://...).
    # Normalized to postgresql+asyncpg:// in the validator below.
    database_url: str = Field(
        default="postgresql+asyncpg://bridge:bridge@localhost:5432/agent_bridge",
        alias="DATABASE_URL",
    )
    database_echo: bool = Field(default=False, alias="DATABASE_ECHO")

    # --- Redis / rate limiting ---
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    rate_limit_requests: int = Field(default=120, alias="RATE_LIMIT_REQUESTS")
    rate_limit_window_seconds: int = Field(default=60, alias="RATE_LIMIT_WINDOW_SECONDS")

    # --- Agent auth (API key + HMAC) ---
    agent_hmac_timestamp_tolerance_seconds: int = Field(
        default=300,
        alias="AGENT_HMAC_TIMESTAMP_TOLERANCE_SECONDS",
    )

    # --- Dashboard JWT ---
    jwt_secret_key: str = Field(
        default="change-me-use-a-long-random-secret-in-prod",
        alias="JWT_SECRET_KEY",
    )
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_access_token_expire_minutes: int = Field(
        default=60,
        alias="JWT_ACCESS_TOKEN_EXPIRE_MINUTES",
    )

    # --- CORS (frontend Vite default ports) ---
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000",
        alias="CORS_ORIGINS",
    )

    # --- x402 settlement (Base Sepolia defaults — NO mainnet funds) ---
    # MAINNET SWAP: set X402_NETWORK=eip155:8453 and X402_USDC_ADDRESS to mainnet USDC.
    # See app/services/settlement/chains/base_evm.py for the full swap checklist.
    x402_network: str = Field(default="eip155:84532", alias="X402_NETWORK")
    x402_chain_id: int = Field(default=84532, alias="X402_CHAIN_ID")
    x402_usdc_address: str = Field(
        default="0x036CbD53842c5426634e7929541eC2318f3dCF7e",
        alias="X402_USDC_ADDRESS",
    )
    x402_rpc_url: str = Field(default="https://sepolia.base.org", alias="X402_RPC_URL")
    x402_pay_to_address: str = Field(
        default="0x0000000000000000000000000000000000000001",
        alias="X402_PAY_TO_ADDRESS",
    )
    # Buyer key for client-side payments (never commit real keys)
    x402_signer_private_key: str = Field(default="", alias="X402_SIGNER_PRIVATE_KEY")
    # Facilitator gas-payer key for on-chain settle (empty = simulate only)
    x402_facilitator_private_key: str = Field(
        default="",
        alias="X402_FACILITATOR_PRIVATE_KEY",
    )
    x402_submit_onchain: bool = Field(default=False, alias="X402_SUBMIT_ONCHAIN")
    # Optional remote facilitator; empty = use local/mock facilitator
    x402_facilitator_url: str = Field(default="", alias="X402_FACILITATOR_URL")
    # Default price for demo gated resource (atomic USDC, 6 decimals): 0.01 USDC
    x402_default_price_atomic: str = Field(
        default="10000",
        alias="X402_DEFAULT_PRICE_ATOMIC",
    )
    x402_usdc_eip712_name: str = Field(default="USDC", alias="X402_USDC_EIP712_NAME")
    x402_usdc_eip712_version: str = Field(default="2", alias="X402_USDC_EIP712_VERSION")

    # --- Compliance (mock providers only until legal review) ---
    # DO NOT set real BVN/NIN/sanctions API keys until counsel approves design.
    compliance_policy_version: str = Field(
        default="compliance-policy-v0.1-mock",
        alias="COMPLIANCE_POLICY_VERSION",
    )
    # Require provider onboarding CLEARED before settlement authorization
    compliance_require_provider_cleared: bool = Field(
        default=True,
        alias="COMPLIANCE_REQUIRE_PROVIDER_CLEARED",
    )
    # Transaction-pattern checks: risk_score thresholds (0–100)
    # Flag for async review when score >= flag threshold (does NOT block payment)
    compliance_pattern_flag_threshold: int = Field(
        default=40,
        alias="COMPLIANCE_PATTERN_FLAG_THRESHOLD",
    )
    # Auto-block agent (and future txs) when score >= block threshold
    compliance_pattern_auto_block_threshold: int = Field(
        default=85,
        alias="COMPLIANCE_PATTERN_AUTO_BLOCK_THRESHOLD",
    )
    # Volume spike: count of txs in window that triggers elevated risk
    compliance_volume_spike_count: int = Field(
        default=50,
        alias="COMPLIANCE_VOLUME_SPIKE_COUNT",
    )
    compliance_volume_spike_window_seconds: int = Field(
        default=300,
        alias="COMPLIANCE_VOLUME_SPIKE_WINDOW_SECONDS",
    )
    # Provider age under this many seconds is treated as "newly registered"
    compliance_new_provider_max_age_seconds: int = Field(
        default=86400,
        alias="COMPLIANCE_NEW_PROVIDER_MAX_AGE_SECONDS",
    )
    # Mock provider behaviour: pass | fail | review (for demos/tests)
    compliance_mock_identity_mode: str = Field(
        default="pass",
        alias="COMPLIANCE_MOCK_IDENTITY_MODE",
    )
    compliance_mock_sanctions_mode: str = Field(
        default="pass",
        alias="COMPLIANCE_MOCK_SANCTIONS_MODE",
    )

    # --- NGN bridge (mock off-ramp until licensed partner) ---
    bridge_auto_submit: bool = Field(
        default=True,
        alias="BRIDGE_AUTO_SUBMIT",
        description="When provider prefers auto_convert_ngn, submit off-ramp immediately",
    )
    bridge_max_retries: int = Field(default=5, alias="BRIDGE_MAX_RETRIES")
    bridge_retry_base_seconds: int = Field(default=60, alias="BRIDGE_RETRY_BASE_SECONDS")
    bridge_retry_max_seconds: int = Field(default=3600, alias="BRIDGE_RETRY_MAX_SECONDS")
    # success | fail | delayed
    bridge_mock_offramp_mode: str = Field(default="success", alias="BRIDGE_MOCK_OFFRAMP_MODE")
    bridge_mock_fx_rate: float = Field(
        default=1600.0,
        alias="BRIDGE_MOCK_FX_RATE",
        description="Stub NGN per 1 USDC (not a live market rate)",
    )
    # If true, ACCEPTED (non-final) keeps payout pending until poll
    bridge_require_final_status: bool = Field(
        default=False,
        alias="BRIDGE_REQUIRE_FINAL_STATUS",
    )

    # --- Directory / Agent.market ---
    directory_cache_ttl_seconds: int = Field(
        default=60,
        alias="DIRECTORY_CACHE_TTL_SECONDS",
    )
    # Hourly reputation recompute (3600); min 60 enforced in scheduler
    directory_reputation_interval_seconds: int = Field(
        default=3600,
        alias="DIRECTORY_REPUTATION_INTERVAL_SECONDS",
    )
    directory_reputation_run_on_startup: bool = Field(
        default=False,
        alias="DIRECTORY_REPUTATION_RUN_ON_STARTUP",
    )
    directory_scheduler_enabled: bool = Field(
        default=True,
        alias="DIRECTORY_SCHEDULER_ENABLED",
    )

    # --- Dashboard / frontend ---
    # Optional shared gate for /auth/dashboard/login (empty = open in dev)
    dashboard_access_code: str = Field(default="", alias="DASHBOARD_ACCESS_CODE")

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        return value.upper()

    @field_validator("database_url")
    @classmethod
    def normalize_db_url(cls, value: str) -> str:
        return normalize_database_url(value)

    @property
    def is_prod(self) -> bool:
        return self.app_env == "prod"

    @property
    def cors_origin_list(self) -> list[str]:
        if not self.cors_origins.strip():
            return []
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def alembic_database_url(self) -> str:
        """Alembic uses the same async URL; env.py configures async migrations."""
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
