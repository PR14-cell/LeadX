import pytest
from fastapi.testclient import TestClient

from app.schemas.research import AICrossReferenceRequest
from app.services.ai_reasoning import heuristic_cross_reference


def test_ai_cross_reference_exact_match():
    req = AICrossReferenceRequest(
        npi="1234567890",
        practice_name="Midwest Heart & Vascular Clinic",
        npi_official_name="Midwest Heart and Vascular Clinic LLC",
        npi_official_address="100 Medical Center Blvd, Chicago, IL 60611",
        state="IL",
        city="Chicago",
        website_text_sample="We utilize Epic Systems and MyChart for direct patient record access.",
    )
    result = heuristic_cross_reference(req)

    assert result.verification_confidence >= 80.0
    assert result.match_status in ("VERIFIED_EXACT", "VERIFIED_HIGH_CONFIDENCE")
    assert "Epic Systems" in result.detected_ehr_tech
    assert result.detected_patient_portal == "Epic MyChart"
    assert "Illinois" in result.b2b_sales_angle or "IL" in result.b2b_sales_angle


def test_ai_cross_reference_discrepancy_alert():
    req = AICrossReferenceRequest(
        npi="9876543210",
        practice_name="Sunset Dental & Orthodontics",
        npi_official_name="Apex Oncology Center LLC",
        npi_official_address="500 Ocean Ave, Miami, FL 33101",
        state="CA",  # Mismatch: FL vs CA
        city="Los Angeles",
    )
    result = heuristic_cross_reference(req)

    assert result.verification_confidence < 75.0
    assert len(result.discrepancies) >= 1
    fields = [d.field for d in result.discrepancies]
    assert "entity_name" in fields or "jurisdiction_state" in fields


def test_ai_cross_reference_catches_generic_stopword_overlap():
    req = AICrossReferenceRequest(
        npi="9876543210",
        practice_name="Sunset Medical Clinic",
        npi_official_name="Apex Medical Clinic LLC",
        npi_official_address="500 Ocean Ave, Chicago, IL 60611",
        state="IL",
    )
    result = heuristic_cross_reference(req)
    fields = [d.field for d in result.discrepancies]
    assert "entity_name" in fields
    assert result.verification_confidence < 85.0


def test_discover_all_sources_endpoint(auth_client: TestClient, monkeypatch):
    async def _fake_cms(*args, **kwargs):
        return {
            "results": [
                {
                    "number": "1112223334",
                    "enumeration_type": "NPI-2",
                    "basic": {"organization_name": "Midwest Heart Clinic"},
                    "taxonomies": [{"primary": True, "desc": "Cardiology"}],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "200 Michigan Ave",
                            "city": "Chicago",
                            "state": "IL",
                            "telephone_number": "312-555-0199",
                        }
                    ],
                }
            ]
        }

    monkeypatch.setattr("app.services.npi.query_cms_registry", _fake_cms)
    resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Cardiology",
            "state": "IL",
            "city": "Chicago",
            "limit": 10,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["source_mode"] == "live_cms_and_ai"
    assert data["total_count"] == 1
    assert data["items"][0]["npi"] == "1112223334"
    assert data["items"][0]["name"] == "Midwest Heart Clinic"
    assert data["items"][0]["google_maps_url"] is None
    assert data["items"][0]["doximity_url"] is None


def test_onsite_html_scraper_extracts_socials_emails_and_providers():
    from app.services.onsite_scraper import parse_onsite_html

    sample_html = """
    <html>
      <body>
        <h1>Chicago Heart Specialists</h1>
        <p>Led by Dr. Elena Vance and Dr. Marcus Sterling with Dr. Sarah Chen.</p>
        <p>Currently accepting new patients. Telehealth virtual visit available via MyChart.</p>
        <a href="mailto:appointments@chicagoheart.com">Email us</a>
        <a href="https://www.linkedin.com/company/chicago-heart">LinkedIn</a>
        <a href="https://www.facebook.com/chicagoheart">Facebook</a>
        <a href="https://www.instagram.com/chicagoheartclinic">Instagram</a>
      </body>
    </html>
    """
    res = parse_onsite_html("https://chicagoheart.com", sample_html)
    assert res.email == "appointments@chicagoheart.com"
    assert res.linkedin_url == "https://www.linkedin.com/company/chicago-heart"
    assert res.facebook_url == "https://www.facebook.com/chicagoheart"
    assert res.instagram_url == "https://www.instagram.com/chicagoheartclinic"
    assert "Epic Systems" in res.detected_ehr
    assert res.detected_portal == "MyChart"
    assert res.estimated_providers_onsite == 3
    assert res.accepting_new_patients is True
    assert res.telehealth_available is True


def test_google_maps_cross_reference_discovery_and_integrations_status(
    auth_client: TestClient, monkeypatch
):
    from app.services.google_maps import GooglePlaceRecord
    from app.services.onsite_scraper import OnsiteIntelligence

    async def _fake_gmaps(*args, **kwargs):
        return [
            GooglePlaceRecord(
                place_id="place_1",
                name="Midwest Heart Clinic",
                formatted_address="200 Michigan Ave, Chicago, IL 60611",
                city="Chicago",
                state="IL",
                postal_code="60611",
                phone="(312) 555-0199",
                website_url="https://midwestheart.org",
                rating=4.9,
                reviews_count=187,
                business_status="OPERATIONAL",
                google_maps_url="https://maps.google.com/?cid=12345",
            )
        ]

    async def _fake_cms(*args, **kwargs):
        return {
            "results": [
                {
                    "number": "1112223334",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "Midwest Heart Clinic PC",
                        "authorized_official_first_name": "Robert",
                        "authorized_official_last_name": "Miller",
                        "authorized_official_title_or_position": "President, MD",
                    },
                    "taxonomies": [{"primary": True, "desc": "Cardiology"}],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "200 Michigan Ave",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60611",
                            "telephone_number": "312-555-0199",
                        }
                    ],
                }
            ]
        }

    async def _fake_onsite(url: str, **kwargs):
        return OnsiteIntelligence(
            website_url=url,
            reachable=True,
            email="care@midwestheart.org",
            emails=["care@midwestheart.org"],
            linkedin_url="https://linkedin.com/company/midwest-heart",
            detected_ehr=["Epic Systems"],
            estimated_providers_onsite=8,
        )

    monkeypatch.setattr("app.services.google_maps.search_google_places", _fake_gmaps)
    monkeypatch.setattr("app.services.npi.query_cms_registry", _fake_cms)
    monkeypatch.setattr("app.services.onsite_scraper.scrape_onsite_website", _fake_onsite)

    status_resp = auth_client.get("/api/v1/research/integrations/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["npi_registry_status"] == "live"

    resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Cardiology",
            "state": "IL",
            "city": "Chicago",
            "postal_code": "60611",
            "office_size": "medium",
            "limit": 10,
            "api_overrides": {"google_maps_api_key": "fake-session-test-key"},
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["source_mode"] == "live_google_maps_npi_ai"
    assert data["google_maps_connected"] is True
    assert data["total_count"] == 1
    item = data["items"][0]
    assert item["facility_name"] == "Midwest Heart Clinic"
    assert item["provider_name"] == "Robert Miller (President, MD)"
    assert item["rating"] == 4.9
    assert item["reviews_count"] == 187
    assert item["users_count"] == 8
    assert item["email"] == "care@midwestheart.org"
    assert item["npi"] == "1112223334"


def test_ai_cross_reference_endpoint(auth_client: TestClient):
    resp = auth_client.post(
        "/api/v1/research/ai-cross-reference",
        json={
            "npi": "1122334455",
            "practice_name": "Pacific Health Cardiology",
            "npi_official_name": "Pacific Health Cardiology Medical Group",
            "npi_official_address": "777 Hospital Way, Los Angeles, CA 90001",
            "state": "CA",
            "city": "Los Angeles",
            "website_text_sample": "Powered by athenahealth and AthenaCommunicator portal.",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "verification_confidence" in data
    assert "match_status" in data
    assert "athenahealth" in data["detected_ehr_tech"]
    assert data["detected_patient_portal"] == "athenaCommunicator"
    assert data["verification_confidence"] >= 80.0


def test_double_validation_deduplication_rule(auth_client: TestClient):
    items = [
        {
            "id": "1",
            "facility_name": "Aspen Dental",
            "address": "100 Main St, Chicago, IL 60601",
            "city": "Chicago",
            "postal_code": "60601",
            "phone": "312-555-0100",
            "npi": "1000000001",
        },
        # Only 1 signal matches (same chain name), DIFFERENT address/phone/NPI -> NOT duplicate
        {
            "id": "2",
            "facility_name": "Aspen Dental",
            "address": "500 Oak St, Evanston, IL 60201",
            "city": "Evanston",
            "postal_code": "60201",
            "phone": "847-555-0200",
            "npi": "1000000002",
        },
        # 2 signals match (phone + address), even with slightly different name -> DUPLICATE!
        {
            "id": "3",
            "facility_name": "Aspen Dental Group PC",
            "address": "100 Main St Ste 200, Chicago, IL 60601",
            "city": "Chicago",
            "postal_code": "60601",
            "phone": "(312) 555-0100",
            "email": "frontdesk@aspendental-chicago.com",
        },
    ]
    resp = auth_client.post("/api/v1/research/deduplicate", json={"items": items})
    assert resp.status_code == 200
    data = resp.json()
    assert data["before_count"] == 3
    assert data["after_count"] == 2
    assert data["duplicates_removed"] == 1
    # Email from merged duplicate should be preserved on record #1
    assert data["items"][0]["email"] == "frontdesk@aspendental-chicago.com"


def test_discovery_cache_revalidate_history_and_country(
    auth_client: TestClient, monkeypatch
):
    call_counter = {"cms": 0}

    async def _fake_cms(*args, **kwargs):
        call_counter["cms"] += 1
        return {
            "results": [
                {
                    "number": "1231231234",
                    "enumeration_type": "NPI-2",
                    "basic": {"organization_name": "Lakeview Care Clinic"},
                    "taxonomies": [{"primary": True, "desc": "Primary Care"}],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "300 Clark St",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60657",
                            "telephone_number": "312-555-0333",
                        }
                    ],
                }
            ]
        }

    monkeypatch.setattr("app.services.npi.query_cms_registry", _fake_cms)

    req_body = {
        "category": "Primary Care",
        "country": "US",
        "state": "IL",
        "city": "Chicago",
        "postal_code": "60657",
        "limit": 5,
    }
    first = auth_client.post("/api/v1/research/discover", json=req_body)
    assert first.status_code == 200
    assert first.json()["from_cache"] is False
    first_calls = call_counter["cms"]
    assert first_calls >= 1

    # Second identical search hits cache without calling CMS again
    second = auth_client.post("/api/v1/research/discover", json=req_body)
    assert second.status_code == 200
    assert second.json()["from_cache"] is True
    assert call_counter["cms"] == first_calls

    # Revalidate with force_refresh=True hits CMS again
    third = auth_client.post(
        "/api/v1/research/discover", json={**req_body, "force_refresh": True}
    )
    assert third.status_code == 200
    assert third.json()["from_cache"] is False
    assert call_counter["cms"] > first_calls

    # History contains all 3 runs and can load/delete a run
    hist_resp = auth_client.get("/api/v1/research/history")
    assert hist_resp.status_code == 200
    hist = hist_resp.json()
    assert len(hist) == 3
    run_id = hist[0]["id"]

    load_resp = auth_client.get(f"/api/v1/research/history/{run_id}")
    assert load_resp.status_code == 200
    assert load_resp.json()["items"][0]["npi"] == "1231231234"

    del_resp = auth_client.delete(f"/api/v1/research/history/{run_id}")
    assert del_resp.status_code == 204


def test_country_canada_and_streaming_live_numbers(auth_client: TestClient):
    import json

    resp = auth_client.post(
        "/api/v1/research/discover/stream",
        json={
            "category": "Dental",
            "country": "CA",
            "state": "ON",
            "city": "Toronto",
            "limit": 5,
            "allow_demo_fallback": True,
        },
    )
    assert resp.status_code == 200
    lines = [json.loads(line) for line in resp.text.strip().splitlines() if line.strip()]
    stages = [e["stage"] for e in lines]
    assert "sources_fetched" in stages
    assert "dedupe" in stages
    assert "complete" in stages
    final = lines[-1]["response"]
    assert final["items"][0]["country"] == "CA"
    assert final["items"][0]["state"] == "ON"
    assert final["items"][0]["is_demo_data"] is True


def test_onsite_scraper_obfuscated_email_and_contact_subpage():
    from app.services.onsite_scraper import find_contact_subpage_url, parse_onsite_html

    home_html = """
    <html><body>
      <p>Reach us at frontdesk [at] sunnyclinic.org</p>
      <a href="/contact-us">Contact Us</a>
    </body></html>
    """
    parsed = parse_onsite_html("https://sunnyclinic.org", home_html)
    assert parsed.email == "frontdesk@sunnyclinic.org"
    sub = find_contact_subpage_url("https://sunnyclinic.org", home_html)
    assert sub == "https://sunnyclinic.org/contact-us"


def test_complete_country_regions_and_resolution(auth_client: TestClient):
    from app.services.regions import REGIONS_BY_COUNTRY, resolve_region_name

    assert len(REGIONS_BY_COUNTRY["US"]) == 52  # 50 states + DC + PR
    assert len(REGIONS_BY_COUNTRY["CA"]) == 13  # 10 provinces + 3 territories
    assert len(REGIONS_BY_COUNTRY["UK"]) == 13  # nations + England regions
    assert len(REGIONS_BY_COUNTRY["AU"]) == 8  # 6 states + 2 territories
    assert len(REGIONS_BY_COUNTRY["IN"]) == 36  # 28 states + 8 union territories

    assert resolve_region_name("US", "WY") == "Wyoming"
    assert resolve_region_name("CA", "QC") == "Quebec"
    assert resolve_region_name("UK", "YH") == "Yorkshire and the Humber"
    assert resolve_region_name("AU", "TAS") == "Tasmania"
    assert resolve_region_name("IN", "OD") == "Odisha"
    assert resolve_region_name("IN", "UK") == "Uttarakhand"

    resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Dental",
            "country": "IN",
            "state": "OD",
            "limit": 5,
            "allow_demo_fallback": True,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["items"][0]["country"] == "IN"
    assert data["items"][0]["state"] == "OD"
    assert data["items"][0]["city"] == "Odisha"
    assert data["items"][0]["is_demo_data"] is True


def test_private_vault_storage_never_exposes_plaintext_keys(
    auth_client: TestClient, settings
):
    from app.services import secrets_vault

    secret_gmaps = "AIzaSyPrivateTestGoogleMapsKey123456"
    secret_gemini = "AIzaSyPrivateTestGeminiKey987654"
    secret_openai = "sk-proj-PrivateTestOpenAIKey654321"

    save_resp = auth_client.put(
        "/api/v1/research/secrets",
        json={
            "google_maps_api_key": secret_gmaps,
            "gemini_api_key": secret_gemini,
            "openai_api_key": secret_openai,
            "openai_model": "gpt-4o-mini",
            "ai_provider": "openai",
        },
    )
    assert save_resp.status_code == 200
    body = save_resp.text
    assert secret_gmaps not in body
    assert secret_gemini not in body
    assert secret_openai not in body

    data = save_resp.json()
    assert data["google_maps"]["configured"] is True
    assert data["google_maps"]["source"] == "vault"
    assert data["google_maps"]["masked_hint"] == "AIza••••3456"
    assert data["gemini"]["configured"] is True
    assert data["openai"]["configured"] is True
    assert data["ai_provider"] == "openai"
    assert data["active_ai_model"] == "gpt-4o-mini"

    # Encrypted vault file on disk must not contain raw secret strings
    raw_disk = secrets_vault.vault_file_path(settings).read_text(encoding="utf-8")
    assert secret_gmaps not in raw_disk
    assert secret_gemini not in raw_disk
    assert secret_openai not in raw_disk

    # GET endpoints expose masked metadata only
    status_resp = auth_client.get("/api/v1/research/secrets")
    assert status_resp.status_code == 200
    assert secret_openai not in status_resp.text
    assert status_resp.json()["openai"]["masked_hint"] == "sk-p••••4321"

    integ_resp = auth_client.get("/api/v1/research/integrations/status")
    assert integ_resp.status_code == 200
    assert integ_resp.json()["google_maps_configured"] is True
    assert integ_resp.json()["openai_configured"] is True

    # Clearing removes keys cleanly
    clear_resp = auth_client.put(
        "/api/v1/research/secrets",
        json={"clear_google_maps": True, "clear_openai": True, "ai_provider": "auto"},
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["google_maps"]["configured"] is False
    assert clear_resp.json()["openai"]["configured"] is False


def test_real_provider_routing_headers_and_verification(
    auth_client: TestClient, monkeypatch
):
    captured: dict[str, object] = {}

    class _FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload
            self.text = str(payload)

        def json(self):
            return self._payload

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            captured["gmaps_headers"] = headers or {}
            return _FakeResp(
                403,
                {"error": {"message": "Places API (New) has not been used in project 123"}},
            )

    class _FakeSyncClient:
        is_closed = False

        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def close(self):
            self.is_closed = True

        def post(self, url, headers=None, json=None, **_kwargs):
            captured["last_url"] = url
            captured["last_headers"] = headers or {}
            if "generativelanguage.googleapis.com" in url:
                return _FakeResp(
                    200,
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": (
                                                '{"verification_confidence": 96.0, '
                                                '"match_status": "VERIFIED_EXACT", '
                                                '"ai_reasoning": "Gemini verified clinic.", '
                                                '"discrepancies": [], '
                                                '"detected_ehr_tech": ["Epic Systems"], '
                                                '"detected_patient_portal": "MyChart", '
                                                '"b2b_sales_angle": "Pitch intake."}'
                                            )
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                )
            return _FakeResp(
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    '{"verification_confidence": 94.0, '
                                    '"match_status": "VERIFIED_EXACT", '
                                    '"ai_reasoning": "OpenAI verified clinic.", '
                                    '"discrepancies": [], '
                                    '"detected_ehr_tech": ["athenahealth"], '
                                    '"detected_patient_portal": null, '
                                    '"b2b_sales_angle": "Pitch automation."}'
                                )
                            }
                        }
                    ]
                },
            )

    from app.services import ai_reasoning as _ai_svc

    monkeypatch.setattr("app.services.google_maps.httpx.AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr("app.services.ai_reasoning.httpx.Client", _FakeSyncClient)
    monkeypatch.setattr(_ai_svc, "_SHARED_HTTP_CLIENT", None)

    # 1. Google Maps verification surfaces actionable fix without leaking secret key
    gmaps_test = auth_client.post(
        "/api/v1/research/secrets/verify",
        json={"provider": "google_maps", "api_key": "AIzaSySecretGmapsTest"},
    )
    assert gmaps_test.status_code == 200
    assert gmaps_test.json()["ok"] is False
    assert "Places API (New)" in gmaps_test.json()["message"]
    assert "AIzaSySecretGmapsTest" not in gmaps_test.json()["message"]

    # 2. Gemini sends key in x-goog-api-key header, NOT in URL query params
    auth_client.put(
        "/api/v1/research/secrets",
        json={"gemini_api_key": "AIzaSyVaultGeminiKey99", "ai_provider": "gemini"},
    )
    ai_gemini = auth_client.post(
        "/api/v1/research/ai-cross-reference",
        json={"practice_name": "Northside Heart Clinic"},
    )
    assert ai_gemini.status_code == 200
    assert ai_gemini.json()["llm_model_used"] == "gemini-2.5-flash"
    assert "key=" not in str(captured["last_url"])
    assert captured["last_headers"]["x-goog-api-key"] == "AIzaSyVaultGeminiKey99"  # type: ignore[index]

    # 3. Auto-provider with sk- override key routes cleanly to OpenAI instead of Gemini
    ai_openai = auth_client.post(
        "/api/v1/research/ai-cross-reference",
        json={
            "practice_name": "Northside Heart Clinic",
            "api_overrides": {"ai_provider": "auto", "ai_api_key": "sk-proj-testkey123"},
        },
    )
    assert ai_openai.status_code == 200
    assert "openai.com" in str(captured["last_url"])
    assert ai_openai.json()["llm_model_used"] == "gpt-4o-mini"


def test_manual_cms_nppes_setup_and_verify(auth_client: TestClient, monkeypatch):
    initial = auth_client.get("/api/v1/research/secrets")
    assert initial.status_code == 200
    assert initial.json()["cms_nppes"]["configured"] is False

    async def _fake_cms(*args, **kwargs):
        return {"results": [{"number": "1234567890"}]}

    monkeypatch.setattr("app.services.npi.query_cms_registry", _fake_cms)

    verify = auth_client.post(
        "/api/v1/research/secrets/verify",
        json={"provider": "cms_nppes", "base_url": "https://npiregistry.cms.hhs.gov/api/"},
    )
    assert verify.status_code == 200
    assert verify.json()["ok"] is True

    saved = auth_client.put(
        "/api/v1/research/secrets",
        json={"cms_npi_url": "https://npiregistry.cms.hhs.gov/api/", "cms_npi_enabled": True},
    )
    assert saved.status_code == 200
    assert saved.json()["cms_nppes"]["configured"] is True
    assert saved.json()["cms_nppes"]["source"] == "vault"

    cleared = auth_client.put(
        "/api/v1/research/secrets",
        json={"clear_cms_npi": True},
    )
    assert cleared.status_code == 200
    assert cleared.json()["cms_nppes"]["configured"] is False


def test_onsite_scraper_cfemail_jsonld_agency_filter_and_subpages():
    from app.services.onsite_scraper import (
        _decode_cfemail,
        find_subpage_urls,
        parse_onsite_html,
    )

    # Known XOR byte 0x12 encoded for "care@heartclinic.org"
    encoded = "12" + "".join(f"{ord(ch) ^ 0x12:02x}" for ch in "care@heartclinic.org")
    assert _decode_cfemail(encoded) == "care@heartclinic.org"

    html = f"""
    <html>
      <head>
        <script type="application/ld+json">
        {{
          "@type": "MedicalClinic",
          "name": "Heart Clinic",
          "email": "appointments@heartclinic.org",
          "employee": [{{"@type": "Physician"}}, {{"@type": "Physician"}}, {{"@type": "Physician"}}]
        }}
        </script>
      </head>
      <body>
        <span class="__cf_email__" data-cfemail="{encoded}">[email protected]</span>
        <footer>Built by <a href="mailto:dev@coolwebdesign.com">dev@coolwebdesign.com</a></footer>
        <a href="/contact">Contact</a>
        <a href="/providers">Providers</a>
        <a href="/locations">Locations</a>
      </body>
    </html>
    """
    parsed = parse_onsite_html("https://www.heartclinic.org", html)
    assert "appointments@heartclinic.org" in parsed.emails
    assert "care@heartclinic.org" in parsed.emails
    assert "dev@coolwebdesign.com" not in parsed.emails
    assert parsed.estimated_providers_onsite >= 3

    subs = find_subpage_urls("https://www.heartclinic.org", html, limit=3)
    assert "https://www.heartclinic.org/contact" in subs
    assert "https://www.heartclinic.org/providers" in subs


def test_search_engine_domain_filter_and_batch_zip_plus_saved_leads(
    auth_client: TestClient, monkeypatch
):
    from app.services.search_engines import extract_candidate_website_from_html

    ddg_html = """
    <a href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.healthgrades.com%2Fclinic">HG</a>
    <a href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.yelp.com%2Fbiz%2Flakeview">Yelp</a>
    <a href="//duckduckgo.com/l/?uddg=https%3A%2F%2Flakeviewdentalchicago.com%2Fcontact">Clinic</a>
    """
    picked = extract_candidate_website_from_html(ddg_html, "Lakeview Dental Partners")
    assert picked == "https://lakeviewdentalchicago.com"

    # Multi-ZIP batch discovery + saved leads persistence CRUD + CSV enrich
    zips_queried: list[str] = []

    async def _fake_cms(params, *args, **kwargs):
        z = params.get("postal_code")
        if z:
            zips_queried.append(z)
        return {
            "results": [
                {
                    "number": f"19999{z or '00000'}"[:10],
                    "enumeration_type": "NPI-2",
                    "basic": {"organization_name": f"Loop Clinic {z or 'Main'}"},
                    "taxonomies": [{"primary": True, "desc": "Dentist"}],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": f"{z or '100'} State St",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": z or "60601",
                            "telephone_number": f"312-555-{(z or '0100')[-4:]}",
                        }
                    ],
                }
            ]
        }

    monkeypatch.setattr("app.services.npi.query_cms_registry", _fake_cms)

    batch_resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Dental",
            "country": "US",
            "state": "IL",
            "city": "Chicago",
            "postal_code": "60601, 60611",
            "limit": 10,
        },
    )
    assert batch_resp.status_code == 200
    assert "60601" in zips_queried
    assert "60611" in zips_queried

    leads = batch_resp.json()["items"]
    put_resp = auth_client.put("/api/v1/research/saved-leads", json={"items": leads})
    assert put_resp.status_code == 200
    assert put_resp.json()["saved"] == len(leads)

    get_saved = auth_client.get("/api/v1/research/saved-leads")
    assert get_saved.status_code == 200
    assert len(get_saved.json()) == len(leads)

    lead_id = leads[0]["id"]
    patch_resp = auth_client.patch(
        f"/api/v1/research/saved-leads/{lead_id}", json={"outreach_status": "contacted"}
    )
    assert patch_resp.status_code == 200
    reloaded = auth_client.get("/api/v1/research/saved-leads").json()
    matched = next(item for item in reloaded if item["id"] == lead_id)
    assert matched["outreach_status"] == "contacted"

    csv_resp = auth_client.post(
        "/api/v1/research/enrich-csv",
        json={
            "rows": [
                {
                    "name": "Loop Clinic 60601",
                    "city": "Chicago",
                    "state": "IL",
                    "postal_code": "60601",
                }
            ],
            "scrape_websites": False,
        },
    )
    assert csv_resp.status_code == 200
    assert csv_resp.json()["total_count"] == 1


def test_priority_newly_opened_small_direct_and_bing_directory_matches(
    auth_client: TestClient, monkeypatch
):
    from app.services.lead_qualifier import classify_phone_type
    from app.services.search_engines import extract_directory_profiles_from_html

    assert classify_phone_type("1-800-555-0199")[0] == "toll_free"
    assert classify_phone_type(
        "312-555-0144", website_text="Please press 1 for scheduling or dial extension 204"
    )[0] == "likely_ivr"
    assert classify_phone_type("312-555-0144", users_count=2)[0] == "main_reception"
    assert (
        classify_phone_type("312-555-0144", users_count=1, is_solo_npi=True)[0]
        == "likely_direct"
    )
    assert (
        classify_phone_type(
            "312-555-0144",
            users_count=1,
            onsite_phone_matched=True,
            sources_corroborated=2,
            is_solo_npi=True,
        )[0]
        == "verified_direct"
    )

    bing_html = """
    <a href="https://www.yelp.com/biz/lakeview-dental-chicago">Lakeview Dental - Chicago, IL</a>
    <a href="https://www.doximity.com/pub/dr-lakeview-dental-md">Dr Lakeview on Doximity</a>
    <a href="https://www.healthgrades.com/dentist/lakeview-dental">Lakeview Dental Healthgrades</a>
    <a href="https://www.linkedin.com/company/lakeview-dental-chicago">Lakeview Dental LinkedIn</a>
    <a href="https://www.yelp.com/biz/unrelated-pizza-shop">Pizza Shop</a>
    """
    prof = extract_directory_profiles_from_html(
        bing_html, "Lakeview Dental Clinic", engine_label="Bing"
    )
    assert prof.yelp_url == "https://www.yelp.com/biz/lakeview-dental-chicago"
    assert prof.doximity_url == "https://www.doximity.com/pub/dr-lakeview-dental-md"
    assert prof.healthgrades_url == "https://www.healthgrades.com/dentist/lakeview-dental"
    assert prof.linkedin_url == "https://www.linkedin.com/company/lakeview-dental-chicago"
    assert "Bing -> Yelp" in prof.verified_sources
    assert "Bing -> Doximity" in prof.verified_sources

    async def _fake_cms(*args, **kwargs):
        return {
            "results": [
                # Legacy large clinic with 1-800 toll-free line
                {
                    "number": "1000000001",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "Metro Mega Hospital Group",
                        "enumeration_date": "2008-05-10",
                    },
                    "taxonomies": [{"primary": True, "desc": "Dentist"}],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "900 Tower Blvd",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60611",
                            "telephone_number": "800-555-0100",
                        }
                    ],
                },
                # Newly opened smaller solo/direct clinic
                {
                    "number": "1999999992",
                    "enumeration_type": "NPI-1",
                    "basic": {
                        "first_name": "Maya",
                        "last_name": "Patel",
                        "credential": "DDS",
                        "enumeration_date": "2025-11-01",
                    },
                    "taxonomies": [{"primary": True, "desc": "Dentist"}],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "210 Oak St",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60611",
                            "telephone_number": "312-555-0188",
                        }
                    ],
                },
            ]
        }

    monkeypatch.setattr("app.services.npi.query_cms_registry", _fake_cms)
    resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Dental",
            "country": "US",
            "state": "IL",
            "city": "Chicago",
            "priority_mode": "new_direct",
            "limit": 10,
        },
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 2
    # Newly opened small practice with direct local line ranks #1 ahead of 1-800 hospital group
    assert items[0]["npi"] == "1999999992"
    assert items[0]["is_newly_opened"] is True
    assert items[0]["phone_type"] == "likely_direct"
    assert items[1]["phone_type"] == "toll_free"
    assert items[0]["lead_score"] > items[1]["lead_score"]


def test_custom_high_limit_above_fifty_and_validation_cap(
    auth_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed_limits: list[str] = []

    async def _fake_cms(params, **_kwargs):
        observed_limits.append(str(params.get("limit", "")))
        return {
            "results": [
                {
                    "number": f"1555000{idx:03d}",
                    "enumeration_type": "NPI-1",
                    "basic": {"first_name": "Doc", "last_name": f"Lead{idx}", "credential": "MD"},
                    "taxonomies": [{"primary": True, "desc": "Cardiology"}],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": f"{100 + idx} State St",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60611",
                            "telephone_number": f"312-555-{1000 + idx:04d}",
                        }
                    ],
                }
                for idx in range(75)
            ]
        }

    monkeypatch.setattr("app.services.npi.query_cms_registry", _fake_cms)
    resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Cardiology",
            "country": "US",
            "state": "IL",
            "city": "Chicago",
            "limit": 75,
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
    assert observed_limits and int(observed_limits[0]) == 75
    assert len(resp.json()["items"]) == 75

    too_high = auth_client.post(
        "/api/v1/research/discover",
        json={"category": "Cardiology", "limit": 501},
    )
    assert too_high.status_code == 422


def test_new_clinic_low_reviews_minimal_site_and_chain_exclusion(
    auth_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.google_maps import GooglePlaceRecord
    from app.services.lead_qualifier import (
        classify_website_footprint,
        compute_conversion_priority,
        match_corporate_chain,
    )

    assert classify_website_footprint("https://linktr.ee/freshclinic")[0] == "minimal_booking"
    assert classify_website_footprint(None)[0] == "none"
    assert match_corporate_chain("Concentra Urgent Care") == "Concentra"
    assert match_corporate_chain("OSF Medical Group - Peoria") == "OSF"
    assert match_corporate_chain("Oakwood Family Care") is None

    new_score, _ = compute_conversion_priority(
        priority_mode="new_direct",
        users_count=1,
        phone_type="direct_local",
        is_newly_opened=True,
        enum_year=2026,
        recency_note="New clinic (NPI 2026)",
        has_npi=True,
        has_phone=True,
        has_email=True,
        email_mx_valid=True,
        has_website=False,
        rating=None,
        verified_externals=1,
        reviews_count=0,
        website_footprint="minimal_booking",
        address_provider_density=1,
    )
    est_score, _ = compute_conversion_priority(
        priority_mode="new_direct",
        users_count=18,
        phone_type="toll_free",
        is_newly_opened=False,
        enum_year=2009,
        recency_note=None,
        has_npi=True,
        has_phone=True,
        has_email=True,
        email_mx_valid=True,
        has_website=True,
        rating=4.5,
        verified_externals=2,
        reviews_count=240,
        website_footprint="full_site",
        address_provider_density=14,
    )
    assert new_score > est_score

    async def _fake_places(*_args, **_kwargs):
        return [
            GooglePlaceRecord(
                place_id="p_chain",
                name="CityMD Urgent Care - Loop",
                city="Chicago",
                state="IL",
                postal_code="60601",
                phone="312-555-0100",
                website_url="https://www.citymd.com",
                rating=4.3,
                reviews_count=410,
            ),
            GooglePlaceRecord(
                place_id="p_new",
                name="Riverfront Solo Urgent Care",
                city="Chicago",
                state="IL",
                postal_code="60611",
                phone="312-555-0195",
                website_url="https://linktr.ee/riverfrontclinic",
                rating=None,
                reviews_count=4,
            ),
        ]

    async def _empty_cms(*_args, **_kwargs):
        return {"results": []}

    monkeypatch.setattr("app.services.google_maps.search_google_places", _fake_places)
    monkeypatch.setattr("app.services.npi.query_cms_registry", _empty_cms)
    monkeypatch.setattr(
        "app.services.secrets_vault.resolve_effective_secrets",
        lambda settings: type(
            "Eff",
            (),
            {
                "cms_npi_configured": True,
                "cms_npi_url": "https://npiregistry.cms.hhs.gov/api/",
                "cms_npi_api_key": None,
                "google_maps_api_key": "fake-gmaps-key",
                "gemini_api_key": None,
                "openai_api_key": None,
                "ai_provider": "heuristic",
                "gemini_model": "gemini-2.5-flash",
                "openai_model": "gpt-4o-mini",
            },
        )(),
    )

    resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Urgent Care",
            "categories": ["Urgent Care", "Primary Care"],
            "country": "US",
            "state": "IL",
            "states": ["IL"],
            "limit": 25,
            "max_reviews": 20,
            "line_filter": "any",
            "exclude_chains": True,
            "sources": {
                "npi": True,
                "google_maps": True,
                "websites": False,
                "search_engines": False,
                "social_media": False,
                "doximity": False,
                "ai_cross_reference": False,
            },
        },
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["facility_name"] == "Riverfront Solo Urgent Care"
    assert items[0]["phone_type"] == "main_reception"
    assert items[0]["website_footprint"] == "minimal_booking"
    assert items[0]["reviews_count"] == 4
    assert items[0]["is_newly_opened"] is True


def test_shared_director_dedupe_and_excel_records_export(auth_client: TestClient) -> None:
    from app.services.dedupe import deduplicate_records

    rows = [
        {
            "facility_name": "North Clinic",
            "provider_name": "Alex Morgan (Medical Director, MD)",
            "city": "Chicago",
            "website_url": "https://northhealth.org",
            "npi": "1000000001",
            "phone": "312-555-0111",
        },
        {
            "facility_name": "South Branch Clinic",
            "provider_name": "Alex Morgan (Medical Director, MD)",
            "city": "Chicago",
            "website_url": "https://northhealth.org",
            "npi": "1000000002",
            "phone": "312-555-0222",
        },
    ]
    kept, removed, reasons = deduplicate_records(rows, dedupe_shared_directors=True)
    assert len(kept) == 1
    assert removed == 1
    assert "shared_director" in reasons[0]

    excel_resp = auth_client.post(
        "/api/v1/exports/leads/records/excel",
        json={
            "items": [
                {
                    "facility_name": "Riverfront Solo Urgent Care",
                    "provider_name": "Dr. Maya Patel",
                    "specialty": "Urgent Care",
                    "npi": "1999999992",
                    "enumeration_date": "2025-11-01",
                    "is_newly_opened": True,
                    "primary_phone": "312-555-0195",
                    "phone_type": "direct_local",
                    "website_url": "https://linktr.ee/riverfrontclinic",
                    "website_footprint": "minimal_booking",
                    "address_provider_density": 1,
                    "google_reviews_count": 4,
                    "lead_score": 91.5,
                    "outreach_status": "new",
                }
            ]
        },
    )
    assert excel_resp.status_code == 200
    assert "spreadsheetml" in excel_resp.headers["content-type"]
    assert excel_resp.content[:2] == b"PK"


def test_outbound_guard_retry_circuit_breaker_and_reset(auth_client: TestClient) -> None:
    import asyncio

    from app.services import outbound_guard

    outbound_guard.reset_all_guards()
    outbound_guard.set_runtime_policy(
        outbound_guard.HostGuardPolicy(
            api_max_concurrency=1,
            web_max_concurrency=1,
            min_delay_ms=0,
            jitter_ms=0,
            max_retries=1,
            circuit_failures=2,
            circuit_cooldown_sec=60,
            backoff_base_ms=10,
            max_retry_after_sec=0.05,
        )
    )
    try:
        attempts = {"count": 0}

        class _MockAsyncResp:
            def __init__(self, status: int, text: str = "", headers=None):
                self.status_code = status
                self.text = text
                self.headers = headers or {}

        class _MockAsyncClient:
            async def request(self, _method, _url, **_kwargs):
                attempts["count"] += 1
                if attempts["count"] == 1:
                    return _MockAsyncResp(429, headers={"Retry-After": "1"})
                return _MockAsyncResp(200, "ok")

        async def _run() -> None:
            client = _MockAsyncClient()
            res = await outbound_guard.guarded_async_request(
                client,  # type: ignore[arg-type]
                "GET",
                "https://ratelimit.clinic.example/page",
            )
            assert res.status_code == 200
            assert attempts["count"] == 2

            # Challenge page trips breaker immediately
            class _ChallengeClient:
                async def request(self, _method, _url, **_kwargs):
                    return _MockAsyncResp(
                        200, "<html>Checking your browser before accessing</html>"
                    )

            with pytest.raises(outbound_guard.CircuitOpenError):
                await outbound_guard.guarded_async_request(
                    _ChallengeClient(),  # type: ignore[arg-type]
                    "GET",
                    "https://blocked.clinic.example/",
                    check_challenge_body=True,
                )

            # Subsequent call fails fast with CircuitOpenError without hitting network
            with pytest.raises(outbound_guard.CircuitOpenError):
                await outbound_guard.guarded_async_request(
                    _ChallengeClient(),  # type: ignore[arg-type]
                    "GET",
                    "https://blocked.clinic.example/contact",
                )

        asyncio.run(_run())
        warnings = outbound_guard.collect_open_circuit_warnings()
        assert any("blocked.clinic.example" in w for w in warnings)

        reset_resp = auth_client.post("/api/v1/research/outbound/reset")
        assert reset_resp.status_code == 200
        assert all(row["state"] != "open" for row in reset_resp.json()["host_health"])
    finally:
        outbound_guard.set_runtime_policy(None)
        outbound_guard.reset_all_guards()


def test_precheck_signals_and_deep_inspect_ssrf_and_safety_vault(
    auth_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.onsite_scraper import parse_onsite_html

    good = parse_onsite_html(
        "https://newclinic.org",
        (
            "<html><head><title>New Care Clinic | Chicago</title></head>"
            "<body><a href='/book'>Book Appointment Online</a>"
            "<p>frontdesk@newclinic.org</p></body></html>"
        ),
    )
    assert good.site_status == "ok"
    assert good.page_title == "New Care Clinic | Chicago"
    assert good.booking_cta_found is True
    assert good.email == "frontdesk@newclinic.org"

    chal = parse_onsite_html(
        "https://protected.org",
        (
            "<html><head><title>Attention Required! | Cloudflare</title></head>"
            "<body>Verify you are human</body></html>"
        ),
    )
    assert chal.site_status == "challenge"
    assert chal.reachable is False

    # Deep inspect rejects internal/private targets cleanly via SSRF policy
    ssrf_resp = auth_client.post(
        "/api/v1/research/deep-inspect",
        json={"website_url": "https://127.0.0.1/admin"},
    )
    assert ssrf_resp.status_code == 200
    assert ssrf_resp.json()["mode"] == "blocked_policy"
    assert ssrf_resp.json()["site_status"] == "blocked"

    # Deep inspect falls back gracefully when ENABLE_BROWSER_ENRICHMENT=false
    async def _fake_scrape(*_args, **_kwargs):
        return good

    monkeypatch.setattr("app.services.onsite_scraper.scrape_onsite_website", _fake_scrape)
    monkeypatch.setattr(
        "app.services.browser_inspector.validate_https_destination",
        lambda url: ("newclinic.org", 443, "93.184.216.34"),
    )
    ok_resp = auth_client.post(
        "/api/v1/research/deep-inspect",
        json={"website_url": "https://newclinic.org"},
    )
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["mode"] == "http_fallback"
    assert body["page_title"] == "New Care Clinic | Chicago"
    assert body["booking_cta_found"] is True

    # Runtime outbound safety settings persist privately in vault
    save_resp = auth_client.put(
        "/api/v1/research/secrets",
        json={
            "outbound_api_max_concurrency": 3,
            "outbound_web_max_concurrency": 1,
            "outbound_min_delay_ms": 450,
            "outbound_jitter_ms": 150,
            "outbound_max_retries": 2,
            "outbound_circuit_failures": 4,
            "outbound_circuit_cooldown_sec": 90,
        },
    )
    assert save_resp.status_code == 200
    safety = save_resp.json()["outbound_safety"]
    assert safety["api_max_concurrency"] == 3
    assert safety["min_delay_ms"] == 450
    assert safety["circuit_cooldown_sec"] == 90


def test_rdap_domain_age_places_quota_cap_and_warm_cache(
    auth_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    from datetime import UTC, datetime, timedelta

    import httpx

    from app.core.config import get_settings
    from app.services import lead_qualifier, local_cache, onsite_scraper

    override_fn = auth_client.app.dependency_overrides.get(get_settings)
    settings = override_fn() if override_fn else get_settings()
    recent_reg_date = (datetime.now(UTC).date() - timedelta(days=90)).isoformat()
    rdap_calls = {"count": 0}

    class _FakeRdapClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def request(self, method: str, url: str, **_kwargs):
            rdap_calls["count"] += 1
            return httpx.Response(
                200,
                json={
                    "events": [
                        {
                            "eventAction": "registration",
                            "eventDate": f"{recent_reg_date}T12:00:00Z",
                        },
                        {
                            "eventAction": "last changed",
                            "eventDate": f"{recent_reg_date}T13:00:00Z",
                        },
                    ]
                },
                request=httpx.Request(method, url),
            )

    monkeypatch.setattr(httpx, "AsyncClient", _FakeRdapClient)

    async def _run_rdap():
        d1, age1 = await onsite_scraper.check_domain_age_rdap(
            "https://www.freshsolo.health/contact",
            cache_db_path=settings.discovery_cache_path,
        )
        # Second call hits SQLite cache
        d2, age2 = await onsite_scraper.check_domain_age_rdap(
            "https://freshsolo.health",
            cache_db_path=settings.discovery_cache_path,
        )
        return d1, age1, d2, age2

    d1, age1, d2, age2 = asyncio.run(_run_rdap())
    assert d1 == recent_reg_date
    assert age1 is not None and 85 <= age1 <= 95
    assert d2 == recent_reg_date and age2 == age1
    assert rdap_calls["count"] == 1

    # Older individual NPI (2014) + brand-new domain (< 1 year) flags newly launched clinic
    is_new, enum_year, note = lead_qualifier.assess_clinic_recency(
        "2014-05-01", reviews_count=3, users_count=1, domain_age_days=age1
    )
    assert is_new is True
    assert enum_year == 2014
    assert note == "Recent domain & provider NPI"

    score, reasons = lead_qualifier.compute_conversion_priority(
        priority_mode="new_direct",
        users_count=1,
        phone_type="direct_local",
        is_newly_opened=is_new,
        enum_year=enum_year,
        recency_note=note,
        has_npi=True,
        has_phone=True,
        has_email=True,
        email_mx_valid=True,
        has_website=True,
        rating=5.0,
        verified_externals=1,
        reviews_count=3,
        domain_age_days=age1,
    )
    assert score >= 90.0
    assert any("domain" in r.lower() for r in reasons)

    # Save daily Google Places quota + RDAP setting in private vault & verify quota enforcement
    put_resp = auth_client.put(
        "/api/v1/research/secrets",
        json={
            "google_places_daily_quota": 1,
            "rdap_lookup_enabled": True,
        },
    )
    assert put_resp.status_code == 200
    assert put_resp.json()["outbound_safety"]["google_places_daily_quota"] == 1
    assert put_resp.json()["outbound_safety"]["rdap_lookup_enabled"] is True

    # Simulate 1 live Places page call on first query, then verify 2nd query pauses cleanly
    places_calls = {"count": 0}

    async def _fake_places_once(*_args, **kwargs):
        places_calls["count"] += 1
        cb = kwargs.get("on_page_request")
        if cb:
            cb()
        return []

    monkeypatch.setattr("app.services.google_maps.search_google_places", _fake_places_once)
    payload_disc = {
        "category": "Cardiology",
        "country": "US",
        "state": "IL",
        "city": "Evanston",
        "limit": 10,
        "force_refresh": True,
        "api_overrides": {"google_maps_api_key": "fake-places-key-quota-test"},
        "sources": {
            "npi": False,
            "google_maps": True,
            "websites": False,
            "search_engines": False,
            "social_media": False,
            "doximity": False,
            "ai_cross_reference": False,
        },
    }
    first_resp = auth_client.post("/api/v1/research/discover", json=payload_disc)
    assert first_resp.status_code == 200
    assert places_calls["count"] == 1
    assert local_cache.get_daily_quota_usage(settings.discovery_cache_path, "google_places") == 1
    assert local_cache.has_daily_quota(settings.discovery_cache_path, "google_places", 1) is False

    second_resp = auth_client.post("/api/v1/research/discover", json=payload_disc)
    assert second_resp.status_code == 200
    disc_data = second_resp.json()
    assert places_calls["count"] == 1
    assert any("daily quota reached" in w.lower() for w in disc_data["warnings"])

    status_resp = auth_client.get("/api/v1/research/secrets")
    assert status_resp.status_code == 200
    assert status_resp.json()["outbound_safety"]["places_requests_today"] >= 1

    # Warm cache endpoint re-runs recent unique history safely & cleanly
    warm_resp = auth_client.post(
        "/api/v1/research/history/warm-cache",
        json={"limit": 1},
    )
    assert warm_resp.status_code == 200
    warm_data = warm_resp.json()
    assert warm_data["warmed_count"] == 1
    assert warm_data["stopped_early"] is False


def test_security_ssrf_exfiltration_formula_injection_and_prod_hardening(
    auth_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    import openpyxl

    from app.core.config import Settings
    from app.core.security import get_jwt_secret
    from app.main import create_app
    from app.services.exports import generate_discovered_leads_excel
    from app.services.outbound import is_safe_browser_request_url

    # 1. SSRF URL validation rejects metadata, loopback, and internal Docker hostnames
    bad_save = auth_client.put(
        "/api/v1/research/secrets",
        json={"cms_npi_url": "http://169.254.169.254/latest/meta-data/"},
    )
    assert bad_save.status_code == 422

    bad_openai = auth_client.put(
        "/api/v1/research/secrets",
        json={"openai_base_url": "https://db:5432/v1"},
    )
    assert bad_openai.status_code == 422

    # 2. Custom base_url in /secrets/verify never exfiltrates stored vault API keys
    auth_client.put(
        "/api/v1/research/secrets",
        json={
            "cms_npi_url": "https://npiregistry.cms.hhs.gov/api/",
            "cms_npi_api_key": "secret-cms-vault-key",
            "openai_api_key": "sk-secret-openai-vault-key",
        },
    )
    seen_cms: dict[str, str | None] = {"api_key": "UNSET"}

    async def _capture_cms(target_url, *, api_key=None, **_kwargs):
        seen_cms["api_key"] = api_key
        return True, "ok"

    monkeypatch.setattr("app.services.npi.verify_cms_registry", _capture_cms)
    auth_client.post(
        "/api/v1/research/secrets/verify",
        json={"provider": "cms_nppes", "base_url": "https://attacker.example/cms"},
    )
    assert seen_cms["api_key"] is None

    openai_verify = auth_client.post(
        "/api/v1/research/secrets/verify",
        json={"provider": "openai", "base_url": "https://attacker.example/v1"},
    )
    assert openai_verify.status_code == 200
    assert openai_verify.json()["ok"] is False

    # 3. Playwright subresource / redirect guard blocks internal network & local files
    assert is_safe_browser_request_url("https://newclinic.org/appointments") is True
    assert is_safe_browser_request_url("data:image/png;base64,AAAA") is True
    assert is_safe_browser_request_url("file:///etc/passwd") is False
    assert is_safe_browser_request_url("http://127.0.0.1:8000/api/v1/research/secrets") is False
    assert is_safe_browser_request_url("http://169.254.169.254/latest/meta-data/") is False
    assert is_safe_browser_request_url("http://redis:6379/") is False

    # 4. Excel export neutralizes spreadsheet formula injection while preserving numbers
    buf = generate_discovered_leads_excel(
        [
            {
                "facility_name": "=CMD|'/C calc'!A0",
                "provider_name": "@SUM(1+1)",
                "lead_score": 88.5,
            }
        ]
    )
    wb = openpyxl.load_workbook(io.BytesIO(buf.getvalue()))
    ws = wb.active
    assert ws.cell(row=2, column=1).value == "'=CMD|'/C calc'!A0"
    assert ws.cell(row=2, column=2).value == "'@SUM(1+1)"

    # 5. Production mode disables public OpenAPI/Swagger and avoids hardcoded JWT secret
    monkeypatch.setenv("APP_ENV", "production")
    prod_settings = Settings(
        _env_file=None,
        standalone_mode=True,
    )
    assert prod_settings.app_environment == "production"
    jwt_secret = get_jwt_secret(prod_settings)
    assert jwt_secret != "development-secure-jwt-signing-secret-key-32-chars-minimum"
    assert len(jwt_secret) >= 32
    with TestClient(create_app(prod_settings)) as prod_client:
        assert prod_client.get("/openapi.json").status_code == 404
        assert prod_client.get("/docs").status_code == 404

    # 6. Multi-state / multi-category searches record comma-joined history & warm-cache cleanly
    multi_resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Cardiology",
            "categories": ["Cardiology", "Dental"],
            "country": "US",
            "state": "IL",
            "states": ["IL", "WI"],
            "city": "Chicago",
            "limit": 5,
            "sources": {
                "npi": False,
                "google_maps": False,
                "websites": False,
                "search_engines": False,
                "social_media": False,
                "doximity": False,
                "ai_cross_reference": False,
            },
        },
    )
    assert multi_resp.status_code == 200
    hist_list = auth_client.get("/api/v1/research/history")
    assert hist_list.status_code == 200
    latest_entry = hist_list.json()[0]
    assert latest_entry["category"] == "Cardiology,Dental"
    assert latest_entry["state"] == "IL,WI"
    warm_multi = auth_client.post("/api/v1/research/history/warm-cache", json={"limit": 1})
    assert warm_multi.status_code == 200
    assert warm_multi.json()["warmed_count"] == 1

    # 7. ConnectTimeout fails fast without retry storms and emits friendly timeout warning
    import asyncio as _asyncio

    import httpx as _httpx

    from app.services import outbound_guard

    outbound_guard.reset_all_guards()
    outbound_guard.set_runtime_policy(
        outbound_guard.HostGuardPolicy(
            min_delay_ms=0,
            jitter_ms=0,
            max_retries=3,
            circuit_failures=5,
            circuit_cooldown_sec=30,
        )
    )
    try:
        ct_calls = {"count": 0}

        class _TimeoutClient:
            async def request(self, _method, _url, **_kwargs):
                ct_calls["count"] += 1
                raise _httpx.ConnectTimeout("timed out")

        async def _run_ct():
            for _ in range(2):
                with pytest.raises(_httpx.ConnectTimeout):
                    await outbound_guard.guarded_async_request(
                        _TimeoutClient(),  # type: ignore[arg-type]
                        "GET",
                        "https://timeout-test.example/",
                    )

        _asyncio.run(_run_ct())
        # Even with max_retries=3, ConnectTimeout never retries each request & opens after 2 tries
        assert ct_calls["count"] == 2
        warns = outbound_guard.collect_open_circuit_warnings()
        assert any("timeout-test.example" in w and "timed out" in w for w in warns)
    finally:
        outbound_guard.set_runtime_policy(None)
        outbound_guard.reset_all_guards()


def test_ai_parser_resilience_no_npi_cap_and_escalation_fallback(tmp_path, monkeypatch) -> None:
    """AI parser handles null/percent fields, no-NPI stays unverified, and 429 falls back."""
    import json as _json

    import httpx as _httpx

    from app.core.config import Settings
    from app.schemas.research import AICrossReferenceRequest
    from app.services import ai_reasoning, secrets_vault

    req_no_npi = AICrossReferenceRequest(
        npi=None, practice_name="Mystery Clinic", city="Chicago", state="IL"
    )
    h = ai_reasoning.heuristic_cross_reference(req_no_npi)
    assert h.verification_confidence < 70.0
    assert h.match_status != "VERIFIED_EXACT"
    assert "No CMS NPI matched" in h.ai_reasoning

    parsed_null = ai_reasoning._parse_llm_json_response(
        _json.dumps(
            {
                "verification_confidence": None,
                "match_status": None,
                "discrepancies": None,
                "detected_ehr_tech": None,
                "detected_patient_portal": "",
                "ai_reasoning": None,
            }
        ),
        req_no_npi,
        model_label="gemini-2.5-flash",
    )
    assert parsed_null.verification_confidence == 85.0
    assert parsed_null.discrepancies == []
    assert parsed_null.detected_patient_portal is None

    parsed_pct = ai_reasoning._parse_llm_json_response(
        '{"verification_confidence": "92.5%", "match_status": "VERIFIED_EXACT"}',
        req_no_npi,
        model_label="gemini-2.5-flash",
    )
    assert parsed_pct.verification_confidence == 92.5

    # Complex lead: gemini-2.5-pro returns 429 -> must retry once with primary gemini-2.5-flash
    seen_urls: list[str] = []

    def _mock_sync(_client, method, url, **_kw):
        seen_urls.append(url)
        if "gemini-2.5-pro" in url:
            return _httpx.Response(429, json={"error": {"message": "Quota exceeded"}})
        return _httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": _json.dumps(
                                        {
                                            "verification_confidence": 88.0,
                                            "match_status": "VERIFIED_HIGH_CONFIDENCE",
                                            "ai_reasoning": "Fallback model reviewed lead.",
                                            "discrepancies": [],
                                            "detected_ehr_tech": [],
                                            "b2b_sales_angle": "Independent clinic.",
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 90, "candidatesTokenCount": 30},
            },
        )

    monkeypatch.setattr("app.services.outbound_guard.guarded_sync_request", _mock_sync)
    settings = Settings(
        app_environment="development",
        standalone_mode=True,
        discovery_cache_path=str(tmp_path / "ai-fallback.sqlite"),
        gemini_api_key="AIzaSyFakeFallbackKey_001",
    )
    secrets_vault.save_vault(
        settings,
        secrets_vault.VaultPayload(
            ai_provider="gemini",
            gemini_api_key="AIzaSyFakeFallbackKey_001",
            gemini_model="gemini-2.5-flash",
        ),
    )
    complex_req = AICrossReferenceRequest(
        npi="1901111111",
        practice_name="Oak Street GI",
        npi_official_name="Oak Street GI LLC",
        city="Chicago",
        state="IL",
        task_complexity="complex",
    )
    res = ai_reasoning.execute_ai_cross_reference(complex_req, settings)
    assert any("gemini-2.5-pro" in u for u in seen_urls)
    assert any("gemini-2.5-flash" in u for u in seen_urls)
    assert res.llm_model_used == "gemini-2.5-flash"
    assert res.verification_confidence == 88.0


def test_ai_cache_batching_care_compare_cooldown_and_prefilter(
    tmp_path, auth_client: TestClient, monkeypatch
) -> None:
    """Verify AI caching, routine batching, Care Compare 403 cooldown, and pre-enrichment filter."""
    import asyncio as _asyncio
    import json as _json

    import httpx as _httpx

    from app.core.config import Settings
    from app.schemas.research import AICrossReferenceRequest
    from app.services import ai_reasoning, google_maps, onsite_scraper, public_registries
    from app.services import secrets_vault as _vault

    cache_db = str(tmp_path / "eff-cache.sqlite")
    llm_calls = {"count": 0}

    def _mock_sync(_client, method, url, **kwargs):
        llm_calls["count"] += 1
        body_text = _json.dumps(kwargs.get("json") or {})
        if "Practices JSON" in body_text:
            payload = {
                "results": [
                    {
                        "index": i,
                        "verification_confidence": 82.0 + i,
                        "match_status": "VERIFIED_HIGH_CONFIDENCE",
                        "ai_reasoning": f"Batched clinic {i}",
                        "discrepancies": [],
                        "detected_ehr_tech": [],
                        "b2b_sales_angle": "Independent clinic",
                    }
                    for i in range(3)
                ]
            }
        else:
            payload = {
                "verification_confidence": 90.0,
                "match_status": "VERIFIED_EXACT",
                "ai_reasoning": "Single cached check",
                "discrepancies": [],
                "detected_ehr_tech": [],
                "b2b_sales_angle": "RCM fit",
            }
        return _httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": _json.dumps(payload)}]}}],
                "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 45},
            },
        )

    monkeypatch.setattr("app.services.outbound_guard.guarded_sync_request", _mock_sync)
    settings = Settings(
        app_environment="development",
        standalone_mode=True,
        discovery_cache_path=cache_db,
        gemini_api_key="AIzaSyFakeEffKey_001",
    )
    _vault.save_vault(
        settings,
        _vault.VaultPayload(
            ai_provider="gemini",
            gemini_api_key="AIzaSyFakeEffKey_001",
            gemini_model="gemini-2.5-flash",
        ),
    )

    single_req = AICrossReferenceRequest(
        npi="1901110001",
        practice_name="Cache Test Clinic",
        city="Chicago",
        state="IL",
    )
    r1 = ai_reasoning.execute_ai_cross_reference(single_req, settings, cache_db_path=cache_db)
    r2 = ai_reasoning.execute_ai_cross_reference(single_req, settings, cache_db_path=cache_db)
    assert llm_calls["count"] == 1
    assert r1.prompt_tokens == 120
    assert r2.prompt_tokens == 0 and r2.estimated_cost_usd == 0.0

    # Batch 3 routine leads -> 1 LLM call, then 0 LLM calls on repeat cache hit
    batch_reqs = [
        AICrossReferenceRequest(
            npi=f"190222000{i}",
            practice_name=f"Routine Clinic {i}",
            city="Chicago",
            state="IL",
            task_complexity="routine",
        )
        for i in range(3)
    ]
    llm_calls["count"] = 0
    b1 = ai_reasoning.execute_ai_cross_reference_batch(
        batch_reqs, settings, cache_db_path=cache_db
    )
    assert llm_calls["count"] == 1
    assert all(not hit for _, hit in b1)
    assert [r.verification_confidence for r, _ in b1] == [82.0, 83.0, 84.0]
    b2 = ai_reasoning.execute_ai_cross_reference_batch(
        batch_reqs, settings, cache_db_path=cache_db
    )
    assert llm_calls["count"] == 1
    assert all(hit for _, hit in b2)

    # Care Compare 403 cooldown skips repeated HTTP requests
    cc_calls = {"count": 0}

    async def _mock_cc_403(_client, method, url, **_kw):
        cc_calls["count"] += 1
        return _httpx.Response(403, request=_httpx.Request(method, url))

    monkeypatch.setattr("app.services.outbound_guard.guarded_async_request", _mock_cc_403)
    public_registries._CARE_COMPARE_COOLDOWN_UNTIL = 0.0

    async def _run_cc() -> None:
        async with _httpx.AsyncClient() as cl:
            await public_registries.fetch_care_compare_group_counts(
                state="IL", city="Chicago", client=cl
            )
            await public_registries.fetch_care_compare_group_counts(
                state="IL", city="Chicago", client=cl
            )

    try:
        _asyncio.run(_run_cc())
        assert cc_calls["count"] == 1
    finally:
        public_registries._CARE_COMPARE_COOLDOWN_UNTIL = 0.0

    # Pre-enrichment filter skips scraping excluded chains & clinics over max_reviews
    scraped_urls: list[str] = []

    async def _mock_places(*_a, **_kw):
        return [
            google_maps.GooglePlaceRecord(
                place_id="chain-1",
                name="Concentra Urgent Care",
                formatted_address="1 Main St, Chicago, IL 60601",
                city="Chicago",
                state="IL",
                postal_code="60601",
                phone="312-555-0101",
                website_url="https://concentra.com",
                reviews_count=5,
                business_status="OPERATIONAL",
            ),
            google_maps.GooglePlaceRecord(
                place_id="busy-1",
                name="Busy Established Clinic",
                formatted_address="2 Main St, Chicago, IL 60601",
                city="Chicago",
                state="IL",
                postal_code="60601",
                phone="312-555-0102",
                website_url="https://busyclinic.org",
                reviews_count=90,
                business_status="OPERATIONAL",
            ),
            google_maps.GooglePlaceRecord(
                place_id="new-1",
                name="Fresh Solo Clinic",
                formatted_address="3 Main St, Chicago, IL 60601",
                city="Chicago",
                state="IL",
                postal_code="60601",
                phone="312-555-0103",
                website_url="https://freshsolo.org",
                reviews_count=4,
                business_status="OPERATIONAL",
            ),
        ]

    async def _mock_cms(*_a, **_kw):
        return {"result_count": 0, "results": []}

    async def _mock_onsite(url, **_kw):
        scraped_urls.append(url)
        return onsite_scraper.OnsiteIntelligence(website_url=url, reachable=True, site_status="ok")

    async def _mock_rdap(*_a, **_kw):
        return None, None

    monkeypatch.setattr("app.services.google_maps.search_google_places", _mock_places)
    monkeypatch.setattr("app.services.npi.query_cms_registry", _mock_cms)
    monkeypatch.setattr("app.services.onsite_scraper.scrape_onsite_website", _mock_onsite)
    monkeypatch.setattr("app.services.onsite_scraper.check_domain_age_rdap", _mock_rdap)

    resp = auth_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Urgent Care",
            "country": "US",
            "state": "IL",
            "city": "Chicago",
            "limit": 10,
            "max_reviews": 20,
            "exclude_chains": True,
            "force_refresh": True,
            "sources": {
                "npi": True,
                "google_maps": True,
                "websites": True,
                "search_engines": False,
                "social_media": False,
                "doximity": False,
                "ai_cross_reference": False,
            },
            "api_overrides": {"google_maps_api_key": "AIzaSyTestMapsKey_999"},
        },
    )
    assert resp.status_code == 200
    assert scraped_urls == ["https://freshsolo.org"]
    names = [it["facility_name"] for it in resp.json()["items"]]
    assert names == ["Fresh Solo Clinic"]

    # Boolean index in batch response must be ignored (not coerced to 0/1)
    bad_idx_out = ai_reasoning._parse_batch_llm_response(
        _json.dumps(
            {
                "results": [
                    {"index": False, "verification_confidence": 99.0},
                    {"index": True, "verification_confidence": 99.0},
                    {"index": 2, "verification_confidence": 77.0},
                ]
            }
        ),
        batch_reqs,
        model_label="gemini-2.5-flash",
        prompt_tokens=30,
        completion_tokens=15,
        latency_ms=10,
    )
    assert list(bad_idx_out.keys()) == [2]
    assert bad_idx_out[2].verification_confidence == 77.0

    # Shared client closes cleanly without error
    _ = ai_reasoning._get_shared_client()
    ai_reasoning.close_shared_client()
    assert ai_reasoning._SHARED_HTTP_CLIENT is None


def test_integrations_status_reflects_live_nppes_circuit_health(tmp_path) -> None:
    """Integrations status must surface degraded/paused/recovered CMS NPPES circuit health."""
    from app.core.config import Settings
    from app.services import discovery as _disc
    from app.services import outbound_guard as _og
    from app.services import secrets_vault as _sv

    _og.reset_all_guards()
    settings = Settings(
        app_environment="development",
        standalone_mode=True,
        discovery_cache_path=str(tmp_path / "health-cache.sqlite"),
        npi_registry_url="https://npiregistry.cms.hhs.gov/api/",
    )
    _sv.save_vault(settings, _sv.VaultPayload(cms_npi_enabled=True))
    pol = _og.HostGuardPolicy(circuit_failures=2, circuit_cooldown_sec=90)
    try:
        st_ok = _disc.get_integrations_status(settings)
        assert st_ok.cms_npi_health == "healthy"
        assert st_ok.cms_npi_cooldown_sec == 0.0

        _og.record_host_failure("npiregistry.cms.hhs.gov", policy=pol, reason="ConnectTimeout")
        st_deg = _disc.get_integrations_status(settings)
        assert st_deg.cms_npi_health == "degraded"
        assert "ConnectTimeout" in (st_deg.cms_npi_health_message or "")

        _og.record_host_failure("npiregistry.cms.hhs.gov", policy=pol, reason="ConnectTimeout")
        st_open = _disc.get_integrations_status(settings)
        assert st_open.cms_npi_health == "paused"
        assert st_open.cms_npi_cooldown_sec > 0
        assert "cooldown" in (st_open.cms_npi_health_message or "").lower()

        _og.reset_host_circuit("npiregistry.cms.hhs.gov")
        st_rec = _disc.get_integrations_status(settings)
        assert st_rec.cms_npi_health == "healthy"
        assert st_rec.cms_npi_cooldown_sec == 0.0
    finally:
        _og.reset_all_guards()


