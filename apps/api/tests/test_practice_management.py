from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from alembic.config import Config
from app.db.session import get_db_session
from app.models import AuditEvent, Location, Practice, Specialty


def practice_payload(name: str, *, website: str | None = None, phone: str | None = None) -> dict:
    return {
        "practice_name": name,
        "website_url": website,
        "main_phone": phone,
        "first_discovered_at": "2026-01-01T00:00:00Z",
    }


def make_practice(name: str, domain: str | None) -> Practice:
    return Practice(
        practice_name=name,
        normalized_name=name.casefold(),
        website_url=f"https://{domain}" if domain else None,
        normalized_domain=domain,
        first_discovered_at=datetime.now(UTC),
    )


def test_practice_crud_persists_across_requests_and_audits(
    practice_client, practice_engine
) -> None:
    created = practice_client.post(
        "/api/v1/entities/practices",
        json=practice_payload(
            "Northside Family Clinic",
            website="https://www.northside.example/about",
            phone="(555) 123-4567",
        ),
    )
    assert created.status_code == 201
    created_body = created.json()
    practice_id = created_body["id"]
    assert created_body["normalized_name"] == "northside family clinic"
    assert created_body["normalized_domain"] == "northside.example"
    assert created_body["normalized_phone"] == "15551234567"

    fetched = practice_client.get(f"/api/v1/entities/practices/{practice_id}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == practice_id

    updated = practice_client.patch(
        f"/api/v1/entities/practices/{practice_id}",
        json={"verification_status": "verified", "description": "Primary care"},
    )
    assert updated.status_code == 200
    assert updated.json()["verification_status"] == "verified"
    assert updated.json()["description"] == "Primary care"

    archived = practice_client.delete(f"/api/v1/entities/practices/{practice_id}")
    assert archived.status_code == 204
    fetched_again = practice_client.get(f"/api/v1/entities/practices/{practice_id}")
    assert fetched_again.json()["status"] == "archived"

    with Session(practice_engine) as session:
        events = session.scalars(
            select(AuditEvent).where(AuditEvent.target_id == practice_id)
        ).all()
    assert {event.action for event in events} == {
        "practice.created",
        "practice.updated",
        "practice.archived",
    }


def test_practice_filtering_sorting_and_pagination(practice_client, practice_engine) -> None:
    with Session(practice_engine) as session:
        specialty = Specialty(
            canonical_name="Family Medicine",
            normalized_name="family medicine",
        )
        session.add(specialty)
        session.commit()
        specialty_id = specialty.id

    alpha = practice_client.post(
        "/api/v1/entities/practices",
        json={
            **practice_payload("Alpha Clinic", website="https://alpha.example"),
            "specialty_ids": [str(specialty_id)],
            "verification_status": "verified",
        },
    ).json()
    practice_client.post(
        "/api/v1/entities/practices",
        json=practice_payload("Bravo Clinic", website="https://bravo.example"),
    )
    practice_client.post(
        "/api/v1/entities/practices",
        json=practice_payload("Charlie Clinic", website="https://charlie.example"),
    )

    with Session(practice_engine) as session:
        location = Location(
            practice_id=UUID(alpha["id"]),
            facility_name="Alpha Main",
            normalized_name="alpha main",
            address_line_1="1 Main Street",
            normalized_address="1 main street",
            city="Lakeview",
            state="TX",
            zip_code="75000",
            country="US",
            first_discovered_at=datetime.now(UTC),
        )
        session.add(location)
        session.commit()
        location_id = location.id

    page = practice_client.get(
        "/api/v1/entities/practices",
        params={"search": "clinic", "limit": 1, "offset": 1, "sort_by": "practice_name"},
    )
    assert page.status_code == 200
    assert page.json()["total"] == 3
    assert page.json()["items"][0]["practice_name"] == "Bravo Clinic"

    filtered = practice_client.get(
        "/api/v1/entities/practices",
        params={
            "specialty_id": str(specialty_id),
            "location_id": str(location_id),
            "verification_status": "verified",
        },
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["id"] == alpha["id"]


def test_duplicate_practice_is_rejected_by_service_and_database(
    practice_client, practice_engine
) -> None:
    first = practice_client.post(
        "/api/v1/entities/practices",
        json=practice_payload("Lakeview Pediatrics", website="https://lakeview.example"),
    )
    duplicate = practice_client.post(
        "/api/v1/entities/practices",
        json=practice_payload("Another Name", website="https://lakeview.example"),
    )
    no_contact = practice_client.post(
        "/api/v1/entities/practices",
        json=practice_payload("No Contact Clinic"),
    )
    duplicate_no_contact = practice_client.post(
        "/api/v1/entities/practices",
        json=practice_payload("No Contact Clinic"),
    )
    assert first.status_code == 201
    assert duplicate.status_code == 409
    assert no_contact.status_code == 201
    assert duplicate_no_contact.status_code == 409

    with Session(practice_engine) as session:
        session.add(make_practice("Manual duplicate", "lakeview.example"))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        session.add(make_practice("Name Only", None))
        session.flush()
        session.add(make_practice("Name Only", None))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_invalid_input_and_unknown_specialty_are_rejected_without_writes(
    practice_client, practice_engine
) -> None:
    invalid_url = practice_client.post(
        "/api/v1/entities/practices",
        json=practice_payload("Bad URL", website="file:///private/data"),
    )
    invalid_count = practice_client.post(
        "/api/v1/entities/practices",
        json={**practice_payload("Negative Count"), "provider_count": -1},
    )
    unknown_specialty = practice_client.post(
        "/api/v1/entities/practices",
        json={**practice_payload("Unknown Specialty"), "specialty_ids": [str(uuid4())]},
    )
    assert invalid_url.status_code == 422
    assert invalid_count.status_code == 422
    assert unknown_specialty.status_code == 422

    with Session(practice_engine) as session:
        assert session.scalar(select(Practice.id)) is None


def test_db_session_dependency_rolls_back_on_error(practice_engine) -> None:
    state = SimpleNamespace(session_factory=lambda: Session(practice_engine))
    request = SimpleNamespace(app=SimpleNamespace(state=state))
    dependency = get_db_session(request)
    session = next(dependency)
    session.add(make_practice("Rollback Clinic", "rollback.example"))

    with pytest.raises(RuntimeError, match="rollback test"):
        dependency.throw(RuntimeError("rollback test"))

    with Session(practice_engine) as verify_session:
        assert verify_session.scalar(select(Practice.id)) is None


def test_model_metadata_contains_all_tables_and_expected_foreign_keys(practice_engine) -> None:
    inspector = inspect(practice_engine)
    assert len(inspector.get_table_names()) == 26
    location_forekeys = inspector.get_foreign_keys("practice_locations")
    assert any(
        foreign_key["referred_table"] == "practices"
        and foreign_key["constrained_columns"] == ["practice_id"]
        for foreign_key in location_forekeys
    )


def test_alembic_schema_migration_upgrade_and_downgrade(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "migration-check.sqlite"
    database_url = f"sqlite:///{database_path.as_posix()}"
    monkeypatch.setenv("MIGRATION_DATABASE_URL", database_url)
    config = Config("apps/api/alembic.ini")
    config.set_main_option("script_location", str(Path("apps/api/alembic").resolve()))

    command.stamp(config, "0001_enable_pgvector")
    command.upgrade(config, "head")
    command.check(config)
    engine = create_engine(database_url)
    assert len(inspect(engine).get_table_names()) == 27

    command.downgrade(config, "0001_enable_pgvector")
    assert inspect(engine).get_table_names() == ["alembic_version"]
    engine.dispose()
