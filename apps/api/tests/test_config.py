import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_invalid_database_url_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(database_url="not-a-postgresql-url", redis_url="redis://:test@localhost:6379/0")


def test_invalid_redis_url_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+psycopg://runtime:test@localhost:5432/leads",
            redis_url="redis://localhost:6379/0",
        )


def test_app_environment_alias_is_respected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://healthcare_runtime:test@localhost:5432/leads",
        redis_url="redis://:test@localhost:6379/0",
    )
    assert settings.app_environment == "test"


def test_database_url_cannot_use_bootstrap_role() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+psycopg://healthcare_app:admin-password@localhost:5432/leads",
            redis_url="redis://:test@localhost:6379/0",
        )


def test_runtime_role_must_differ_from_bootstrap_role() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_bootstrap_user="healthcare_runtime",
            database_runtime_user="healthcare_runtime",
            database_url="postgresql+psycopg://healthcare_runtime:test@localhost:5432/leads",
            redis_url="redis://:test@localhost:6379/0",
        )


def test_missing_connection_urls_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_invalid_cors_origin_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(
            database_url="postgresql+psycopg://runtime:test@localhost:5432/leads",
            redis_url="redis://:test@localhost:6379/0",
            cors_origins=["https://example.test/path"],
        )


def test_standalone_mode_boots_without_external_postgres_or_redis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setenv("STANDALONE_MODE", "true")
    monkeypatch.setenv("CORS_ORIGINS", "https://leadx.example.com,http://localhost:3000")

    s = Settings(_env_file=None)
    assert s.standalone_mode is True
    assert s.cors_origins == ["https://leadx.example.com", "http://localhost:3000"]


def test_cors_origins_accepts_json_wildcard_and_empty_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STANDALONE_MODE", "true")
    monkeypatch.setenv("CORS_ORIGINS", "*")
    assert Settings(_env_file=None).cors_origins == ["*"]

    monkeypatch.setenv("CORS_ORIGINS", '["https://app.leadx.example"]')
    assert Settings(_env_file=None).cors_origins == ["https://app.leadx.example"]

    monkeypatch.setenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://192.168.1.50:3000,http://dockge.lan:3000,https://leadx.trycloudflare.com",
    )
    assert Settings(_env_file=None).cors_origins == [
        "http://localhost:3000",
        "http://192.168.1.50:3000",
        "http://dockge.lan:3000",
        "https://leadx.trycloudflare.com",
    ]

    monkeypatch.setenv(
        "CORS_ORIGINS",
        '["http://localhost:3000","http://192.168.1.50:3000","http://dockge.lan:3000"]',
    )
    assert Settings(_env_file=None).cors_origins == [
        "http://localhost:3000",
        "http://192.168.1.50:3000",
        "http://dockge.lan:3000",
    ]

    monkeypatch.setenv("CORS_ORIGINS", "")
    assert Settings(_env_file=None).cors_origins == ["http://localhost:3000"]


def test_fullstack_production_requires_explicit_jwt_secret(monkeypatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValidationError, match="JWT_SECRET is required"):
        Settings(
            _env_file=None,
            app_environment="production",
            standalone_mode=False,
            database_url="postgresql+psycopg://healthcare_runtime:test@localhost:5432/leads",
            redis_url="redis://:test@localhost:6379/0",
            cors_origins=["https://leadx.example.com"],
        )


def test_fullstack_production_accepts_explicit_jwt_secret() -> None:
    settings = Settings(
        app_environment="production",
        standalone_mode=False,
        jwt_secret="x" * 48,
        database_url="postgresql+psycopg://healthcare_runtime:test@localhost:5432/leads",
        redis_url="redis://:test@localhost:6379/0",
        cors_origins=["https://leadx.example.com"],
    )
    assert settings.jwt_secret is not None
