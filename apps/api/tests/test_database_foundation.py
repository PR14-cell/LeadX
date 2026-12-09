from datetime import UTC, datetime

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import (
    BusinessContact,
    Employee,
    Location,
    Person,
    Practice,
    Provider,
    ProviderAffiliation,
)


def test_sqlite_foundation_creates_core_entities() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as session:
        provider_person = Person(
            first_name="Harper",
            last_name="Nguyen",
            full_name="Harper Nguyen",
            normalized_name="harper nguyen",
            professional_profile_url="https://profiles.example/harper-nguyen",
        )
        session.add(provider_person)
        session.flush()

        employee_person = Person(
            first_name="Maya",
            last_name="Lopez",
            full_name="Maya Lopez",
            normalized_name="maya lopez",
            professional_profile_url="https://profiles.example/maya-lopez",
        )
        session.add(employee_person)
        session.flush()

        practice = Practice(
            practice_name="Northside Family Clinic",
            normalized_name="northside family clinic",
            legal_business_name="Northside Family Clinic LLC",
            website_url="https://northsideclinic.example",
            normalized_domain="northsideclinic.example",
            main_phone="5551234567",
            normalized_phone="15551234567",
            business_email="info@northsideclinic.example",
            status="active",
            first_discovered_at=datetime.now(UTC),
        )
        session.add(practice)
        session.flush()

        location = Location(
            practice_id=practice.id,
            facility_name="Northside Family Clinic - West",
            normalized_name="northside family clinic west",
            address_line_1="123 Main St",
            normalized_address="123 main st",
            city="Lakeview",
            state="TX",
            zip_code="75000",
            country="US",
            facility_type="clinic",
            status="active",
            first_discovered_at=datetime.now(UTC),
        )
        session.add(location)

        provider = Provider(
            person_id=provider_person.id,
            npi="1234567890",
            credentials="MD",
            taxonomy_code="207Q00000X",
            primary_specialty="Family Medicine",
            status="active",
            first_discovered_at=datetime.now(UTC),
        )
        session.add(provider)
        session.flush()

        affiliation = ProviderAffiliation(
            provider_id=provider.id,
            practice_id=practice.id,
            location_id=location.id,
            role="Physician",
            specialty="Family Medicine",
            verification_status="verified",
            is_primary=True,
        )
        session.add(affiliation)

        employee = Employee(
            person_id=employee_person.id,
            practice_id=practice.id,
            location_id=location.id,
            job_title="Practice Manager",
            normalized_title="practice manager",
            department="Operations",
            employment_status="current",
            verification_status="verified",
            confidence_score=0.9,
            first_discovered_at=datetime.now(UTC),
        )
        session.add(employee)

        contact = BusinessContact(
            practice_id=practice.id,
            location_id=location.id,
            person_id=None,
            provider_id=provider.id,
            employee_id=employee.id,
            contact_type="business_phone",
            value="5551239999",
            normalized_value="15551239999",
            primary_contact=True,
            verification_status="verified",
            confidence_score=0.85,
        )
        session.add(contact)

        session.commit()

        stored_practice = session.scalar(select(Practice).where(Practice.id == practice.id))
        stored_location = session.scalar(select(Location).where(Location.id == location.id))
        stored_provider = session.scalar(select(Provider).where(Provider.id == provider.id))

        assert stored_practice is not None
        assert stored_practice.practice_name == "Northside Family Clinic"
        assert stored_location is not None
        assert stored_location.practice_id == practice.id
        assert stored_provider is not None
        assert stored_provider.npi == "1234567890"
        stored_affiliation = session.scalar(
            select(ProviderAffiliation).where(ProviderAffiliation.id == affiliation.id)
        )
        assert stored_affiliation is not None


def test_api_exposes_practice_endpoints(practice_client) -> None:
    response = practice_client.get("/api/v1/entities/practices")
    assert response.status_code == 200
    assert response.json()["total"] == 0

    create_response = practice_client.post(
        "/api/v1/entities/practices",
        json={
            "practice_name": "Lakeview Pediatrics",
            "normalized_name": "lakeview pediatrics",
            "legal_business_name": "Lakeview Pediatrics LLC",
            "website_url": "https://lakeviewpediatrics.example",
            "normalized_domain": "lakeviewpediatrics.example",
            "main_phone": "555-222-3333",
            "normalized_phone": "15552223333",
            "business_email": "hello@lakeviewpediatrics.example",
            "status": "active",
            "first_discovered_at": "2026-01-01T00:00:00Z",
        },
    )
    assert create_response.status_code == 201
    payload = create_response.json()
    assert payload["practice_name"] == "Lakeview Pediatrics"
    assert payload["status"] == "active"
    assert payload["normalized_domain"] == "lakeviewpediatrics.example"
