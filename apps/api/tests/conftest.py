import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://healthcare_runtime:test-password@127.0.0.1:5432/healthcare_leads",
)
os.environ.setdefault("REDIS_URL", "redis://:test-password@127.0.0.1:6379/0")
os.environ.setdefault("APP_ENV", "test")

from app import models  # noqa: E402,F401
from app.core.config import Settings, get_settings  # noqa: E402
from app.core.rate_limit import reset_rate_limits  # noqa: E402
from app.core.security import create_access_token  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_db_session  # noqa: E402
from app.main import create_app  # noqa: E402
from app.repositories import auth as auth_repo  # noqa: E402
from app.schemas.auth import UserCreate  # noqa: E402
from app.services import auth as auth_service  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_rate_limit_state() -> None:
    reset_rate_limits()
    yield
    reset_rate_limits()


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        app_environment="test",
        database_url="postgresql+psycopg://healthcare_runtime:test-password@127.0.0.1:5432/healthcare_leads",
        redis_url="redis://:test-password@127.0.0.1:6379/0",
        discovery_cache_path=str(tmp_path / "discovery-cache.sqlite"),
    )


@pytest.fixture
def client(settings: Settings) -> TestClient:
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def practice_engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'practice-tests.sqlite'}")

    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(connection, _record) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def practice_client(settings: Settings, practice_engine) -> TestClient:
    app = create_app(settings)

    def override_session():
        with Session(practice_engine, autoflush=False, expire_on_commit=False) as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def issue_auth_headers(
    practice_engine,
    settings: Settings,
    *,
    role: str = "admin",
    email: str | None = None,
) -> dict[str, str]:
    user_email = email or f"{role}-{uuid.uuid4().hex[:8]}@leadx.test"
    with Session(practice_engine) as session:
        auth_service.ensure_system_roles(session)
        existing = auth_repo.get_user_by_email(session, user_email)
        if existing is None:
            auth_service.create_user(
                session,
                UserCreate(
                    email=user_email,
                    password="TestPassword123!",
                    roles=[role],
                ),
            )
            session.commit()
        token_resp = auth_service.authenticate_user(
            session,
            email=user_email,
            password="TestPassword123!",
            settings=settings,
        )
        session.commit()
    return {"Authorization": f"Bearer {token_resp.access_token}"}


@pytest.fixture
def auth_client(settings: Settings, practice_engine) -> TestClient:
    app = create_app(settings)

    def override_session():
        with Session(practice_engine, autoflush=False, expire_on_commit=False) as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    headers = issue_auth_headers(practice_engine, settings, role="admin")
    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as test_client:
        test_client.headers.update(headers)
        yield test_client
    app.dependency_overrides.clear()


__all__ = ["issue_auth_headers", "create_access_token"]
