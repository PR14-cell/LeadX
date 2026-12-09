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


def test_discover_all_sources_endpoint(practice_client: TestClient, monkeypatch):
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
    resp = practice_client.post(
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
    assert "google.com" in (data["items"][0]["google_maps_url"] or "")
    assert "doximity.com" in (data["items"][0]["doximity_url"] or "")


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
    practice_client: TestClient, monkeypatch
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
                website_url="https://midwestheart.example.org",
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

    status_resp = practice_client.get("/api/v1/research/integrations/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["npi_registry_status"] == "live"

    resp = practice_client.post(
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


def test_ai_cross_reference_endpoint(practice_client: TestClient):
    resp = practice_client.post(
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


def test_double_validation_deduplication_rule(practice_client: TestClient):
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
    resp = practice_client.post("/api/v1/research/deduplicate", json={"items": items})
    assert resp.status_code == 200
    data = resp.json()
    assert data["before_count"] == 3
    assert data["after_count"] == 2
    assert data["duplicates_removed"] == 1
    # Email from merged duplicate should be preserved on record #1
    assert data["items"][0]["email"] == "frontdesk@aspendental-chicago.com"


def test_discovery_cache_revalidate_history_and_country(
    practice_client: TestClient, monkeypatch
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
    first = practice_client.post("/api/v1/research/discover", json=req_body)
    assert first.status_code == 200
    assert first.json()["from_cache"] is False
    first_calls = call_counter["cms"]
    assert first_calls >= 1

    # Second identical search hits cache without calling CMS again
    second = practice_client.post("/api/v1/research/discover", json=req_body)
    assert second.status_code == 200
    assert second.json()["from_cache"] is True
    assert call_counter["cms"] == first_calls

    # Revalidate with force_refresh=True hits CMS again
    third = practice_client.post(
        "/api/v1/research/discover", json={**req_body, "force_refresh": True}
    )
    assert third.status_code == 200
    assert third.json()["from_cache"] is False
    assert call_counter["cms"] > first_calls

    # History contains all 3 runs and can load/delete a run
    hist_resp = practice_client.get("/api/v1/research/history")
    assert hist_resp.status_code == 200
    hist = hist_resp.json()
    assert len(hist) == 3
    run_id = hist[0]["id"]

    load_resp = practice_client.get(f"/api/v1/research/history/{run_id}")
    assert load_resp.status_code == 200
    assert load_resp.json()["items"][0]["npi"] == "1231231234"

    del_resp = practice_client.delete(f"/api/v1/research/history/{run_id}")
    assert del_resp.status_code == 204


def test_country_canada_and_streaming_live_numbers(practice_client: TestClient):
    import json

    resp = practice_client.post(
        "/api/v1/research/discover/stream",
        json={
            "category": "Dental",
            "country": "CA",
            "state": "ON",
            "city": "Toronto",
            "limit": 5,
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


def test_complete_country_regions_and_resolution(practice_client: TestClient):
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

    resp = practice_client.post(
        "/api/v1/research/discover",
        json={
            "category": "Dental",
            "country": "IN",
            "state": "OD",
            "limit": 5,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["items"][0]["country"] == "IN"
    assert data["items"][0]["state"] == "OD"
    assert data["items"][0]["city"] == "Odisha"


def test_private_vault_storage_never_exposes_plaintext_keys(
    practice_client: TestClient, settings
):
    from app.services import secrets_vault

    secret_gmaps = "AIzaSyPrivateTestGoogleMapsKey123456"
    secret_gemini = "AIzaSyPrivateTestGeminiKey987654"
    secret_openai = "sk-proj-PrivateTestOpenAIKey654321"

    save_resp = practice_client.put(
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
    status_resp = practice_client.get("/api/v1/research/secrets")
    assert status_resp.status_code == 200
    assert secret_openai not in status_resp.text
    assert status_resp.json()["openai"]["masked_hint"] == "sk-p••••4321"

    integ_resp = practice_client.get("/api/v1/research/integrations/status")
    assert integ_resp.status_code == 200
    assert integ_resp.json()["google_maps_configured"] is True
    assert integ_resp.json()["openai_configured"] is True

    # Clearing removes keys cleanly
    clear_resp = practice_client.put(
        "/api/v1/research/secrets",
        json={"clear_google_maps": True, "clear_openai": True, "ai_provider": "auto"},
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["google_maps"]["configured"] is False
    assert clear_resp.json()["openai"]["configured"] is False


def test_real_provider_routing_headers_and_verification(
    practice_client: TestClient, monkeypatch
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
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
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

    monkeypatch.setattr("app.services.google_maps.httpx.AsyncClient", _FakeAsyncClient)
    monkeypatch.setattr("app.services.ai_reasoning.httpx.Client", _FakeSyncClient)

    # 1. Google Maps verification surfaces actionable fix without leaking secret key
    gmaps_test = practice_client.post(
        "/api/v1/research/secrets/verify",
        json={"provider": "google_maps", "api_key": "AIzaSySecretGmapsTest"},
    )
    assert gmaps_test.status_code == 200
    assert gmaps_test.json()["ok"] is False
    assert "Places API (New)" in gmaps_test.json()["message"]
    assert "AIzaSySecretGmapsTest" not in gmaps_test.json()["message"]

    # 2. Gemini sends key in x-goog-api-key header, NOT in URL query params
    practice_client.put(
        "/api/v1/research/secrets",
        json={"gemini_api_key": "AIzaSyVaultGeminiKey99", "ai_provider": "gemini"},
    )
    ai_gemini = practice_client.post(
        "/api/v1/research/ai-cross-reference",
        json={"practice_name": "Northside Heart Clinic"},
    )
    assert ai_gemini.status_code == 200
    assert ai_gemini.json()["llm_model_used"] == "gemini-2.5-flash"
    assert "key=" not in str(captured["last_url"])
    assert captured["last_headers"]["x-goog-api-key"] == "AIzaSyVaultGeminiKey99"  # type: ignore[index]

    # 3. Auto-provider with sk- override key routes cleanly to OpenAI instead of Gemini
    ai_openai = practice_client.post(
        "/api/v1/research/ai-cross-reference",
        json={
            "practice_name": "Northside Heart Clinic",
            "api_overrides": {"ai_provider": "auto", "ai_api_key": "sk-proj-testkey123"},
        },
    )
    assert ai_openai.status_code == 200
    assert "openai.com" in str(captured["last_url"])
    assert ai_openai.json()["llm_model_used"] == "gpt-4o-mini"


def test_manual_cms_nppes_setup_and_verify(practice_client: TestClient, monkeypatch):
    initial = practice_client.get("/api/v1/research/secrets")
    assert initial.status_code == 200
    assert initial.json()["cms_nppes"]["configured"] is False

    async def _fake_cms(*args, **kwargs):
        return {"results": [{"number": "1234567890"}]}

    monkeypatch.setattr("app.services.npi.query_cms_registry", _fake_cms)

    verify = practice_client.post(
        "/api/v1/research/secrets/verify",
        json={"provider": "cms_nppes", "base_url": "https://npiregistry.cms.hhs.gov/api/"},
    )
    assert verify.status_code == 200
    assert verify.json()["ok"] is True

    saved = practice_client.put(
        "/api/v1/research/secrets",
        json={"cms_npi_url": "https://npiregistry.cms.hhs.gov/api/", "cms_npi_enabled": True},
    )
    assert saved.status_code == 200
    assert saved.json()["cms_nppes"]["configured"] is True
    assert saved.json()["cms_nppes"]["source"] == "vault"

    cleared = practice_client.put(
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
    practice_client: TestClient, monkeypatch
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

    batch_resp = practice_client.post(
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
    put_resp = practice_client.put("/api/v1/research/saved-leads", json={"items": leads})
    assert put_resp.status_code == 200
    assert put_resp.json()["saved"] == len(leads)

    get_saved = practice_client.get("/api/v1/research/saved-leads")
    assert get_saved.status_code == 200
    assert len(get_saved.json()) == len(leads)

    lead_id = leads[0]["id"]
    patch_resp = practice_client.patch(
        f"/api/v1/research/saved-leads/{lead_id}", json={"outreach_status": "contacted"}
    )
    assert patch_resp.status_code == 200
    reloaded = practice_client.get("/api/v1/research/saved-leads").json()
    matched = next(item for item in reloaded if item["id"] == lead_id)
    assert matched["outreach_status"] == "contacted"

    csv_resp = practice_client.post(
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
    practice_client: TestClient, monkeypatch
):
    from app.services.lead_qualifier import classify_phone_type
    from app.services.search_engines import extract_directory_profiles_from_html

    assert classify_phone_type("1-800-555-0199")[0] == "toll_free"
    assert classify_phone_type(
        "312-555-0144", website_text="Please press 1 for scheduling or dial extension 204"
    )[0] == "likely_ivr"
    assert classify_phone_type("312-555-0144", users_count=2)[0] == "direct_local"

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
    resp = practice_client.post(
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
    assert items[0]["phone_type"] == "direct_local"
    assert items[1]["phone_type"] == "toll_free"
    assert items[0]["lead_score"] > items[1]["lead_score"]






