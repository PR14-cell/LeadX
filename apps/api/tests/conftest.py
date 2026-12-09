import os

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
from app.db.base import Base  # noqa: E402
from app.db.session import get_db_session  # noqa: E402
from app.main import create_app  # noqa: E402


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
