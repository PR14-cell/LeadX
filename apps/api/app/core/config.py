import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

_API_ROOT = Path(__file__).resolve().parents[2]
_REPOSITORY_ROOT = _API_ROOT.parent.parent
_ENV_FILE = next(
    (
        candidate
        for candidate in (_API_ROOT / ".env", _REPOSITORY_ROOT / ".env")
        if candidate.is_file()
    ),
    _API_ROOT / ".env",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
        hide_input_in_errors=True,
    )

    app_name: str = "LeadX Clinical Intelligence API"
    app_version: str = "0.1.0"
    app_environment: Literal["development", "test", "production"] = Field(
        default="development", validation_alias="APP_ENV"
    )
    standalone_mode: bool = Field(default=False, validation_alias="STANDALONE_MODE")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    database_bootstrap_user: str = Field(default="healthcare_app", validation_alias="POSTGRES_USER")
    database_runtime_user: str = Field(
        default="healthcare_runtime", validation_alias="POSTGRES_APP_USER"
    )
    database_url: SecretStr
    redis_url: SecretStr
    jwt_secret: SecretStr | None = None
    jwt_issuer: str = "leadx"
    access_token_ttl_minutes: int = Field(default=30, ge=1, le=1440)
    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_max_overflow: int = Field(default=5, ge=0, le=50)
    cache_npi_provider_days: int = Field(default=30, ge=1, le=365)
    cache_practice_days: int = Field(default=14, ge=1, le=365)
    cache_facility_days: int = Field(default=30, ge=1, le=365)
    cache_employee_days: int = Field(default=14, ge=1, le=365)
    cache_website_technology_days: int = Field(default=30, ge=1, le=365)
    cache_contact_verification_days: int = Field(default=14, ge=1, le=90)
    cache_raw_response_days: int = Field(default=7, ge=1, le=90)
    research_request_timeout_seconds: int = Field(default=10, ge=1, le=60)
    research_max_response_bytes: int = Field(default=2_000_000, ge=1024, le=20_000_000)
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )
    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-2.5-flash", validation_alias="GEMINI_MODEL")
    gemini_escalation_model: str = Field(
        default="gemini-2.5-pro", validation_alias="GEMINI_ESCALATION_MODEL"
    )
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4o-mini", validation_alias="OPENAI_MODEL")
    openai_escalation_model: str = Field(
        default="gpt-4o", validation_alias="OPENAI_ESCALATION_MODEL"
    )
    adaptive_early_stop_confidence: float = Field(
        default=86.0, ge=50.0, le=99.0, validation_alias="ADAPTIVE_EARLY_STOP_CONFIDENCE"
    )
    openai_base_url: str = Field(
        default="https://api.openai.com/v1", validation_alias="OPENAI_BASE_URL"
    )
    google_maps_api_key: SecretStr | None = Field(
        default=None, validation_alias="GOOGLE_MAPS_API_KEY"
    )
    npi_registry_url: str = Field(
        default="https://npiregistry.cms.hhs.gov/api/", validation_alias="NPI_REGISTRY_URL"
    )
    discovery_cache_path: str = Field(
        default=str(_API_ROOT / ".cache" / "discovery_cache.sqlite"),
        validation_alias="DISCOVERY_CACHE_PATH",
    )
    vault_master_key: SecretStr | None = Field(
        default=None, validation_alias="VAULT_MASTER_KEY"
    )
    discovery_cache_ttl_hours: int = Field(
        default=168, ge=1, le=8760, validation_alias="DISCOVERY_CACHE_TTL_HOURS"
    )
    outbound_api_max_concurrency: int = Field(
        default=2, ge=1, le=10, validation_alias="OUTBOUND_API_MAX_CONCURRENCY"
    )
    outbound_web_max_concurrency: int = Field(
        default=1, ge=1, le=6, validation_alias="OUTBOUND_WEB_MAX_CONCURRENCY"
    )
    outbound_min_delay_ms: int = Field(
        default=350, ge=0, le=10000, validation_alias="OUTBOUND_MIN_DELAY_MS"
    )
    outbound_jitter_ms: int = Field(
        default=250, ge=0, le=10000, validation_alias="OUTBOUND_JITTER_MS"
    )
    outbound_max_retries: int = Field(
        default=2, ge=0, le=5, validation_alias="OUTBOUND_MAX_RETRIES"
    )
    outbound_circuit_failures: int = Field(
        default=3, ge=1, le=20, validation_alias="OUTBOUND_CIRCUIT_FAILURES"
    )
    outbound_circuit_cooldown_sec: int = Field(
        default=120, ge=10, le=3600, validation_alias="OUTBOUND_CIRCUIT_COOLDOWN_SEC"
    )
    enable_browser_enrichment: bool = Field(
        default=False, validation_alias="ENABLE_BROWSER_ENRICHMENT"
    )
    browser_ws_endpoint: str | None = Field(
        default=None, validation_alias="BROWSER_WS_ENDPOINT"
    )
    browser_inspect_timeout_sec: int = Field(
        default=10, ge=3, le=30, validation_alias="BROWSER_INSPECT_TIMEOUT_SEC"
    )
    google_places_daily_quota: int = Field(
        default=500, ge=0, le=100000, validation_alias="GOOGLE_PLACES_DAILY_QUOTA"
    )
    rdap_lookup_enabled: bool = Field(
        default=True, validation_alias="RDAP_LOOKUP_ENABLED"
    )
    auth_cookie_name: str = Field(
        default="leadx_access_token", validation_alias="AUTH_COOKIE_NAME"
    )
    auth_cookie_secure: bool | None = Field(
        default=None, validation_alias="AUTH_COOKIE_SECURE"
    )
    trust_proxy_headers: bool = Field(
        default=False, validation_alias="TRUST_PROXY_HEADERS"
    )
    rate_limit_auth_per_minute: int = Field(
        default=15, ge=1, le=500, validation_alias="RATE_LIMIT_AUTH_PER_MINUTE"
    )
    rate_limit_discovery_per_minute: int = Field(
        default=30, ge=1, le=500, validation_alias="RATE_LIMIT_DISCOVERY_PER_MINUTE"
    )

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        try:
            parsed = make_url(value.get_secret_value())
        except (ArgumentError, TypeError, ValueError) as error:
            raise ValueError("DATABASE_URL must be a valid SQLAlchemy URL") from error

        if parsed.drivername == "sqlite":
            return value
        if parsed.drivername != "postgresql+psycopg" or not parsed.host or not parsed.database:
            raise ValueError("DATABASE_URL must target PostgreSQL using the psycopg 3 driver")
        return value

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: SecretStr) -> SecretStr:
        try:
            parsed = urlsplit(value.get_secret_value())
            password = parsed.password
        except ValueError as error:
            raise ValueError("REDIS_URL must be a valid Redis URL") from error

        if parsed.scheme not in {"redis", "rediss"} or not parsed.hostname or not password:
            raise ValueError("REDIS_URL must include a Redis host and an authentication password")
        return value

    @field_validator("jwt_secret")
    @classmethod
    def validate_jwt_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 characters")
        return value

    @model_validator(mode="before")
    @classmethod
    def apply_standalone_defaults(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        updated = dict(data)
        if "app_environment" in updated and updated["app_environment"] is not None:
            updated["APP_ENV"] = updated["app_environment"]
        if "standalone_mode" in updated and updated["standalone_mode"] is not None:
            raw_flag = updated["standalone_mode"]
            updated["STANDALONE_MODE"] = raw_flag
        elif "STANDALONE_MODE" in updated and updated["STANDALONE_MODE"] is not None:
            raw_flag = updated["STANDALONE_MODE"]
        else:
            raw_flag = os.environ.get("STANDALONE_MODE") or ""
        is_standalone = str(raw_flag).strip().lower() in {"1", "true", "yes", "on"}
        if is_standalone:
            if not (updated.get("database_url") or updated.get("DATABASE_URL")):
                cache_raw = (
                    updated.get("discovery_cache_path")
                    or updated.get("DISCOVERY_CACHE_PATH")
                    or os.environ.get("DISCOVERY_CACHE_PATH")
                    or str(_API_ROOT / ".cache" / "discovery_cache.sqlite")
                )
                sqlite_app_path = (Path(str(cache_raw)).parent / "leadx_app.sqlite").as_posix()
                updated["database_url"] = f"sqlite:///{sqlite_app_path}"
            if not (updated.get("redis_url") or updated.get("REDIS_URL")):
                updated["redis_url"] = "redis://:standalone-disabled@127.0.0.1:6379/0"
        return updated

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins_input(cls, raw: Any) -> Any:
        if isinstance(raw, str):
            trimmed = raw.strip()
            if not trimmed:
                return ["http://localhost:3000"]
            if trimmed.startswith("["):
                return json.loads(trimmed)
            return [item.strip() for item in trimmed.split(",") if item.strip()]
        return raw

    @field_validator("cors_origins")
    @classmethod
    def validate_cors_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            if origin == "*":
                continue
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.netloc
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
                or parsed.username
                or parsed.password
            ):
                raise ValueError(
                    "CORS_ORIGINS entries must be HTTP(S) origins without credentials or paths"
                )
        return [origin.rstrip("/") for origin in origins]

    @model_validator(mode="after")
    def validate_database_role_separation(self) -> "Settings":
        if self.app_environment == "production" and "*" in self.cors_origins:
            raise ValueError("Wildcard '*' in CORS_ORIGINS is disallowed in production")
        if (
            self.app_environment == "production"
            and not self.standalone_mode
            and self.jwt_secret is None
        ):
            raise ValueError("JWT_SECRET is required in production when STANDALONE_MODE is false")
        parsed = make_url(self.database_url.get_secret_value())
        if self.standalone_mode:
            if parsed.drivername != "sqlite":
                sqlite_app_path = (
                    Path(self.discovery_cache_path).parent / "leadx_app.sqlite"
                ).as_posix()
                self.database_url = SecretStr(f"sqlite:///{sqlite_app_path}")
            return self
        if parsed.drivername != "postgresql+psycopg" or not parsed.host or not parsed.database:
            raise ValueError("DATABASE_URL must target PostgreSQL using the psycopg 3 driver")
        database_username = parsed.username
        if self.database_runtime_user == self.database_bootstrap_user:
            raise ValueError("POSTGRES_APP_USER must differ from POSTGRES_USER")
        if database_username != self.database_runtime_user:
            raise ValueError("DATABASE_URL must use POSTGRES_APP_USER")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
