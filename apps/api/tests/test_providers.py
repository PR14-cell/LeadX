import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.research import ResearchSubject


def test_provider_crud_and_clinical_affiliations(practice_client: TestClient, practice_engine):
    # 1. Create a practice and location for affiliation
    practice_resp = practice_client.post(
        "/api/v1/entities/practices",
        json={"practice_name": "Cardiology Associates of NY", "specialty_ids": []},
    )
    assert practice_resp.status_code == 201
    practice_id = practice_resp.json()["id"]

    loc_resp = practice_client.post(
        "/api/v1/entities/locations",
        json={
            "practice_id": practice_id,
            "facility_name": "Heart Center Suite 400",
            "address_line_1": "550 1st Ave",
            "city": "New York",
            "state": "NY",
            "zip_code": "10016",
        },
    )
    assert loc_resp.status_code == 201
    location_id = loc_resp.json()["id"]

    # 2. Create provider
    provider_payload = {
        "npi": "1234567890",
        "credentials": "MD, FACC",
        "taxonomy_code": "207RC0000X",
        "primary_specialty": "Cardiovascular Disease",
        "gender": "Female",
        "person": {
            "first_name": "Elena",
            "last_name": "Rostova",
            "professional_profile_url": "https://cardio.example.com/dr-rostova",
        },
    }
    create_resp = practice_client.post("/api/v1/entities/providers", json=provider_payload)
    assert create_resp.status_code == 201
    prov_data = create_resp.json()
    assert prov_data["npi"] == "1234567890"
    assert prov_data["person"]["full_name"] == "Elena Rostova"
    provider_id = prov_data["id"]

    # 3. Verify automatic ResearchSubject creation
    with Session(practice_engine) as session:
        subject = (
            session.query(ResearchSubject)
            .filter(ResearchSubject.provider_id == uuid.UUID(provider_id))
            .first()
        )
        assert subject is not None
        assert subject.entity_type == "provider"

    # 4. Attempt to create duplicate NPI -> should return 409 Conflict
    dup_resp = practice_client.post("/api/v1/entities/providers", json=provider_payload)
    assert dup_resp.status_code == 409

    # 5. Add clinical affiliation to practice & location
    aff_payload = {
        "practice_id": practice_id,
        "location_id": location_id,
        "role": "Chief of Cardiology",
        "specialty": "Interventional Cardiology",
        "is_primary": True,
        "verification_status": "verified",
        "evidence_summary": "Verified from hospital credentialing portal.",
    }
    aff_resp = practice_client.post(
        f"/api/v1/entities/providers/{provider_id}/affiliations",
        json=aff_payload,
    )
    assert aff_resp.status_code == 201
    aff_data = aff_resp.json()
    assert aff_data["role"] == "Chief of Cardiology"
    assert aff_data["practice_name"] == "Cardiology Associates of NY"
    assert aff_data["facility_name"] == "Heart Center Suite 400"

    # 6. List affiliations for provider
    list_aff_resp = practice_client.get(f"/api/v1/entities/providers/{provider_id}/affiliations")
    assert list_aff_resp.status_code == 200
    assert len(list_aff_resp.json()) == 1

    # 7. Search provider by specialty and practice_id
    search_resp = practice_client.get(
        "/api/v1/entities/providers",
        params={"specialty": "Cardio", "practice_id": practice_id},
    )
    assert search_resp.status_code == 200
    assert search_resp.json()["total"] == 1
    assert search_resp.json()["items"][0]["id"] == provider_id

    # 8. Update provider
    patch_resp = practice_client.patch(
        f"/api/v1/entities/providers/{provider_id}",
        json={"credentials": "MD, PhD, FACC"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["credentials"] == "MD, PhD, FACC"
