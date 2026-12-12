import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.research import ResearchEvidence
from app.services.web_research import detect_technology_signals, research_practice_website

SAMPLE_CLINIC_HTML = """
<!DOCTYPE html>
<html>
<head><title>Columbia Family Medicine & Cardiology</title></head>
<body>
    <header>
        <h1>Welcome to Columbia Medical Associates</h1>
        <a href="https://mychart.columbiamed.org/mychart/">Patient Portal (MyChart Login)</a>
        <a href="https://www.zocdoc.com/practice/columbia-med-992">Book Online with Zocdoc</a>
    </header>
    <main>
        <p>Our providers utilize Epic Systems Electronic Health Records for coordinated care.</p>
        <p>For billing inquiries, our office uses Waystar billing solutions.</p>
        <p>Call our office at (212) 555-0199 or email contact@columbiamed.org</p>
    </main>
</body>
</html>
"""


def test_technology_signal_detection():
    signals = detect_technology_signals(SAMPLE_CLINIC_HTML)
    categories = {s.category for s in signals}
    names = {s.name for s in signals}

    assert "ehr" in categories
    assert "patient_portal" in categories
    assert "scheduling" in categories
    assert "billing" in categories

    assert "Epic Systems" in names
    assert "MyChart" in names
    assert "Zocdoc" in names
    assert "Waystar" in names


def test_website_research_pipeline_and_evidence(auth_client: TestClient, practice_engine):
    # 1. Create practice
    practice_resp = auth_client.post(
        "/api/v1/entities/practices",
        json={
            "practice_name": "Columbia Medical Associates",
            "website_url": "https://columbiamed.example.com",
            "main_phone": "212-555-0199",
            "specialty_ids": [],
        },
    )
    assert practice_resp.status_code == 201
    practice_id = practice_resp.json()["id"]

    # 2. Execute research with simulated HTML content directly via service
    with Session(practice_engine) as session:
        intel = research_practice_website(
            session,
            practice_id=uuid.UUID(practice_id),
            html_content=SAMPLE_CLINIC_HTML,
        )
        session.commit()
        assert intel.ehr_signal == "Epic Systems"
        assert intel.patient_portal_signal == "MyChart"
        assert intel.scheduling_software_signal == "Zocdoc"
        assert intel.billing_platform_signal == "Waystar"
        assert len(intel.technology_signals) == 4

    # 3. Fetch via API
    get_intel_resp = auth_client.get(f"/api/v1/research/website/{practice_id}")
    assert get_intel_resp.status_code == 200
    api_intel = get_intel_resp.json()
    assert api_intel["ehr_signal"] == "Epic Systems"
    assert api_intel["domain"] == "columbiamed.example.com"

    # 4. Verify ResearchEvidence rows exist in database
    with Session(practice_engine) as session:
        evidence_rows = (
            session.query(ResearchEvidence)
            .filter(ResearchEvidence.field_name.like("technology.%"))
            .all()
        )
        assert len(evidence_rows) == 4
        field_names = [e.field_name for e in evidence_rows]
        assert "technology.ehr" in field_names
        assert "technology.scheduling" in field_names


def test_ai_lead_scoring_and_enrichment_dossier(auth_client: TestClient, practice_engine):
    # 1. Create a high-value multi-location practice with full details
    practice_resp = auth_client.post(
        "/api/v1/entities/practices",
        json={
            "practice_name": "Summit Health Partners",
            "website_url": "https://summithealth.example.com",
            "main_phone": "415-555-0800",
            "specialty_ids": [],
        },
    )
    practice_id = practice_resp.json()["id"]

    # 2. Add 2 locations
    for loc_name in ["Summit Downtown Clinic", "Summit West Specialty Pavilion"]:
        auth_client.post(
            "/api/v1/entities/locations",
            json={
                "practice_id": practice_id,
                "facility_name": loc_name,
                "address_line_1": "100 California St",
                "city": "San Francisco",
                "state": "CA",
                "zip_code": "94111",
            },
        )

    # 3. Add 2 providers and affiliate them
    for idx, (first, last, npi) in enumerate(
        [("Arthur", "Conan", "1999888771"), ("Brenda", "Vance", "1999888772")]
    ):
        p_resp = auth_client.post(
            "/api/v1/entities/providers",
            json={
                "npi": npi,
                "credentials": "MD",
                "primary_specialty": "Internal Medicine",
                "person": {"first_name": first, "last_name": last},
            },
        )
        prov_id = p_resp.json()["id"]
        auth_client.post(
            f"/api/v1/entities/providers/{prov_id}/affiliations",
            json={
                "practice_id": practice_id,
                "role": "Attending Physician",
                "is_primary": idx == 0,
                "verification_status": "verified",
            },
        )

    # 4. Add a key decision-maker employee
    auth_client.post(
        "/api/v1/entities/employees",
        json={
            "practice_id": practice_id,
            "job_title": "Chief Operating Officer",
            "department": "Executive Leadership",
            "person": {"first_name": "David", "last_name": "Miller"},
        },
    )

    # 5. Seed website intelligence with EHR & Portal
    with Session(practice_engine) as session:
        research_practice_website(
            session,
            practice_id=uuid.UUID(practice_id),
            html_content=SAMPLE_CLINIC_HTML,
        )
        session.commit()

    # 6. Calculate lead score via API
    score_resp = auth_client.post(f"/api/v1/research/scoring/{practice_id}")
    assert score_resp.status_code == 200
    score_data = score_resp.json()

    assert score_data["scale_score"] > 0
    assert score_data["technology_score"] == 25.0  # Epic (10) + MyChart (8) + Zocdoc (7)
    assert score_data["reachability_score"] >= 20.0  # Phone (8) + Web (7) + Decision Maker (5)
    assert score_data["verification_score"] >= 10.0  # Verified affiliations (10)
    assert score_data["total_score"] >= 60.0
    assert score_data["tier"] in ["TIER_1_ENTERPRISE", "TIER_2_EXPANSION"]
    assert "recommended_angle" in score_data
    assert "rcm_opportunity_score" in score_data
    assert "verification_reliability_score" in score_data

    # 7. Get full practice enrichment dossier
    enrich_resp = auth_client.get(f"/api/v1/research/scoring/{practice_id}")
    assert enrich_resp.status_code == 200
    enrich_data = enrich_resp.json()
    assert enrich_data["practice_name"] == "Summit Health Partners"
    assert enrich_data["provider_count"] == 2
    assert enrich_data["location_count"] == 2
    assert enrich_data["employee_count"] == 1
    assert enrich_data["website_intelligence"]["ehr_signal"] == "Epic Systems"


def test_batch_npi_enrichment_and_crm_sync(auth_client: TestClient, monkeypatch):
    async def _fake_cms(params, **_kwargs):
        npi = str(params.get("number", ""))
        if npi == "1098765432":
            return {
                "results": [
                    {
                        "number": "1098765432",
                        "enumeration_type": "NPI-2",
                        "basic": {
                            "organization_name": "Northshore Cardiology Clinic",
                            "enumeration_date": "2024-06-01",
                        },
                        "taxonomies": [{"primary": True, "desc": "Cardiovascular Disease"}],
                        "addresses": [
                            {"address_purpose": "LOCATION", "city": "Chicago", "state": "IL"}
                        ],
                    }
                ]
            }
        if npi == "1184759302":
            return {"results": []}
        raise RuntimeError("CMS timeout")

    monkeypatch.setattr("app.services.npi.query_cms_registry", _fake_cms)

    # 1. Batch NPI enrichment endpoint (no fabricated fallback values)
    batch_resp = auth_client.post(
        "/api/v1/research/npi/batch-enrich",
        json={"npis": ["1098765432", "1184759302", "1928374650"], "enrich_ehr": True},
    )
    assert batch_resp.status_code == 200
    batch_data = batch_resp.json()
    assert batch_data["enriched_count"] == 1
    assert len(batch_data["items"]) == 3
    by_npi = {row["npi"]: row for row in batch_data["items"]}
    assert by_npi["1098765432"]["enrichment_status"] == "verified"
    assert by_npi["1098765432"]["name"] == "Northshore Cardiology Clinic"
    assert by_npi["1098765432"]["ehr_detected"] == []
    assert by_npi["1184759302"]["enrichment_status"] == "not_found"
    assert by_npi["1184759302"]["lead_score"] is None
    assert by_npi["1928374650"]["enrichment_status"] == "lookup_failed"
    assert "CMS timeout" in (by_npi["1928374650"]["error_detail"] or "")

    # 2. CRM Push endpoint
    test_id = str(uuid.uuid4())
    crm_resp = auth_client.post(
        "/api/v1/research/crm-sync",
        json={
            "practice_id": test_id,
            "destination": "hubspot",
            "deal_name": "Test Clinic - Care Navigation Deal",
            "deal_notes": "High priority AI pitch.",
        },
    )
    assert crm_resp.status_code == 200
    crm_data = crm_resp.json()
    assert crm_data["status"] == "success"
    assert crm_data["destination"] == "hubspot"
    assert crm_data["crm_record_id"].startswith("HS-")
    assert crm_data["practice_id"] == test_id
