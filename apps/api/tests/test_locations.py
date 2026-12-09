import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.research import ResearchSubject


def test_location_crud_and_practice_linking(practice_client: TestClient, practice_engine):
    # 1. Create practice
    practice_resp = practice_client.post(
        "/api/v1/entities/practices",
        json={"practice_name": "Metro Urgent Care Centers", "specialty_ids": []},
    )
    assert practice_resp.status_code == 201
    practice_id = practice_resp.json()["id"]

    # 2. Create location / facility
    loc_payload = {
        "practice_id": practice_id,
        "facility_name": "Metro Urgent Care - Midtown East",
        "address_line_1": "123 3rd Ave",
        "city": "New York",
        "state": "NY",
        "zip_code": "10022",
        "county": "New York County",
        "phone": "212-555-0144",
        "facility_type": "urgent_care",
        "latitude": 40.7589,
        "longitude": -73.9712,
    }
    create_loc_resp = practice_client.post(
        "/api/v1/entities/locations", json=loc_payload
    )
    assert create_loc_resp.status_code == 201
    loc_data = create_loc_resp.json()
    assert loc_data["facility_name"] == "Metro Urgent Care - Midtown East"
    assert loc_data["state"] == "NY"
    assert loc_data["normalized_address"] != ""
    assert loc_data["normalized_phone"] == "12125550144"
    location_id = loc_data["id"]

    # 3. Verify automatic ResearchSubject creation
    with Session(practice_engine) as session:
        subject = (
            session.query(ResearchSubject)
            .filter(ResearchSubject.location_id == uuid.UUID(location_id))
            .first()
        )
        assert subject is not None
        assert subject.entity_type == "location"

    # 4. List locations with filtering
    list_resp = practice_client.get(
        "/api/v1/entities/locations",
        params={"practice_id": practice_id, "state": "NY"},
    )
    assert list_resp.status_code == 200
    page = list_resp.json()
    assert page["total"] == 1
    assert page["items"][0]["id"] == location_id

    # 5. Fetch location by ID
    get_resp = practice_client.get(f"/api/v1/entities/locations/{location_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["facility_name"] == "Metro Urgent Care - Midtown East"

    # 6. Update location
    update_resp = practice_client.patch(
        f"/api/v1/entities/locations/{location_id}",
        json={"phone": "212-555-9988", "facility_name": "Metro Urgent Care - Midtown Center"},
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["facility_name"] == "Metro Urgent Care - Midtown Center"
    assert update_resp.json()["normalized_phone"] == "12125559988"

    # 7. Archive location
    archive_resp = practice_client.delete(f"/api/v1/entities/locations/{location_id}")
    assert archive_resp.status_code == 204
    archived_get = practice_client.get(f"/api/v1/entities/locations/{location_id}")
    assert archived_get.json()["status"] == "archived"
