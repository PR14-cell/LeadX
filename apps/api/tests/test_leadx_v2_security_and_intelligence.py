import base64
import hashlib
import hmac
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session
from starlette.requests import Request

from alembic import command
from alembic.config import Config
from app.core.config import Settings
from app.core.rate_limit import reset_rate_limits
from app.core.security import get_current_user_optional, get_jwt_secret
from app.main import create_app
from app.models.core import Practice
from app.models.research import (
    DataQualityIssue,
    DuplicateCandidate,
    ResearchEvidence,
    ResearchJob,
    ResearchSource,
    ResearchSubject,
    VerificationHistory,
)
from app.services import lead_qualifier, onsite_scraper, secrets_vault
from tests.conftest import issue_auth_headers

_FAKE_UUID = "00000000-0000-4000-8000-000000000001"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/v1/auth/logout"),
        ("GET", "/api/v1/auth/me"),
        ("GET", "/api/v1/users"),
        ("POST", "/api/v1/users"),
        ("GET", f"/api/v1/users/{_FAKE_UUID}"),
        ("PATCH", f"/api/v1/users/{_FAKE_UUID}"),
        ("GET", "/api/v1/entities/practices"),
        ("POST", "/api/v1/entities/practices"),
        ("GET", f"/api/v1/entities/practices/{_FAKE_UUID}"),
        ("PATCH", f"/api/v1/entities/practices/{_FAKE_UUID}"),
        ("DELETE", f"/api/v1/entities/practices/{_FAKE_UUID}"),
        ("GET", "/api/v1/entities/employees"),
        ("POST", "/api/v1/entities/employees"),
        ("GET", f"/api/v1/entities/employees/{_FAKE_UUID}"),
        ("PATCH", f"/api/v1/entities/employees/{_FAKE_UUID}"),
        ("DELETE", f"/api/v1/entities/employees/{_FAKE_UUID}"),
        ("GET", "/api/v1/entities/locations"),
        ("POST", "/api/v1/entities/locations"),
        ("GET", f"/api/v1/entities/locations/{_FAKE_UUID}"),
        ("PATCH", f"/api/v1/entities/locations/{_FAKE_UUID}"),
        ("DELETE", f"/api/v1/entities/locations/{_FAKE_UUID}"),
        ("GET", "/api/v1/entities/providers"),
        ("POST", "/api/v1/entities/providers"),
        ("GET", f"/api/v1/entities/providers/{_FAKE_UUID}"),
        ("PATCH", f"/api/v1/entities/providers/{_FAKE_UUID}"),
        ("POST", f"/api/v1/entities/providers/{_FAKE_UUID}/affiliations"),
        ("GET", f"/api/v1/entities/providers/{_FAKE_UUID}/affiliations"),
        ("POST", "/api/v1/research/npi/search"),
        ("GET", "/api/v1/research/npi/lookup/1098765432"),
        ("POST", "/api/v1/research/npi/import"),
        ("POST", "/api/v1/research/website"),
        ("GET", f"/api/v1/research/website/{_FAKE_UUID}"),
        ("POST", f"/api/v1/research/scoring/{_FAKE_UUID}"),
        ("GET", f"/api/v1/research/scoring/{_FAKE_UUID}"),
        ("POST", "/api/v1/research/npi/batch-enrich"),
        ("POST", "/api/v1/research/discover"),
        ("POST", "/api/v1/research/discover/stream"),
        ("POST", "/api/v1/research/deduplicate"),
        ("GET", "/api/v1/research/history"),
        ("GET", "/api/v1/research/history/run_1"),
        ("DELETE", "/api/v1/research/history/run_1"),
        ("POST", "/api/v1/research/history/warm-cache"),
        ("POST", "/api/v1/research/crm-sync"),
        ("GET", "/api/v1/research/integrations/status"),
        ("GET", "/api/v1/research/secrets"),
        ("PUT", "/api/v1/research/secrets"),
        ("POST", "/api/v1/research/secrets/recovery/export"),
        ("POST", "/api/v1/research/secrets/recovery/restore"),
        ("POST", "/api/v1/research/outbound/reset"),
        ("POST", "/api/v1/research/deep-inspect"),
        ("POST", "/api/v1/research/secrets/verify"),
        ("POST", "/api/v1/research/enrich-csv"),
        ("GET", "/api/v1/research/saved-leads"),
        ("PUT", "/api/v1/research/saved-leads"),
        ("PATCH", "/api/v1/research/saved-leads/lead_1"),
        ("DELETE", "/api/v1/research/saved-leads/lead_1"),
        ("DELETE", "/api/v1/research/saved-leads"),
        ("POST", "/api/v1/research/ai-cross-reference"),
        ("GET", "/api/v1/exports/leads/excel"),
        ("POST", "/api/v1/exports/leads/excel"),
        ("POST", "/api/v1/exports/leads/records/excel"),
    ],
)
def test_unauthenticated_access_rejected_across_all_protected_endpoints(
    practice_client: TestClient, method: str, path: str
) -> None:
    kwargs = {"json": {}} if method in {"POST", "PUT", "PATCH"} else {}
    resp = practice_client.request(method, path, **kwargs)
    assert resp.status_code == 401, f"Expected 401 on {method} {path}, got {resp.status_code}"


def test_rbac_role_permissions_matrix_and_secret_protection(
    practice_client: TestClient, practice_engine, settings: Settings
) -> None:
    viewer_headers = issue_auth_headers(practice_engine, settings, role="viewer")
    analyst_headers = issue_auth_headers(practice_engine, settings, role="analyst")
    researcher_headers = issue_auth_headers(practice_engine, settings, role="researcher")
    admin_headers = issue_auth_headers(practice_engine, settings, role="admin")

    # Viewer: read entities & history allowed; writes, exports, search, secrets forbidden
    assert (
        practice_client.get("/api/v1/entities/practices", headers=viewer_headers).status_code == 200
    )
    assert (
        practice_client.get("/api/v1/research/history", headers=viewer_headers).status_code == 200
    )
    assert (
        practice_client.post(
            "/api/v1/entities/practices",
            headers=viewer_headers,
            json={"practice_name": "Viewer Blocked", "specialty_ids": []},
        ).status_code
        == 403
    )
    assert (
        practice_client.get("/api/v1/exports/leads/excel", headers=viewer_headers).status_code
        == 403
    )
    assert (
        practice_client.post(
            "/api/v1/research/discover",
            headers=viewer_headers,
            json={"category": "Dental", "state": "IL", "limit": 5},
        ).status_code
        == 403
    )
    assert (
        practice_client.get("/api/v1/research/secrets", headers=viewer_headers).status_code == 403
    )

    # Analyst: read + exports allowed; entity mutations and secrets forbidden
    assert (
        practice_client.get("/api/v1/exports/leads/excel", headers=analyst_headers).status_code
        == 200
    )
    assert (
        practice_client.post(
            "/api/v1/entities/practices",
            headers=analyst_headers,
            json={"practice_name": "Analyst Blocked", "specialty_ids": []},
        ).status_code
        == 403
    )
    assert (
        practice_client.get("/api/v1/research/secrets", headers=analyst_headers).status_code == 403
    )
    assert (
        practice_client.put(
            "/api/v1/research/secrets",
            headers=analyst_headers,
            json={"gemini_api_key": "blocked"},
        ).status_code
        == 403
    )

    # Researcher: mutate leads/practices and history; blocked from secrets & user management
    assert (
        practice_client.post(
            "/api/v1/research/saved-leads",
            headers=researcher_headers,
            json={},
        ).status_code
        == 405
    )
    put_leads = practice_client.put(
        "/api/v1/research/saved-leads",
        headers=researcher_headers,
        json={"items": [{"id": "lead-1", "name": "Care Clinic"}]},
    )
    assert put_leads.status_code == 200
    assert (
        practice_client.get("/api/v1/research/secrets", headers=researcher_headers).status_code
        == 403
    )
    assert (
        practice_client.post(
            "/api/v1/research/secrets/verify",
            headers=researcher_headers,
            json={"provider": "gemini", "api_key": "x"},
        ).status_code
        == 403
    )
    assert practice_client.get("/api/v1/users", headers=researcher_headers).status_code == 403

    # Admin: can manage API secrets, recovery export, and users
    assert practice_client.get("/api/v1/research/secrets", headers=admin_headers).status_code == 200
    assert practice_client.get("/api/v1/users", headers=admin_headers).status_code == 200


def test_invalid_expired_and_revoked_jwt_never_downgraded(
    practice_client: TestClient, practice_engine, settings: Settings
) -> None:
    import jwt

    admin_headers = issue_auth_headers(practice_engine, settings, role="admin")
    assert practice_client.get("/api/v1/auth/me", headers=admin_headers).status_code == 200

    # Malformed token -> 401
    assert (
        practice_client.get(
            "/api/v1/entities/practices",
            headers={"Authorization": "Bearer not-a-valid-jwt"},
        ).status_code
        == 401
    )

    # Wrong signature secret -> 401
    forged = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "email": "attacker@evil.test",
            "jti": str(uuid.uuid4()),
            "roles": ["admin"],
            "permissions": ["*"],
            "exp": datetime.now(UTC) + timedelta(hours=1),
        },
        "wrong-signing-secret-that-is-32-chars!!",
        algorithm="HS256",
    )
    assert (
        practice_client.get(
            "/api/v1/research/secrets",
            headers={"Authorization": f"Bearer {forged}"},
        ).status_code
        == 401
    )

    # Expired token -> 401
    expired = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "email": "expired@leadx.test",
            "jti": str(uuid.uuid4()),
            "roles": ["admin"],
            "permissions": ["*"],
            "exp": datetime.now(UTC) - timedelta(minutes=5),
        },
        get_jwt_secret(settings),
        algorithm="HS256",
    )
    assert (
        practice_client.get(
            "/api/v1/entities/practices",
            headers={"Authorization": f"Bearer {expired}"},
        ).status_code
        == 401
    )

    # Revoked token via logout -> immediately rejected with 401
    logout_resp = practice_client.post("/api/v1/auth/logout", headers=admin_headers)
    assert logout_resp.status_code == 204
    assert (
        practice_client.get("/api/v1/entities/practices", headers=admin_headers).status_code == 401
    )

    # Optional dependency MUST reject invalid Bearer token rather than silently returning None
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/entities/practices",
        "headers": [(b"authorization", b"Bearer tampered.token.value")],
        "query_string": b"",
    }
    fake_req = Request(scope)
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="tampered.token.value")
    with Session(practice_engine) as session:
        with pytest.raises(HTTPException) as exc_info:
            get_current_user_optional(fake_req, creds, session, settings)
        assert exc_info.value.status_code == 401


def test_cookie_auth_bootstrap_and_rate_limiting(
    practice_client: TestClient, practice_engine, settings: Settings
) -> None:
    status_before = practice_client.get("/api/v1/auth/status")
    assert status_before.status_code == 200
    assert status_before.json()["initialized"] is False

    boot = practice_client.post(
        "/api/v1/auth/bootstrap",
        json={"email": "owner@clinic.org", "password": "OwnerPassword123!"},
    )
    assert boot.status_code == 201
    assert boot.json()["user"]["email"] == "owner@clinic.org"
    assert "admin" in boot.json()["user"]["roles"]
    set_cookie = boot.headers.get("set-cookie", "")
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()

    # Bootstrap cannot run twice
    second_boot = practice_client.post(
        "/api/v1/auth/bootstrap",
        json={"email": "second@clinic.org", "password": "OwnerPassword123!"},
    )
    assert second_boot.status_code == 409

    # Authenticated HttpOnly cookie automatically authenticates requests without Bearer header
    me_resp = practice_client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "owner@clinic.org"
    assert practice_client.get("/api/v1/research/secrets").status_code == 200

    # Logout clears cookie and revokes DB session
    assert practice_client.post("/api/v1/auth/logout").status_code == 204
    assert practice_client.get("/api/v1/auth/me").status_code == 401

    # Rate limit triggers 429 + Retry-After on login bursts
    reset_rate_limits()
    statuses = []
    retry_after = None
    for _ in range(settings.rate_limit_auth_per_minute + 3):
        r = practice_client.post(
            "/api/v1/auth/login",
            json={"email": "owner@clinic.org", "password": "WrongPassword123!"},
        )
        statuses.append(r.status_code)
        if r.status_code == 429:
            retry_after = r.headers.get("retry-after")
            break
    assert 429 in statuses
    assert retry_after is not None and int(retry_after) >= 1


def test_evidence_based_eight_class_phone_classification() -> None:
    # Plain valid local number on a 3-provider clinic must NEVER claim verified_direct
    local_only = lead_qualifier.classify_phone_intelligence("312-555-0144", users_count=3)
    assert local_only.phone_type == "main_reception"
    assert local_only.phone_type != "verified_direct"

    verified = lead_qualifier.classify_phone_intelligence(
        "312-555-0144",
        website_text="Call Dr. Smith's direct extension 102 at the clinic.",
        users_count=1,
        onsite_phone_matched=True,
        sources_corroborated=2,
        is_solo_npi=True,
    )
    assert verified.phone_type == "verified_direct"
    assert verified.confidence >= 0.8

    likely = lead_qualifier.classify_phone_intelligence(
        "312-555-0144",
        users_count=1,
        is_solo_npi=True,
    )
    assert likely.phone_type == "likely_direct"

    shared = lead_qualifier.classify_phone_intelligence(
        "312-555-0144", users_count=2, phone_shared_count=3
    )
    assert shared.phone_type == "shared_reception"

    central = lead_qualifier.classify_phone_intelligence(
        "312-555-0144",
        website_text="Please contact Central Scheduling for appointments.",
        users_count=4,
    )
    assert central.phone_type == "centralized_scheduling"

    ivr = lead_qualifier.classify_phone_intelligence(
        "312-555-0144",
        website_text="Press 1 for appointments, press 2 for billing dial by name.",
        users_count=4,
    )
    assert ivr.phone_type == "likely_ivr"

    toll = lead_qualifier.classify_phone_intelligence("1-800-555-0199")
    assert toll.phone_type == "toll_free"

    unknown = lead_qualifier.classify_phone_intelligence(None)
    assert unknown.phone_type == "unknown"


def test_future_npi_dates_and_missing_reviews_handled_honestly(
    auth_client: TestClient, monkeypatch
) -> None:
    future_date = (datetime.now(UTC) + timedelta(days=365)).strftime("%Y-%m-%d")
    recency = lead_qualifier.assess_practice_recency(
        provider_npi_date=future_date,
        organization_npi_date="2025-02-01",
        confirmed_opening_date=future_date,
        reviews_count=None,
        google_maps_matched=False,
        users_count=1,
        website_footprint="none",
    )
    assert recency.provider_npi_enumeration_date is None
    assert recency.confirmed_opening_date is None
    assert recency.organization_npi_enumeration_date == "2025-02-01"
    assert any(
        a["field_name"] == "provider_npi_enumeration_date" for a in recency.rejected_anomalies
    )
    assert any(a["field_name"] == "confirmed_opening_date" for a in recency.rejected_anomalies)

    # Missing reviews stay "unknown", verified 0 reviews stay "zero_verified"
    assert lead_qualifier.classify_review_signal(None, google_maps_matched=False) == "unknown"
    assert lead_qualifier.classify_review_signal(None, google_maps_matched=True) == "unknown"
    assert lead_qualifier.classify_review_signal(0, google_maps_matched=True) == "zero_verified"
    assert lead_qualifier.classify_review_signal(4, google_maps_matched=True) == "low"
    assert lead_qualifier.classify_review_signal(150, google_maps_matched=True) == "established"

    # Discovery endpoint rejects future CMS NPI dates and emits DataQualityIssue metadata
    async def _future_cms(*_args, **_kwargs):
        return {
            "results": [
                {
                    "number": "1777888999",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "Time Travel Cardiology Clinic",
                        "enumeration_date": future_date,
                    },
                    "taxonomies": [{"primary": True, "desc": "Cardiology"}],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "101 Future St",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60611",
                            "telephone_number": "312-555-0188",
                        }
                    ],
                }
            ]
        }

    monkeypatch.setattr("app.services.npi.query_cms_registry", _future_cms)
    resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Cardiology",
            "country": "US",
            "state": "IL",
            "city": "Chicago",
            "limit": 5,
            "sources": {
                "npi": True,
                "google_maps": False,
                "websites": False,
                "search_engines": False,
                "social_media": False,
                "doximity": False,
                "ai_cross_reference": False,
            },
        },
    )
    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert item["organization_npi_enumeration_date"] is None
    assert item["enumeration_date"] is None
    assert item["reviews_count"] is None
    assert item["review_status"] == "unknown"
    assert any(
        issue["issue_type"] == "future_date_rejected" for issue in item["data_quality_issues"]
    )


def test_future_rdap_domain_dates_rejected(tmp_path, monkeypatch) -> None:
    import asyncio

    future_iso = (datetime.now(UTC) + timedelta(days=400)).strftime("%Y-%m-%dT00:00:00Z")

    class _FakeResp:
        status_code = 200

        def json(self):
            return {"events": [{"eventAction": "registration", "eventDate": future_iso}]}

    async def _fake_rdap_get(*_args, **_kwargs):
        return _FakeResp()

    monkeypatch.setattr("app.services.outbound_guard.guarded_async_request", _fake_rdap_get)
    reg_date, age_days = asyncio.run(
        onsite_scraper.check_domain_age_rdap(
            "https://futureclinic.example.org",
            cache_db_path=str(tmp_path / "cache.sqlite"),
        )
    )
    assert reg_date is None
    assert age_days is None


def test_npi_lookup_failure_and_demo_data_separation(
    auth_client: TestClient, practice_engine, monkeypatch
) -> None:
    # Default allow_demo_fallback=False with empty live sources returns 0 items (never fake leads)
    empty_resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Cardiology",
            "country": "CA",
            "state": "ON",
            "city": "Toronto",
            "limit": 5,
        },
    )
    assert empty_resp.status_code == 200
    assert empty_resp.json()["total_count"] == 0
    assert empty_resp.json()["items"] == []

    # Explicit demo fallback flags is_demo_data=True and does NOT write Practice/Evidence rows to DB
    demo_resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Cardiology",
            "country": "CA",
            "state": "ON",
            "city": "Toronto",
            "limit": 5,
            "allow_demo_fallback": True,
        },
    )
    assert demo_resp.status_code == 200
    demo_data = demo_resp.json()
    assert demo_data["total_count"] >= 1
    assert all(row["is_demo_data"] is True for row in demo_data["items"])
    with Session(practice_engine) as session:
        assert session.scalar(select(Practice.id)) is None
        assert session.scalar(select(ResearchEvidence.id)) is None

    # NPI batch-enrich surfaces lookup_failed & not_found honestly
    async def _fail_cms(*_args, **_kwargs):
        raise RuntimeError("CMS registry unavailable")

    monkeypatch.setattr("app.services.npi.query_cms_registry", _fail_cms)
    batch_resp = auth_client.post(
        "/api/v1/research/npi/batch-enrich",
        json={"npis": ["1098765432"]},
    )
    assert batch_resp.status_code == 200
    assert batch_resp.json()["enriched_count"] == 0
    assert batch_resp.json()["items"][0]["enrichment_status"] == "lookup_failed"


def test_aes256_gcm_vault_encryption_tamper_migration_and_key_recovery(
    auth_client: TestClient, settings: Settings, monkeypatch
) -> None:
    # Force non-DPAPI Linux AES-256-GCM path deterministically even when suite runs on Windows
    monkeypatch.setattr(secrets_vault, "_dpapi_protect", lambda _b: None)

    payload1 = secrets_vault.VaultPayload(
        google_maps_api_key="AIzaSySecretGmapsTestKey_Alpha_111",
        gemini_api_key="AIzaSySecretGeminiTestKey_Beta_222",
    )
    secrets_vault.save_vault(settings, payload1, prefer_dpapi=False)
    vpath = secrets_vault.vault_file_path(settings)
    env1 = json.loads(vpath.read_text(encoding="utf-8"))
    assert env1["version"] == 2
    assert env1["scheme"] == "aes-256-gcm"
    assert "AIzaSySecretGmapsTestKey" not in vpath.read_text(encoding="utf-8")

    # Unique random nonce per encryption
    secrets_vault.save_vault(settings, payload1, prefer_dpapi=False)
    env2 = json.loads(vpath.read_text(encoding="utf-8"))
    assert env1["nonce"] != env2["nonce"]

    # Tampered ciphertext rejected cleanly and never leaks plaintext
    bad_ct = bytearray(base64.b64decode(env2["data"]))
    bad_ct[0] ^= 0xFF
    env_tampered = {**env2, "data": base64.b64encode(bytes(bad_ct)).decode("ascii")}
    vpath.write_text(json.dumps(env_tampered), encoding="utf-8")
    loaded_tampered = secrets_vault.load_vault(settings)
    assert loaded_tampered.google_maps_api_key is None

    # Legacy v1 hmac-ctr envelope automatically migrates to v2 AES-256-GCM on load_vault
    key = secrets_vault._load_or_create_master_key(settings)
    raw_secret_json = json.dumps({"openai_api_key": "sk-legacy-v1-secret-999"}).encode("utf-8")
    nonce16 = os.urandom(16)
    enc_key = hashlib.sha256(key + b"enc").digest()
    mac_key = hashlib.sha256(key + b"mac").digest()
    stream = secrets_vault._legacy_v1_keystream(enc_key, nonce16, len(raw_secret_json))
    cipher = bytes(a ^ b for a, b in zip(raw_secret_json, stream, strict=True))
    tag = hmac.new(mac_key, nonce16 + cipher, hashlib.sha256).digest()
    v1_envelope = {
        "version": 1,
        "scheme": "hmac-ctr",
        "data": base64.b64encode(nonce16 + tag + cipher).decode("ascii"),
    }
    vpath.write_text(json.dumps(v1_envelope), encoding="utf-8")
    migrated = secrets_vault.load_vault(settings)
    assert migrated.openai_api_key == "sk-legacy-v1-secret-999"
    env_after = json.loads(vpath.read_text(encoding="utf-8"))
    assert env_after["version"] == 2
    assert env_after["scheme"] == "aes-256-gcm"

    # API key backup / restore recovery flow with passphrase
    exp_resp = auth_client.post(
        "/api/v1/research/secrets/recovery/export",
        json={"recovery_passphrase": "StrongRecoveryPassphrase!99"},
    )
    assert exp_resp.status_code == 200
    bundle_str = exp_resp.json()["bundle"]

    # Wrong passphrase rejected cleanly
    bad_restore = auth_client.post(
        "/api/v1/research/secrets/recovery/restore",
        json={"bundle": bundle_str, "recovery_passphrase": "WrongPassphrase99!"},
    )
    assert bad_restore.status_code == 422

    # Delete .vault.key, restore bundle, and recover original v2 encrypted secret
    secrets_vault.vault_key_path(settings).unlink()
    good_restore = auth_client.post(
        "/api/v1/research/secrets/recovery/restore",
        json={"bundle": bundle_str, "recovery_passphrase": "StrongRecoveryPassphrase!99"},
    )
    assert good_restore.status_code == 200
    assert good_restore.json()["restored"] is True
    assert secrets_vault.load_vault(settings).openai_api_key == "sk-legacy-v1-secret-999"
    secrets_resp = auth_client.get("/api/v1/research/secrets")
    assert secrets_resp.status_code == 200
    assert "sk-legacy-v1-secret-999" not in secrets_resp.text
    assert secrets_resp.json()["openai"]["configured"] is True
    assert secrets_resp.json()["vault_encryption"]["version"] == 2


def test_relational_intelligence_persistence_ownership_and_alembic_dual_dialect(
    auth_client: TestClient, practice_engine, monkeypatch, tmp_path
) -> None:
    future_date = (datetime.now(UTC) + timedelta(days=365)).strftime("%Y-%m-%d")

    async def _cms_with_dup(*_args, **_kwargs):
        return {
            "results": [
                {
                    "number": "1666777888",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "Maya Patel Cardiology Clinic",
                        "enumeration_date": future_date,
                    },
                    "taxonomies": [{"primary": True, "desc": "Cardiology"}],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "250 Oak St",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60611",
                            "telephone_number": "312-555-0144",
                        }
                    ],
                },
                {
                    "number": "1666777889",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "Patel Heart Care LLC",
                        "enumeration_date": "2025-01-15",
                    },
                    "taxonomies": [{"primary": True, "desc": "Cardiology"}],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "250 Oak St",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60611",
                            "telephone_number": "312-555-0144",
                        }
                    ],
                },
            ]
        }

    monkeypatch.setattr("app.services.npi.query_cms_registry", _cms_with_dup)
    resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Cardiology",
            "country": "US",
            "state": "IL",
            "city": "Chicago",
            "limit": 10,
            "sources": {
                "npi": True,
                "google_maps": False,
                "websites": False,
                "search_engines": False,
                "social_media": False,
                "doximity": False,
                "ai_cross_reference": False,
            },
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["duplicates_removed"] == 1
    item = data["items"][0]
    assert item["ownership_type"] in {"solo_independent", "small_group_independent"}
    assert "verification_score" in item and "rcm_opportunity_score" in item
    assert item["service_recommendations"]

    # Relational models populated in existing schema without duplicate model tables
    with Session(practice_engine) as session:
        assert session.scalars(select(Practice)).all()
        assert session.scalars(select(ResearchSource)).all()
        assert session.scalars(select(ResearchSubject)).all()
        assert session.scalars(select(ResearchEvidence)).all()
        assert session.scalars(select(VerificationHistory)).all()
        assert session.scalars(select(ResearchJob)).all()
        assert session.scalars(select(DuplicateCandidate)).all()
        assert session.scalars(select(DataQualityIssue)).all()

    # Alembic SQLite upgrade AND offline PostgreSQL DDL generation succeed
    api_dir = Path(__file__).resolve().parents[1]
    sqlite_mig_db = tmp_path / "alembic-check.sqlite"
    sqlite_url = f"sqlite:///{sqlite_mig_db}"
    monkeypatch.setenv("MIGRATION_DATABASE_URL", sqlite_url)
    cfg = Config(str(api_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(api_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", sqlite_url)
    command.upgrade(cfg, "head")
    mig_engine = create_engine(sqlite_url)
    insp = inspect(mig_engine)
    practice_cols = {c["name"] for c in insp.get_columns("practices")}
    expected_cols = {
        "ownership_type",
        "rcm_opportunity_score",
        "verification_reliability_score",
    }
    assert expected_cols <= practice_cols
    mig_engine.dispose()

    pg_url = "postgresql+psycopg://healthcare_runtime:test@127.0.0.1:5432/healthcare_leads"
    monkeypatch.setenv("MIGRATION_DATABASE_URL", pg_url)
    pg_cfg = Config(str(api_dir / "alembic.ini"))
    pg_cfg.set_main_option("script_location", str(api_dir / "alembic"))
    pg_cfg.set_main_option("sqlalchemy.url", pg_url)
    command.upgrade(pg_cfg, "head", sql=True)


def test_standalone_sqlite_lifespan_boot_and_session_persistence(tmp_path) -> None:
    cache_path = str(tmp_path / "standalone-cache.sqlite")
    standalone_settings = Settings(
        app_environment="development",
        standalone_mode=True,
        discovery_cache_path=cache_path,
    )
    app1 = create_app(standalone_settings)
    with TestClient(app1) as c1:
        st1 = c1.get("/api/v1/auth/status").json()
        assert st1 == {"initialized": False, "standalone_mode": True}
        boot = c1.post(
            "/api/v1/auth/bootstrap",
            json={"email": "local@clinic.org", "password": "LocalAdminPassword123!"},
        )
        assert boot.status_code == 201
        put_saved = c1.put(
            "/api/v1/research/saved-leads",
            json={"items": [{"id": "standalone-1", "name": "Oak Clinic"}]},
        )
        assert put_saved.status_code == 200

    # New app instance on same standalone directory preserves user, JWT secret, and saved leads
    app2 = create_app(
        Settings(
            app_environment="development",
            standalone_mode=True,
            discovery_cache_path=cache_path,
        )
    )
    with TestClient(app2) as c2:
        st2 = c2.get("/api/v1/auth/status").json()
        assert st2 == {"initialized": True, "standalone_mode": True}
        login = c2.post(
            "/api/v1/auth/login",
            json={"email": "local@clinic.org", "password": "LocalAdminPassword123!"},
        )
        assert login.status_code == 200
        saved = c2.get("/api/v1/research/saved-leads").json()
        assert [row["id"] for row in saved] == ["standalone-1"]


def test_security_pinned_webhook_proxy_header_guard_account_rl_and_headers(
    tmp_path,
) -> None:
    """Verify IP-pinned webhook POST, TRUST_PROXY_HEADERS guard, per-email RL, and CSP/HSTS."""
    from app.core.rate_limit import reset_rate_limits
    from app.services.outbound import OutboundPolicyError, post_json_https_pinned

    captured_conn: dict[str, object] = {}

    class _FakeResp:
        status = 302

        def read(self, *_a):
            return b""

    class _FakeConn:
        def __init__(self, host, port, address, timeout, ctx):
            captured_conn["host"] = host
            captured_conn["address"] = address

        def request(self, method, target, body=None, headers=None):
            captured_conn["method"] = method
            captured_conn["target"] = target

        def getresponse(self):
            return _FakeResp()

        def close(self):
            pass

    status_code = post_json_https_pinned(
        "https://hooks.example.com/leadx",
        {"count": 1},
        resolver=lambda _h, _p: ["93.184.216.34"],
        connection_factory=_FakeConn,
    )
    assert status_code == 302  # Returned directly without following redirects
    assert captured_conn["host"] == "hooks.example.com"
    assert captured_conn["address"] == "93.184.216.34"
    assert captured_conn["method"] == "POST"

    with pytest.raises(OutboundPolicyError):
        post_json_https_pinned(
            "https://rebind.example.com/hook",
            {"count": 1},
            resolver=lambda _h, _p: ["127.0.0.1"],
            connection_factory=_FakeConn,
        )

    # TRUST_PROXY_HEADERS=False ignores spoofed X-Forwarded-For & applies per-email throttle
    reset_rate_limits()
    cache_path = str(tmp_path / "sec-proto.sqlite")
    app = create_app(
        Settings(
            app_environment="development",
            standalone_mode=True,
            discovery_cache_path=cache_path,
            rate_limit_auth_per_minute=2,
            trust_proxy_headers=False,
        )
    )
    with TestClient(app) as c:
        h_resp = c.get("/api/v1/health", headers={"X-Forwarded-Proto": "https"})
        assert h_resp.status_code == 200
        assert "default-src 'none'" in h_resp.headers.get("Content-Security-Policy", "")
        assert "max-age=" in h_resp.headers.get("Strict-Transport-Security", "")

        for idx in range(2):
            r = c.post(
                "/api/v1/auth/login",
                json={"email": "victim@clinic.org", "password": "wrong-password-1"},
                headers={"X-Forwarded-For": f"203.0.113.{idx + 1}"},
            )
            assert r.status_code == 401
        r_blocked = c.post(
            "/api/v1/auth/login",
            json={"email": "victim@clinic.org", "password": "wrong-password-1"},
            headers={"X-Forwarded-For": "203.0.113.99"},
        )
        assert r_blocked.status_code == 429
    reset_rate_limits()
