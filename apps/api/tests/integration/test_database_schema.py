import os

import pytest
from sqlalchemy import create_engine, inspect, text

from app import models  # noqa: F401
from app.core.config import Settings
from app.db.base import Base

pytestmark = pytest.mark.integration


@pytest.fixture
def postgres_schema_engine():
    if os.getenv("RUN_INTEGRATION_TESTS", "").lower() not in {"1", "true", "yes"}:
        pytest.skip("Set RUN_INTEGRATION_TESTS=1 to run live PostgreSQL schema checks")
    settings = Settings()
    engine = create_engine(settings.database_url.get_secret_value(), pool_pre_ping=True)
    if engine.dialect.name != "postgresql":
        engine.dispose()
        pytest.skip("PostgreSQL schema checks require a PostgreSQL DATABASE_URL")
    try:
        yield engine
    finally:
        engine.dispose()


def test_postgresql_schema_revision_types_extension_and_indexes(postgres_schema_engine) -> None:
    inspector = inspect(postgres_schema_engine)
    assert set(Base.metadata.tables).issubset(inspector.get_table_names())

    with postgres_schema_engine.connect() as connection:
        revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
        vector_enabled = connection.scalar(
            text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
        )

    assert revision == "0004_password_recovery_codes"
    assert vector_enabled is True

    practice_columns = {
        column["name"]: column["type"] for column in inspector.get_columns("practices")
    }
    assert practice_columns["id"].__class__.__name__.lower() == "uuid"
    assert practice_columns["ownership_information"].__class__.__name__.lower() == "json"

    indexes = {index["name"]: index for index in inspector.get_indexes("practices")}
    for index_name in (
        "uq_practices_normalized_domain",
        "uq_practices_name_phone",
        "uq_practices_name_without_contact",
    ):
        assert indexes[index_name]["unique"] is True
        assert indexes[index_name]["dialect_options"].get("postgresql_where") is not None
