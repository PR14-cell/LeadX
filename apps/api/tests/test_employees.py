
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.security import AuditEvent
from app.services import auth as auth_service


def test_employee_crud_and_practice_linking(practice_client: TestClient, practice_engine):
    # 1. Create a practice first
    practice_payload = {
        "practice_name": "Downtown Health Clinic",
        "website_url": "https://downtownhealth.example.com",
        "main_phone": "212-555-0199",
        "specialty_ids": [],
    }
    create_practice_resp = practice_client.post(
        "/api/v1/entities/practices", json=practice_payload
    )
    assert create_practice_resp.status_code == 201
    practice_id = create_practice_resp.json()["id"]

    # 2. Create an employee linked to the practice
    employee_payload = {
        "practice_id": practice_id,
        "job_title": "Lead Practice Administrator",
        "department": "Operations",
        "seniority": "Director",
        "employment_status": "current",
        "verification_status": "verified",
        "confidence_score": 0.95,
        "evidence_notes": "Verified via clinic website team page.",
        "person": {
            "first_name": "Sarah",
            "last_name": "Connor",
            "professional_profile_url": "https://linkedin.com/in/sarah-connor-health",
        },
    }
    create_emp_resp = practice_client.post(
        "/api/v1/entities/employees", json=employee_payload
    )
    assert create_emp_resp.status_code == 201
    emp_data = create_emp_resp.json()
    assert emp_data["job_title"] == "Lead Practice Administrator"
    assert emp_data["normalized_title"] == "lead practice administrator"
    assert emp_data["person"]["full_name"] == "Sarah Connor"
    assert emp_data["practice_id"] == practice_id
    employee_id = emp_data["id"]

    # 3. List employees with filters
    list_resp = practice_client.get(
        "/api/v1/entities/employees",
        params={"practice_id": practice_id, "department": "Operations"},
    )
    assert list_resp.status_code == 200
    page_data = list_resp.json()
    assert page_data["total"] == 1
    assert page_data["items"][0]["id"] == employee_id

    # 4. Search employees by name
    search_resp = practice_client.get(
        "/api/v1/entities/employees",
        params={"search": "Connor"},
    )
    assert search_resp.status_code == 200
    assert search_resp.json()["total"] == 1

    # 5. Get employee by ID
    get_resp = practice_client.get(f"/api/v1/entities/employees/{employee_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == employee_id

    # 6. Update employee
    update_resp = practice_client.patch(
        f"/api/v1/entities/employees/{employee_id}",
        json={"seniority": "Vice President", "confidence_score": 0.99},
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["seniority"] == "Vice President"
    assert update_resp.json()["confidence_score"] == 0.99

    # 7. Archive employee
    del_resp = practice_client.delete(f"/api/v1/entities/employees/{employee_id}")
    assert del_resp.status_code == 204

    # 8. Check that archived employee is marked as 'former'
    get_after_del = practice_client.get(f"/api/v1/entities/employees/{employee_id}")
    assert get_after_del.status_code == 200
    assert get_after_del.json()["employment_status"] == "former"


def test_employee_audit_logging_with_authenticated_user(
    practice_client: TestClient, practice_engine
):
    # Setup admin user
    with Session(practice_engine) as session:
        auth_service.ensure_system_roles(session)
        admin = auth_service.create_user(
            session,
            auth_service.UserCreate(
                email="lead.researcher@healthcare.org",
                password="SecurePassword123!",
                roles=["admin"],
            ),
        )
        session.commit()
        admin_id = admin.id

    # Login
    login_resp = practice_client.post(
        "/api/v1/auth/login",
        json={"email": "lead.researcher@healthcare.org", "password": "SecurePassword123!"},
    ).json()
    token = login_resp["access_token"]
    auth_header = {"Authorization": f"Bearer {token}"}

    # Create practice with token
    practice_resp = practice_client.post(
        "/api/v1/entities/practices",
        headers=auth_header,
        json={"practice_name": "Audited Practice Group", "specialty_ids": []},
    )
    assert practice_resp.status_code == 201
    practice_id = practice_resp.json()["id"]

    # Create employee with token
    emp_resp = practice_client.post(
        "/api/v1/entities/employees",
        headers=auth_header,
        json={
            "practice_id": practice_id,
            "job_title": "Compliance Officer",
            "person": {"first_name": "James", "last_name": "Gordon"},
        },
    )
    assert emp_resp.status_code == 201

    # Verify AuditEvent recorded actor_user_id
    with Session(practice_engine) as session:
        audit_events = (
            session.query(AuditEvent)
            .filter(AuditEvent.actor_user_id == admin_id)
            .all()
        )
        actions = [a.action for a in audit_events]
        assert "auth.login" in actions
        assert "practice.created" in actions
        assert "employee.create" in actions
