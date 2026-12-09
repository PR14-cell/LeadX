import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.services import auth as auth_service


def test_password_hashing_and_verification():
    raw_password = "SuperSecretPassword123!"
    hashed = hash_password(raw_password)
    assert hashed.startswith("pbkdf2_sha256$600000$")
    assert verify_password(raw_password, hashed) is True
    assert verify_password("WrongPassword!", hashed) is False
    assert verify_password("", hashed) is False


def test_jwt_token_creation_and_validation(settings: Settings):
    user_id = uuid.uuid4()
    token_id = str(uuid.uuid4())
    token, expires_at = create_access_token(
        user_id=user_id,
        email="doctor@example.com",
        token_id=token_id,
        roles=["researcher"],
        permissions=["practices:read", "practices:write"],
        settings=settings,
    )
    payload = decode_access_token(token, settings)
    assert payload["sub"] == str(user_id)
    assert payload["email"] == "doctor@example.com"
    assert payload["jti"] == token_id
    assert "practices:read" in payload["permissions"]


def test_auth_login_logout_and_me_lifecycle(practice_client: TestClient, practice_engine):
    # 1. Seed admin and researcher users in the SQLite test db
    with Session(practice_engine) as session:
        auth_service.ensure_system_roles(session)
        auth_service.create_user(
            session,
            auth_service.UserCreate(
                email="admin@healthcare.org",
                password="AdminPassword123!",
                roles=["admin"],
            ),
        )
        auth_service.create_user(
            session,
            auth_service.UserCreate(
                email="researcher@healthcare.org",
                password="ResearcherPassword123!",
                roles=["researcher"],
            ),
        )
        session.commit()

    # 2. Test login with bad password
    bad_login = practice_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@healthcare.org", "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401

    # 3. Test successful login
    login_resp = practice_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@healthcare.org", "password": "AdminPassword123!"},
    )
    assert login_resp.status_code == 200
    data = login_resp.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == "admin@healthcare.org"
    assert "admin" in data["user"]["roles"]
    token = data["access_token"]

    # 4. Access /api/v1/auth/me with Bearer token
    me_resp = practice_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "admin@healthcare.org"

    # 5. Logout
    logout_resp = practice_client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert logout_resp.status_code == 204

    # 6. Verify subsequent request with revoked token fails with 401
    revoked_me = practice_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert revoked_me.status_code == 401


def test_rbac_user_management_access_control(practice_client: TestClient, practice_engine):
    # Setup users
    with Session(practice_engine) as session:
        auth_service.ensure_system_roles(session)
        auth_service.create_user(
            session,
            auth_service.UserCreate(
                email="sysadmin@healthcare.org",
                password="AdminPassword123!",
                roles=["admin"],
            ),
        )
        auth_service.create_user(
            session,
            auth_service.UserCreate(
                email="analyst@healthcare.org",
                password="AnalystPassword123!",
                roles=["viewer"],
            ),
        )
        session.commit()

    # Login as viewer
    viewer_login = practice_client.post(
        "/api/v1/auth/login",
        json={"email": "analyst@healthcare.org", "password": "AnalystPassword123!"},
    ).json()
    viewer_token = viewer_login["access_token"]

    # Viewer attempts to list users -> should be 403 Forbidden
    forbidden_resp = practice_client.get(
        "/api/v1/users",
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert forbidden_resp.status_code == 403

    # Login as admin
    admin_login = practice_client.post(
        "/api/v1/auth/login",
        json={"email": "sysadmin@healthcare.org", "password": "AdminPassword123!"},
    ).json()
    admin_token = admin_login["access_token"]

    # Admin lists users -> 200 OK
    users_resp = practice_client.get(
        "/api/v1/users",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert users_resp.status_code == 200
    assert len(users_resp.json()) >= 2

    # Admin creates a new user
    new_user_resp = practice_client.post(
        "/api/v1/users",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "email": "new.member@healthcare.org",
            "password": "NewMemberPassword123!",
            "roles": ["researcher"],
        },
    )
    assert new_user_resp.status_code == 201
    created_user = new_user_resp.json()
    assert created_user["email"] == "new.member@healthcare.org"
    assert "researcher" in created_user["roles"]
