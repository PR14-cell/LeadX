import uuid
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.core import Location, Practice, Provider
from app.models.research import ResearchHistory


def _sample_cms_individual():
    return {
        "result_count": 1,
        "results": [
            {
                "number": "1982736450",
                "enumeration_type": "NPI-1",
                "basic": {
                    "first_name": "Marcus",
                    "last_name": "Welby",
                    "middle_name": "J",
                    "credential": "MD",
                    "gender": "M",
                    "status": "A",
                    "enumeration_date": "2015-05-12",
                    "last_updated": "2024-01-10",
                },
                "taxonomies": [
                    {
                        "code": "207Q00000X",
                        "desc": "Family Medicine",
                        "primary": True,
                        "state": "CA",
                    }
                ],
                "addresses": [
                    {
                        "address_purpose": "LOCATION",
                        "address_1": "100 Medical Center Way",
                        "city": "Los Angeles",
                        "state": "CA",
                        "postal_code": "900241234",
                        "telephone_number": "310-555-0100",
                    }
                ],
            }
        ],
    }


def _sample_cms_organization():
    return {
        "result_count": 1,
        "results": [
            {
                "number": "1847392015",
                "enumeration_type": "NPI-2",
                "basic": {
                    "organization_name": "Pacific Coast Pediatrics Group",
                    "status": "A",
                    "enumeration_date": "2012-08-20",
                    "last_updated": "2023-11-05",
                },
                "taxonomies": [
                    {
                        "code": "261QP2300X",
                        "desc": "Primary Care Clinic",
                        "primary": True,
                    }
                ],
                "addresses": [
                    {
                        "address_purpose": "LOCATION",
                        "address_1": "450 Ocean Ave",
                        "city": "Santa Monica",
                        "state": "CA",
                        "postal_code": "90401",
                        "telephone_number": "310-555-0299",
                    }
                ],
            }
        ],
    }


@patch("app.services.npi.query_cms_registry", new_callable=AsyncMock)
def test_npi_search_and_history_logging(
    mock_query: AsyncMock, practice_client: TestClient, practice_engine
):
    mock_query.return_value = _sample_cms_individual()

    payload = {"first_name": "Marcus", "last_name": "Welby", "state": "CA"}
    resp = practice_client.post("/api/v1/research/npi/search", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert data["count"] == 1
    rec = data["results"][0]
    assert rec["npi"] == "1982736450"
    assert rec["display_name"] == "Marcus J Welby, MD"
    assert rec["primary_specialty"] == "Family Medicine"
    assert rec["is_organization"] is False

    # Verify ResearchHistory row was logged in SQLite
    with Session(practice_engine) as session:
        hist = session.query(ResearchHistory).first()
        assert hist is not None
        assert hist.records_found == 1
        assert hist.research_status == "completed"


@patch("app.services.npi.query_cms_registry", new_callable=AsyncMock)
def test_npi_cross_referencing_with_existing_local_provider(
    mock_query: AsyncMock, practice_client: TestClient
):
    # 1. Pre-create local provider with same NPI
    practice_client.post(
        "/api/v1/entities/providers",
        json={
            "npi": "1982736450",
            "credentials": "MD",
            "person": {"first_name": "Marcus", "last_name": "Welby"},
        },
    )

    # 2. Search CMS NPI
    mock_query.return_value = _sample_cms_individual()
    resp = practice_client.post(
        "/api/v1/research/npi/search", json={"npi": "1982736450"}
    )
    assert resp.status_code == 200
    data = resp.json()
    rec = data["results"][0]
    # Local match should be detected with 1.0 confidence
    assert rec["local_match_type"] == "provider"
    assert rec["local_match_confidence"] == 1.0


@patch("app.services.npi.query_cms_registry", new_callable=AsyncMock)
def test_npi_import_individual_provider(
    mock_query: AsyncMock, practice_client: TestClient, practice_engine
):
    mock_query.return_value = _sample_cms_individual()

    import_resp = practice_client.post(
        "/api/v1/research/npi/import",
        json={"npi": "1982736450"},
    )
    assert import_resp.status_code == 201
    result = import_resp.json()
    assert result["success"] is True
    assert result["entity_type"] == "provider"
    assert result["npi"] == "1982736450"
    provider_id = result["entity_id"]

    # Verify Provider row created in database
    with Session(practice_engine) as session:
        prov = session.query(Provider).filter(Provider.id == uuid.UUID(provider_id)).first()
        assert prov is not None
        assert prov.npi == "1982736450"
        assert prov.person.full_name == "Marcus J Welby"
        assert prov.primary_specialty == "Family Medicine"


@patch("app.services.npi.query_cms_registry", new_callable=AsyncMock)
def test_npi_import_organization_as_practice_and_location(
    mock_query: AsyncMock, practice_client: TestClient, practice_engine
):
    mock_query.return_value = _sample_cms_organization()

    import_resp = practice_client.post(
        "/api/v1/research/npi/import",
        json={"npi": "1847392015"},
    )
    assert import_resp.status_code == 201
    result = import_resp.json()
    assert result["success"] is True
    assert result["entity_type"] == "practice"
    assert result["display_name"] == "Pacific Coast Pediatrics Group"
    practice_id = result["entity_id"]

    # Verify Practice and Location rows created
    with Session(practice_engine) as session:
        practice = session.query(Practice).filter(Practice.id == uuid.UUID(practice_id)).first()
        assert practice is not None
        assert practice.practice_name == "Pacific Coast Pediatrics Group"
        assert practice.normalized_phone == "13105550299"

        location = (
            session.query(Location)
            .filter(Location.practice_id == uuid.UUID(practice_id))
            .first()
        )
        assert location is not None
        assert location.city == "Santa Monica"
        assert location.state == "CA"
        assert location.zip_code == "90401"


@patch("app.services.npi.query_cms_registry", new_callable=AsyncMock)
def test_npi_lookup_not_found(mock_query: AsyncMock, practice_client: TestClient):
    mock_query.return_value = {"result_count": 0, "results": []}

    lookup_resp = practice_client.get("/api/v1/research/npi/lookup/9999999999")
    assert lookup_resp.status_code == 404
