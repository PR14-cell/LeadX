import os

import pytest
from redis import Redis
from sqlalchemy import create_engine, text

from app.core.config import Settings

pytestmark = pytest.mark.integration


@pytest.fixture
def integration_settings() -> Settings:
    if os.getenv("RUN_INTEGRATION_TESTS", "").lower() not in {"1", "true", "yes"}:
        pytest.skip("Set RUN_INTEGRATION_TESTS=1 to run live dependency checks")
    return Settings()


def test_postgresql_select_one(integration_settings: Settings) -> None:
    engine = create_engine(integration_settings.database_url.get_secret_value(), pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        engine.dispose()


def test_authenticated_redis_ping(integration_settings: Settings) -> None:
    client = Redis.from_url(
        integration_settings.redis_url.get_secret_value(),
        socket_connect_timeout=2,
        socket_timeout=2,
    )
    try:
        assert client.ping() is True
    finally:
        client.close()