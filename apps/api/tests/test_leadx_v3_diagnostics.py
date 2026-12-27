"""Diagnostic & reproduction test suite for LeadX V2/V3 verification (Sections 2-8)."""

from __future__ import annotations

import asyncio
import base64
import importlib
import io
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.main import create_app
from app.models.core import Person, Practice, Provider, ProviderAffiliation
from app.models.research import (
    DiscoveryRun,
    LeadFeedbackEvent,
    ResearchEvidence,
    ResearchSource,
)
from app.schemas.npi import NPIRecord
from app.schemas.research import AICrossReferenceRequest
from app.services import (
    adaptive_planner,
    ai_reasoning,
    browser_inspector,
    domain_matcher,
    entity_resolution,
    exports,
    google_maps,
    intelligence,
    job_runner,
    lead_qualifier,
    local_cache,
    onsite_scraper,
    outbound,
    outbound_guard,
    regions,
    scoring_calibration,
    search_engines,
    secrets_vault,
)
from app.services.google_maps import GooglePlaceRecord
from app.services.outbound import OutboundPolicyError, SafeOutboundClient
from app.services.search_engines import PublicProfileMatches
from tests.conftest import issue_auth_headers


def _make_dev_app_and_client(
    tmp_path: Path,
    practice_engine,
    *,
    gmaps_key: str | None = "AIzaSyDiagGmapsTestKey_0001",
    gemini_key: str | None = "AIzaSyDiagGeminiTestKey_0002",
    standalone: bool = True,
    enable_cms: bool = True,
):
    settings_kwargs = dict(
        app_environment="development",
        standalone_mode=standalone,
        database_url=str(practice_engine.url),
        redis_url="redis://:standalone-disabled@127.0.0.1:6379/0",
        discovery_cache_path=str(tmp_path / "diag-cache.sqlite"),
        google_maps_api_key=gmaps_key,
        gemini_api_key=gemini_key,
    )
    if enable_cms:
        settings_kwargs["npi_registry_url"] = "https://npiregistry.cms.hhs.gov/api/?version=2.1"
    settings = Settings(**settings_kwargs)
    app = create_app(settings)
    factory = sessionmaker(bind=practice_engine, autoflush=False, expire_on_commit=False)

    def override_session():
        with factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)
    hdrs = issue_auth_headers(practice_engine, settings, role="admin")
    client.headers.update(hdrs)
    return app, client, settings, factory


def test_diag_section2_e2e_gastro_pipeline(tmp_path, practice_engine, monkeypatch) -> None:
    """Section 2: Deterministic end-to-end discovery for one independent GI practice."""
    outbound_guard.reset_all_guards()
    app, client, settings, factory = _make_dev_app_and_client(tmp_path, practice_engine)

    async def _mock_cms(params, **_kwargs):
        return {
            "result_count": 3,
            "results": [
                {
                    "number": "1901234567",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "Midwest Digestive & Liver Clinic LLC",
                        "authorized_official_first_name": "Aarav",
                        "authorized_official_last_name": "Mehta",
                        "authorized_official_title_or_position": "Managing Partner",
                        "enumeration_date": "2024-04-15",
                        "status": "A",
                    },
                    "taxonomies": [
                        {"code": "207RG0100X", "desc": "Gastroenterology", "primary": True}
                    ],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "450 N Dearborn St Ste 300",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60654",
                            "telephone_number": "312-555-0144",
                        }
                    ],
                },
                {
                    "number": "1901234568",
                    "enumeration_type": "NPI-1",
                    "basic": {
                        "first_name": "Aarav",
                        "last_name": "Mehta",
                        "credential": "MD",
                        "enumeration_date": "2018-06-10",
                        "status": "A",
                    },
                    "taxonomies": [
                        {"code": "207RG0100X", "desc": "Gastroenterology", "primary": True}
                    ],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "450 N Dearborn St Suite 300",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60654",
                            "telephone_number": "312-555-0144",
                        }
                    ],
                },
                {
                    "number": "1901234569",
                    "enumeration_type": "NPI-1",
                    "basic": {
                        "first_name": "Rachel",
                        "last_name": "Kim",
                        "credential": "DO",
                        "enumeration_date": "2023-09-01",
                        "status": "A",
                    },
                    "taxonomies": [
                        {"code": "207RG0100X", "desc": "Gastroenterology", "primary": True}
                    ],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "450 N Dearborn St, Suite 300",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60654",
                            "telephone_number": "312-555-0999",
                        }
                    ],
                },
            ],
        }

    async def _mock_places(query, **_kwargs):
        return [
            GooglePlaceRecord(
                place_id="ChIJ-gi-midwest-001",
                name="Midwest Digestive & Liver Clinic",
                formatted_address="450 N Dearborn St Suite 300, Chicago, IL 60654, USA",
                city="Chicago",
                state="IL",
                postal_code="60654",
                phone="(312) 555-0144",
                website_url="https://midwestdigestive.org",
                rating=4.8,
                reviews_count=12,
                business_status="OPERATIONAL",
                google_maps_url="https://maps.google.com/?cid=9901",
            )
        ]

    async def _mock_onsite(url, **_kwargs):
        return onsite_scraper.OnsiteIntelligence(
            website_url="https://midwestdigestive.org",
            reachable=True,
            site_status="ok",
            page_title="Midwest Digestive & Liver Clinic | GI Specialists Chicago",
            booking_cta_found=True,
            email="intake@midwestdigestive.org",
            emails=["intake@midwestdigestive.org"],
            phones=["312-555-0144", "312-555-0999"],
            email_mx_valid=True,
            linkedin_url="https://linkedin.com/company/midwest-digestive",
            detected_ehr=["athenahealth"],
            detected_portal="athenaCommunicator",
            estimated_providers_onsite=2,
            billing_coding_hiring=True,
            prior_auth_mentions=True,
            new_provider_announcements=["Welcoming Dr. Rachel Kim, DO to Midwest Digestive"],
            domain_registered_date="2024-03-01",
            domain_age_days=280,
            text_sample=(
                "Midwest Digestive & Liver Clinic Dr. Aarav Mehta, MD and "
                "Dr. Rachel Kim, DO. Direct line (312) 555-0144. "
                "Alternate desk (312) 555-0999. Now hiring billing specialist."
            ),
        )

    async def _mock_rdap(url, **_kwargs):
        return "2024-03-01", 280

    async def _mock_profiles(**_kwargs):
        return PublicProfileMatches(
            yelp_url="https://www.yelp.com/biz/midwest-digestive-chicago",
            doximity_url="https://www.doximity.com/pub/aarav-mehta-md",
            linkedin_url="https://linkedin.com/company/midwest-digestive",
            verified_sources=["Bing -> LinkedIn", "DuckDuckGo -> Doximity", "Bing -> Yelp"],
            snippets_summary="Recent clinic opening & GI expansion post.",
            activity_signals=["New gastroenterologist joined clinic"],
        )

    async def _mock_find_site(**_kwargs):
        return None

    def _mock_guarded_sync(_client, _method, url, **_kwargs):
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "verification_confidence": 94.0,
                                            "match_status": "VERIFIED_EXACT",
                                            "ai_reasoning": (
                                                "Maps, NPPES NPI-2, website, and Doximity align."
                                            ),
                                            "discrepancies": [],
                                            "detected_ehr_tech": ["athenahealth"],
                                            "detected_patient_portal": "athenaCommunicator",
                                            "b2b_sales_angle": "New GI clinic with billing hiring.",
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 140, "candidatesTokenCount": 45},
            },
        )

    monkeypatch.setattr("app.services.npi.query_cms_registry", _mock_cms)
    monkeypatch.setattr("app.services.google_maps.search_google_places", _mock_places)
    monkeypatch.setattr("app.services.onsite_scraper.scrape_onsite_website", _mock_onsite)
    monkeypatch.setattr("app.services.onsite_scraper.check_domain_age_rdap", _mock_rdap)
    monkeypatch.setattr("app.services.search_engines.verify_public_profiles", _mock_profiles)
    monkeypatch.setattr("app.services.search_engines.find_official_website", _mock_find_site)
    monkeypatch.setattr("app.services.outbound_guard.guarded_sync_request", _mock_guarded_sync)

    with client:
        resp = client.post(
            "/api/v1/research/discover",
            json={
                "category": "Gastroenterology",
                "country": "US",
                "state": "IL",
                "city": "Chicago",
                "limit": 10,
                "force_refresh": True,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        items = body["items"]
        assert len(items) == 1, (
            f"Expected 1 collapsed clinic lead, got {len(items)}: "
            f"{[i['facility_name'] for i in items]}"
        )
        lead = items[0]
        assert lead["npi"] == "1901234567"
        assert lead["npi_status"] == "verified"

        with Session(practice_engine) as session:
            practices = session.scalars(select(Practice)).all()
            providers = session.scalars(select(Provider)).all()
            affiliations = session.scalars(select(ProviderAffiliation)).all()
            evidences = session.scalars(select(ResearchEvidence)).all()
            sources = session.scalars(select(ResearchSource)).all()

            assert len(practices) == 1, f"Expected 1 Practice row, got {len(practices)}"
            assert {p.npi for p in providers} >= {"1901234568", "1901234569"}, (
                "Individual NPI-1 clinicians missing from Provider table: "
                f"{[p.npi for p in providers]}"
            )
            assert len(affiliations) >= 2
            assert sources
            assert evidences and all(ev.first_observed_at is not None for ev in evidences)
            phone_ev = [ev for ev in evidences if ev.field_name == "phone"]
            assert phone_ev and any(
                "312-555-0999" in str(ev.conflicting_values or "") for ev in phone_ev
            ), (
                "Conflicting secondary phone 312-555-0999 not preserved in "
                "phone ResearchEvidence: "
                f"{[(e.observed_value, e.conflicting_values) for e in phone_ev]}"
            )

        save_resp = client.put("/api/v1/research/saved-leads", json={"items": [lead]})
        assert save_resp.status_code == 200
        rec_xlsx = client.post("/api/v1/exports/leads/records/excel", json={"items": [lead]})
        assert rec_xlsx.status_code == 200
        db_xlsx = client.get("/api/v1/exports/leads/excel")
        assert db_xlsx.status_code == 200
        wb2 = openpyxl.load_workbook(io.BytesIO(db_xlsx.content))
        assert wb2["Provider Roster"].max_row >= 3


def test_diag_section2b_non_test_npi2_website_no_provider_names_crash(
    tmp_path, practice_engine, monkeypatch
) -> None:
    """Regression: live dev run with NPI-2 + website must not crash on onsite.provider_names."""
    outbound_guard.reset_all_guards()
    _, client, _settings, _ = _make_dev_app_and_client(tmp_path, practice_engine)

    async def _mock_cms(*_a, **_kw):
        return {
            "result_count": 1,
            "results": [
                {
                    "number": "1901234777",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "Northside Heart Partners LLC",
                        "enumeration_date": "2024-05-01",
                        "status": "A",
                    },
                    "taxonomies": [
                        {
                            "code": "207RC0000X",
                            "desc": "Cardiovascular Disease",
                            "primary": True,
                        }
                    ],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "210 E Superior St",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60611",
                            "telephone_number": "312-555-0321",
                        }
                    ],
                }
            ],
        }

    async def _mock_places(*_a, **_kw):
        return [
            GooglePlaceRecord(
                place_id="northside-heart",
                name="Northside Heart Partners",
                formatted_address="210 E Superior St, Chicago, IL 60611",
                city="Chicago",
                state="IL",
                postal_code="60611",
                phone="312-555-0321",
                website_url="https://northsideheart.example.org",
                reviews_count=4,
                business_status="OPERATIONAL",
            )
        ]

    async def _mock_onsite(url, **_kw):
        return onsite_scraper.OnsiteIntelligence(
            website_url=url,
            reachable=True,
            site_status="ok",
            email="frontdesk@northsideheart.example.org",
            emails=["frontdesk@northsideheart.example.org"],
            phones=["312-555-0321"],
            estimated_providers_onsite=2,
            text_sample="Dr. Nina Shah MD cardiology independent clinic 312-555-0321",
        )

    async def _mock_rdap(*_a, **_kw):
        return "2024-04-01", 200

    async def _mock_profiles(**_kw):
        return PublicProfileMatches()

    async def _mock_find_site(**_kw):
        return None

    monkeypatch.setattr("app.services.npi.query_cms_registry", _mock_cms)
    monkeypatch.setattr("app.services.google_maps.search_google_places", _mock_places)
    monkeypatch.setattr("app.services.onsite_scraper.scrape_onsite_website", _mock_onsite)
    monkeypatch.setattr("app.services.onsite_scraper.check_domain_age_rdap", _mock_rdap)
    monkeypatch.setattr("app.services.search_engines.verify_public_profiles", _mock_profiles)
    monkeypatch.setattr("app.services.search_engines.find_official_website", _mock_find_site)

    with client:
        resp = client.post(
            "/api/v1/research/discover",
            json={
                "category": "Cardiology",
                "country": "US",
                "state": "IL",
                "city": "Chicago",
                "limit": 5,
                "force_refresh": True,
                "sources": {"ai_cross_reference": False},
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_count"] == 1
        assert body["items"][0]["npi"] == "1901234777"
        assert "Northside" in body["items"][0]["facility_name"]


def test_diag_section3_negative_and_ambiguous_identities(
    tmp_path, practice_engine, monkeypatch
) -> None:
    """Section 3: 8 negative/ambiguous identity fixtures + precision/recall/FP rate check."""
    pos_place = GooglePlaceRecord(
        place_id="pos-1",
        name="Northshore GI Clinic",
        formatted_address="500 Oak St, Suite 100, Chicago, IL 60611",
        city="Chicago",
        state="IL",
        postal_code="60611",
        phone="312-555-0100",
        website_url="https://northshoregi.org",
    )
    pos_npi = NPIRecord(
        npi="1111111111",
        entity_type="Organization",
        is_organization=True,
        display_name="Northshore GI Clinic LLC",
        organization_name="Northshore GI Clinic LLC",
        addresses=[
            {
                "address_1": "500 Oak St Suite 100",
                "city": "Chicago",
                "state": "IL",
                "postal_code": "60611",
                "telephone_number": "312-555-0100",
            }
        ],
    )
    pos_decisions = [entity_resolution.evaluate_place_npi_match(pos_place, pos_npi)]

    f1 = entity_resolution.evaluate_place_npi_match(
        GooglePlaceRecord(
            place_id="neg-bldg",
            name="Dearborn Digestive Associates",
            formatted_address="450 N Dearborn St Suite 200, Chicago, IL 60654",
            city="Chicago",
            state="IL",
            postal_code="60654",
            phone="312-555-0200",
        ),
        NPIRecord(
            npi="1222222221",
            entity_type="Organization",
            is_organization=True,
            display_name="Dearborn Digestive & Pain Care",
            organization_name="Dearborn Digestive & Pain Care",
            addresses=[
                {
                    "address_1": "450 N Dearborn St Suite 450",
                    "city": "Chicago",
                    "state": "IL",
                    "postal_code": "60654",
                    "telephone_number": "312-555-0200",
                }
            ],
        ),
    )
    f2 = entity_resolution.evaluate_lead_pair(
        {
            "facility_name": "Alpha Spine Care",
            "phone": "312-555-0444",
            "address": "10 Main St",
            "city": "Chicago",
            "state": "IL",
        },
        {
            "facility_name": "Beta Podiatry Group",
            "phone": "312-555-0444",
            "address": "800 Lake St",
            "city": "Chicago",
            "state": "IL",
        },
    )
    f3 = entity_resolution.evaluate_lead_pair(
        {
            "facility_name": "Heartland Spine Clinic",
            "city": "Chicago",
            "state": "IL",
            "phone": "312-555-0123",
        },
        {
            "facility_name": "Heartland Spine Clinic",
            "city": "Peoria",
            "state": "IL",
            "phone": "309-555-0999",
        },
    )
    f4 = entity_resolution.evaluate_place_npi_match(
        GooglePlaceRecord(
            place_id="p-ortho",
            name="Midwest Orthopedic Partners",
            formatted_address="200 Park Ave Suite 10, Chicago, IL 60601",
            city="Chicago",
            state="IL",
            postal_code="60601",
            phone="312-555-0700",
        ),
        NPIRecord(
            npi="1333333331",
            entity_type="Individual",
            is_organization=False,
            display_name="John Doe, MD",
            first_name="John",
            last_name="Doe",
            addresses=[
                {
                    "address_1": "200 Park Ave Suite 99",
                    "city": "Chicago",
                    "state": "IL",
                    "postal_code": "60601",
                }
            ],
        ),
    )
    f5 = entity_resolution.evaluate_lead_pair(
        {
            "facility_name": "Oak Street GI Clinic",
            "provider_name": "Dr. Sam Lee, MD",
            "address": "100 Oak St",
            "city": "Chicago",
            "state": "IL",
            "website_url": "https://oakstreetgi.com",
            "phone": "312-555-0101",
        },
        {
            "facility_name": "Naperville GI Partners",
            "provider_name": "Dr. Sam Lee, MD",
            "address": "900 Ogden Ave",
            "city": "Naperville",
            "state": "IL",
            "website_url": "https://napervillegi.com",
            "phone": "630-555-0202",
        },
    )

    negatives = [f1, f2, f3, f4, f5]
    tp = sum(1 for d in pos_decisions if d.disposition == "merge")
    fp = sum(1 for d in negatives if d.disposition == "merge")
    assert tp == 1 and fp == 0

    outbound_guard.reset_all_guards()
    app, client, settings, factory = _make_dev_app_and_client(tmp_path, practice_engine)

    async def _mock_cms(params, **_kwargs):
        return {
            "result_count": 2,
            "results": [
                {
                    "number": "1555555551",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "Ghost NPI Only Clinic",
                        "enumeration_date": "2024-01-10",
                        "status": "A",
                    },
                    "taxonomies": [
                        {"code": "207Q00000X", "desc": "Family Medicine", "primary": True}
                    ],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "999 Empty Way",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60611",
                            "telephone_number": "312-555-0881",
                        }
                    ],
                },
                {
                    "number": "1555555552",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "Oak Clinic Conflicting",
                        "enumeration_date": "2023-05-10",
                        "status": "A",
                    },
                    "taxonomies": [
                        {"code": "207Q00000X", "desc": "Family Medicine", "primary": True}
                    ],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "300 State St",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60602",
                            "telephone_number": "312-555-7777",
                        }
                    ],
                },
            ],
        }

    async def _mock_places(query, **_kwargs):
        return [
            GooglePlaceRecord(
                place_id="maps-no-npi",
                name="Lakeview Boutique Wellness",
                formatted_address="123 Clark St, Chicago, IL 60614",
                city="Chicago",
                state="IL",
                postal_code="60614",
                phone="312-555-0333",
                website_url=None,
                reviews_count=3,
                business_status="OPERATIONAL",
            ),
            GooglePlaceRecord(
                place_id="oak-conflict",
                name="Oak Clinic Conflicting",
                formatted_address="300 State St, Chicago, IL 60602",
                city="Chicago",
                state="IL",
                postal_code="60602",
                phone="312-555-8888",
                website_url="https://oakconflicting.org",
                reviews_count=None,
                business_status="OPERATIONAL",
            ),
        ]

    async def _mock_onsite(url, **_kwargs):
        if "oakconflicting" in url:
            return onsite_scraper.OnsiteIntelligence(
                website_url=url,
                reachable=False,
                site_status="unreachable",
                phones=["312-555-6666"],
            )
        return onsite_scraper.OnsiteIntelligence(website_url=url, reachable=False)

    async def _mock_rdap(*_a, **_kw):
        return None, None

    async def _mock_profiles(**_kw):
        return PublicProfileMatches()

    async def _mock_find_site(**_kw):
        return None

    monkeypatch.setattr("app.services.npi.query_cms_registry", _mock_cms)
    monkeypatch.setattr("app.services.google_maps.search_google_places", _mock_places)
    monkeypatch.setattr("app.services.onsite_scraper.scrape_onsite_website", _mock_onsite)
    monkeypatch.setattr("app.services.onsite_scraper.check_domain_age_rdap", _mock_rdap)
    monkeypatch.setattr("app.services.search_engines.verify_public_profiles", _mock_profiles)
    monkeypatch.setattr("app.services.search_engines.find_official_website", _mock_find_site)

    with client:
        resp = client.post(
            "/api/v1/research/discover",
            json={
                "category": "Family Medicine",
                "country": "US",
                "state": "IL",
                "city": "Chicago",
                "limit": 10,
                "force_refresh": True,
                "sources": {"ai_cross_reference": False},
            },
        )
        assert resp.status_code == 200
        by_name = {i["facility_name"]: i for i in resp.json()["items"]}
        assert by_name["Lakeview Boutique Wellness"]["npi"] == "Unmatched"
        assert by_name["Lakeview Boutique Wellness"]["npi_status"] == "not_found"
        assert by_name["Ghost NPI Only Clinic"]["business_existence_confidence"] < 55.0
        oak = by_name["Oak Clinic Conflicting"]
        assert oak["phone_type"] != "verified_direct"
        assert oak["field_evidence"].get("phone", {}).get("status") == "conflicting", (
            f"Oak conflicting phone status was {oak['field_evidence'].get('phone')}"
        )


def test_diag_section4a_failure_vs_empty(tmp_path, practice_engine, monkeypatch) -> None:
    """Section 4 Q2: Distinguish source HTTP failures from 200 OK empty responses."""
    outbound_guard.reset_all_guards()
    app, client, settings, _ = _make_dev_app_and_client(tmp_path, practice_engine)

    async def _failing_cms(*_a, **_kw):
        raise RuntimeError("CMS 503 outage")

    async def _empty_places(*_a, **_kw):
        return []

    async def _mock_profiles(**_kw):
        return PublicProfileMatches()

    async def _mock_find_site(**_kw):
        return None

    monkeypatch.setattr("app.services.npi.query_cms_registry", _failing_cms)
    monkeypatch.setattr("app.services.google_maps.search_google_places", _empty_places)
    monkeypatch.setattr("app.services.search_engines.verify_public_profiles", _mock_profiles)
    monkeypatch.setattr("app.services.search_engines.find_official_website", _mock_find_site)

    with client:
        with Session(practice_engine) as s:
            adaptive_planner.ensure_active_strategy(s)
            s.commit()

        assert (
            client.post(
                "/api/v1/research/discover",
                json={
                    "category": "Cardiology",
                    "country": "US",
                    "state": "IL",
                    "city": "Chicago",
                    "limit": 5,
                    "force_refresh": True,
                },
            ).status_code
            == 200
        )

        with Session(practice_engine) as s:
            cms_src = s.scalar(
                select(ResearchSource).where(ResearchSource.name == "CMS NPI Registry")
            )
            maps_src = s.scalar(
                select(ResearchSource).where(ResearchSource.name == "Google Maps Places API")
            )
            assert cms_src is not None and cms_src.beta_failure > 1.0
            assert maps_src is not None
            assert maps_src.beta_failure == 1.0, (
                f"200 OK empty Maps response falsely penalized beta_failure={maps_src.beta_failure}"
            )


def test_diag_section4b_feedback_attribution_and_dedupe(practice_engine) -> None:
    """Section 4 Q4 & Q6: Field-matched source attribution and duplicate feedback resistance."""
    with Session(practice_engine) as s:
        prac = Practice(
            practice_name="Attr Check GI",
            normalized_name="attr check gi",
            main_phone="312-555-0144",
            first_discovered_at=datetime.now(UTC),
        )
        s.add(prac)
        s.flush()
        subj = intelligence.get_or_create_practice_subject(s, prac.id)
        src_cms = intelligence.ensure_research_source(s, "CMS NPI Registry")
        src_maps = intelligence.ensure_research_source(s, "Google Maps Places API")
        s.add(
            ResearchEvidence(
                subject_id=subj.id,
                field_name="phone",
                observed_value="312-555-0144",
                source_id=src_maps.id,
                collected_at=datetime.now(UTC) - timedelta(minutes=5),
                evidence_status="likely",
            )
        )
        s.add(
            ResearchEvidence(
                subject_id=subj.id,
                field_name="npi",
                observed_value="1999999999",
                source_id=src_cms.id,
                collected_at=datetime.now(UTC),
                evidence_status="verified",
            )
        )
        s.commit()
        cms_beta_before = src_cms.beta_failure
        maps_beta_before = src_maps.beta_failure

        # disconnected_phone without source_name must blame Maps, not CMS
        job_runner.record_lead_feedback(s, feedback_type="disconnected_phone", subject_id=subj.id)
        s.commit()
        s.refresh(src_cms)
        s.refresh(src_maps)
        assert src_cms.beta_failure == cms_beta_before, (
            "disconnected_phone misattributed to CMS NPI Registry "
            f"({cms_beta_before} -> {src_cms.beta_failure})"
        )
        assert src_maps.beta_failure > maps_beta_before

        # 5 duplicate wrong_practice events for one subject must not inflate penalty/adapt
        base_strat = adaptive_planner.ensure_active_strategy(s)
        base_thresh = base_strat.decision_thresholds["early_stop_identity"]
        beta_start = src_maps.beta_failure
        for _ in range(5):
            job_runner.record_lead_feedback(
                s,
                feedback_type="wrong_practice",
                subject_id=subj.id,
                source_name="Google Maps Places API",
            )
        s.commit()
        s.refresh(src_maps)
        assert src_maps.beta_failure <= beta_start + 1.1, (
            f"Duplicate feedback inflated beta_failure: {beta_start} -> {src_maps.beta_failure}"
        )
        strat_after = adaptive_planner.evaluate_and_adapt_strategy(s, min_feedback_samples=2)
        assert strat_after.decision_thresholds["early_stop_identity"] == base_thresh, (
            "Single duplicated feedback distorted early_stop_identity "
            f"({base_thresh} -> {strat_after.decision_thresholds['early_stop_identity']})"
        )


def test_diag_section5_scoring_calibration_denominators(practice_engine) -> None:
    """Section 5: Domain-specific denominators, interested vs converted, held-out gating."""
    with Session(practice_engine) as s:
        scoring_calibration.ensure_active_scoring_version(s)
        subj_ids = []
        for idx in range(6):
            p = Practice(
                practice_name=f"Calib Domain Clinic {idx}",
                normalized_name=f"calib domain clinic {idx}",
                first_discovered_at=datetime.now(UTC),
            )
            s.add(p)
            s.flush()
            subj_ids.append(intelligence.get_or_create_practice_subject(s, p.id).id)

        for subj_id, ft in [
            (subj_ids[0], "correct_practice"),
            (subj_ids[1], "wrong_practice"),
            (subj_ids[2], "correct_provider_affiliation"),
            (subj_ids[2], "incorrect_provider_affiliation"),
            (subj_ids[0], "correct_phone"),
            (subj_ids[1], "disconnected_phone"),
            (subj_ids[3], "shared_reception"),
            (subj_ids[0], "independent_practice"),
            (subj_ids[4], "corporate_owned_practice"),
            (subj_ids[0], "interested"),
            (subj_ids[5], "converted_customer"),
        ]:
            s.add(LeadFeedbackEvent(subject_id=subj_id, feedback_type=ft))
        s.flush()

        ver1 = scoring_calibration.calibrate_scoring_weights(s, min_feedback_samples=5)
        m1 = ver1.evaluation_metrics
        rate_id_1 = m1["wrong_identity_rate"]
        rate_corp_1 = m1["corporate_false_positive_rate"]
        rate_conv_1 = m1.get("conversion_rate")
        assert m1["interested_count"] == 1
        assert m1["converted_count"] == 1

        # Add 10 disconnected_phone events -> must not dilute identity/corp/conv rates
        for j in range(10):
            pj = Practice(
                practice_name=f"Phone Only {j}",
                normalized_name=f"phone only {j}",
                first_discovered_at=datetime.now(UTC),
            )
            s.add(pj)
            s.flush()
            sj = intelligence.get_or_create_practice_subject(s, pj.id)
            s.add(LeadFeedbackEvent(subject_id=sj.id, feedback_type="disconnected_phone"))
        s.flush()

        ver2 = scoring_calibration.calibrate_scoring_weights(s, min_feedback_samples=5)
        m2 = ver2.evaluation_metrics
        assert m2["wrong_identity_rate"] == rate_id_1, (
            f"Phone feedback diluted wrong_identity_rate: {rate_id_1} -> "
            f"{m2['wrong_identity_rate']} (metrics={m2})"
        )
        assert m2["corporate_false_positive_rate"] == rate_corp_1, (
            "Phone feedback diluted corporate_false_positive_rate: "
            f"{rate_corp_1} -> {m2['corporate_false_positive_rate']}"
        )
        assert m2.get("conversion_rate") == rate_conv_1, (
            f"Phone feedback diluted conversion_rate: {rate_conv_1} -> "
            f"{m2.get('conversion_rate')}"
        )


def test_diag_section6_ai_and_token_efficiency(tmp_path, practice_engine, monkeypatch) -> None:
    """Section 6: AI skip, closed-clinic skip, cache reuse, model tiering, retry caps."""
    outbound_guard.reset_all_guards()
    outbound_guard.set_runtime_policy(
        outbound_guard.HostGuardPolicy(
            min_delay_ms=1,
            jitter_ms=1,
            max_retries=2,
            backoff_base_ms=2,
            circuit_failures=4,
            circuit_cooldown_sec=5,
        )
    )
    app, client, settings, _ = _make_dev_app_and_client(tmp_path, practice_engine)

    metrics = {
        "ai_calls": 0,
        "cms_calls": 0,
        "places_calls": 0,
        "onsite_urls": [],
        "rdap_urls": [],
        "closed_clinic_enriched": False,
        "search_calls": 0,
    }

    async def _mock_cms(params, **_kwargs):
        metrics["cms_calls"] += 1
        return {
            "result_count": 2,
            "results": [
                {
                    "number": "1888111111",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "HighConf Independent Ortho",
                        "enumeration_date": "2024-06-01",
                        "status": "A",
                    },
                    "taxonomies": [
                        {"code": "207X00000X", "desc": "Orthopaedic Surgery", "primary": True}
                    ],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "100 Main St",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60601",
                            "telephone_number": "312-555-0111",
                        }
                    ],
                },
                {
                    "number": "1888222222",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "Shuttered Old Clinic",
                        "enumeration_date": "2010-01-01",
                        "status": "A",
                    },
                    "taxonomies": [
                        {"code": "207X00000X", "desc": "Orthopaedic Surgery", "primary": True}
                    ],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "200 Dead St",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60601",
                            "telephone_number": "312-555-0222",
                        }
                    ],
                },
            ],
        }

    async def _mock_places(query, **_kwargs):
        metrics["places_calls"] += 1
        return [
            GooglePlaceRecord(
                place_id="highconf-ortho",
                name="HighConf Independent Ortho",
                formatted_address="100 Main St, Chicago, IL 60601",
                city="Chicago",
                state="IL",
                postal_code="60601",
                phone="312-555-0111",
                website_url="https://highconfortho.org",
                reviews_count=4,
                business_status="OPERATIONAL",
            ),
            GooglePlaceRecord(
                place_id="closed-clinic",
                name="Shuttered Old Clinic",
                formatted_address="200 Dead St, Chicago, IL 60601",
                city="Chicago",
                state="IL",
                postal_code="60601",
                phone="312-555-0222",
                website_url="https://shutteredoldclinic.org",
                reviews_count=40,
                business_status="CLOSED_PERMANENTLY",
            ),
        ]

    async def _mock_onsite(url, **_kwargs):
        metrics["onsite_urls"].append(url)
        if "shuttered" in url:
            metrics["closed_clinic_enriched"] = True
        return onsite_scraper.OnsiteIntelligence(
            website_url=url,
            reachable=True,
            site_status="ok",
            email="office@highconfortho.org",
            emails=["office@highconfortho.org"],
            phones=["312-555-0111"],
            email_mx_valid=True,
            estimated_providers_onsite=2,
            domain_registered_date="2024-05-15",
            text_sample=(
                "HighConf Independent Ortho Dr. Patel and Dr. Rao direct line 312-555-0111."
            ),
        )

    async def _mock_rdap(url, **_kwargs):
        metrics["rdap_urls"].append(url)
        return "2024-05-15", 200

    async def _mock_profiles(**_kwargs):
        metrics["search_calls"] += 1
        return PublicProfileMatches()

    async def _mock_find_site(**_kwargs):
        metrics["search_calls"] += 1
        return None

    def _mock_guarded_sync(_client, _method, url, **_kwargs):
        metrics["ai_calls"] += 1
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "verification_confidence": 90.0,
                                            "match_status": "VERIFIED_EXACT",
                                            "ai_reasoning": "OK",
                                            "discrepancies": [],
                                            "detected_ehr_tech": [],
                                            "detected_patient_portal": None,
                                            "b2b_sales_angle": "Pitch",
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 40},
            },
        )

    monkeypatch.setattr("app.services.npi.query_cms_registry", _mock_cms)
    monkeypatch.setattr("app.services.google_maps.search_google_places", _mock_places)
    monkeypatch.setattr("app.services.onsite_scraper.scrape_onsite_website", _mock_onsite)
    monkeypatch.setattr("app.services.onsite_scraper.check_domain_age_rdap", _mock_rdap)
    monkeypatch.setattr("app.services.search_engines.verify_public_profiles", _mock_profiles)
    monkeypatch.setattr("app.services.search_engines.find_official_website", _mock_find_site)
    monkeypatch.setattr("app.services.outbound_guard.guarded_sync_request", _mock_guarded_sync)

    try:
        with client:
            r1 = client.post(
                "/api/v1/research/discover",
                json={
                    "category": "Orthopaedics",
                    "country": "US",
                    "state": "IL",
                    "city": "Chicago",
                    "limit": 10,
                },
            )
            assert r1.status_code == 200
            assert not metrics["closed_clinic_enriched"], (
                "CLOSED_PERMANENTLY clinic triggered wasteful onsite scrape"
            )
            assert not any("shuttered" in u for u in metrics["rdap_urls"]), (
                "CLOSED_PERMANENTLY triggered RDAP"
            )
            assert metrics["ai_calls"] == 0, (
                f"High-confidence/closed clinics invoked AI {metrics['ai_calls']} times"
            )
            usage_r1 = r1.json()["token_usage"]
            assert usage_r1["ai_calls_skipped"] >= 1
            assert usage_r1["estimated_cost_usd"] == 0.0

            cms_before = metrics["cms_calls"]
            places_before = metrics["places_calls"]
            r2 = client.post(
                "/api/v1/research/discover",
                json={
                    "category": "Orthopaedics",
                    "country": "US",
                    "state": "IL",
                    "city": "Chicago",
                    "limit": 10,
                },
            )
            assert r2.status_code == 200 and r2.json()["from_cache"] is True
            assert metrics["cms_calls"] == cms_before and metrics["places_calls"] == places_before
            assert r2.json()["token_usage"]["cache_hits"] >= 1
            # Naive all-source baseline calls every configured source & LLM per lead (>=2 AI calls)
            assert metrics["ai_calls"] < 2

        r_routine = ai_reasoning.execute_ai_cross_reference(
            AICrossReferenceRequest(
                npi="1888111111",
                practice_name="Simple Ortho",
                city="Chicago",
                state="IL",
                task_complexity="routine",
            ),
            settings,
        )
        assert "flash" in r_routine.llm_model_used
        r_complex = ai_reasoning.execute_ai_cross_reference(
            AICrossReferenceRequest(
                npi="1888111111",
                practice_name="Conflict Ortho LLC",
                npi_official_address="999 Other Blvd, Peoria, IL",
                city="Chicago",
                state="IL",
                task_complexity="complex",
            ),
            settings,
        )
        assert "pro" in r_complex.llm_model_used

        attempts = {"count": 0}

        class _RetryClient:
            async def request(self, _m, _u, **_kw):
                attempts["count"] += 1
                return httpx.Response(503, headers={"Retry-After": "0"})

        asyncio.run(
            outbound_guard.guarded_async_request(
                _RetryClient(), "GET", "https://retry.example.org/test"
            )
        )
        assert attempts["count"] == 3
    finally:
        outbound_guard.set_runtime_policy(None)
        outbound_guard.reset_all_guards()


def test_diag_section7a_duplicate_active_run_guard(tmp_path, practice_engine, monkeypatch) -> None:
    """Section 7: Launching duplicate active DiscoveryRun for identical query must be prevented."""
    app, client, settings, factory = _make_dev_app_and_client(tmp_path, practice_engine)

    async def _slow_discover(req, **_kw):
        await asyncio.sleep(0.25)
        from app.schemas.research import AllSourceDiscoveryResponse

        return AllSourceDiscoveryResponse(
            query_summary="Test", source_mode="live_cms_and_ai", total_count=0, items=[]
        )

    monkeypatch.setattr("app.services.discovery.discover_all_sources", _slow_discover)

    with client:
        req_payload = {"category": "Cardiology", "country": "US", "state": "IL", "limit": 5}
        first = client.post("/api/v1/research/runs", json=req_payload)
        assert first.status_code == 201
        second = client.post("/api/v1/research/runs", json=req_payload)
        assert second.status_code in {200, 409} or second.json()["id"] == first.json()["id"], (
            f"Duplicate active DiscoveryRun created: {first.json()['id']} vs "
            f"{second.json()['id']} (status {second.status_code})"
        )
        for _ in range(30):
            st = client.get(f"/api/v1/research/runs/{first.json()['id']}").json()["status"]
            if st not in {"queued", "running"}:
                break
            time.sleep(0.05)


def test_diag_section7b_orphaned_run_recovery_on_restart(tmp_path) -> None:
    """Section 7: Application restart must recover orphaned running/queued runs cleanly."""
    standalone_settings = Settings(
        app_environment="development",
        standalone_mode=True,
        discovery_cache_path=str(tmp_path / "restart-cache.sqlite"),
    )
    app1 = create_app(standalone_settings)
    with TestClient(app1):
        with app1.state.session_factory() as s:
            orphan = DiscoveryRun(
                query_summary="Crashed Mid-Sweep",
                request_payload={"category": "Cardiology", "country": "US", "state": "IL"},
                status="running",
                cursor_state={"completed_states": ["IL"]},
                started_at=datetime.now(UTC) - timedelta(minutes=2),
            )
            s.add(orphan)
            s.commit()
            orphan_id = orphan.id

    app2 = create_app(standalone_settings)
    with TestClient(app2):
        with app2.state.session_factory() as s:
            recovered = s.get(DiscoveryRun, orphan_id)
            assert recovered is not None
            assert recovered.status in {"paused", "failed"}, (
                f"Orphaned 'running' DiscoveryRun stayed '{recovered.status}' across restart"
            )


def test_diag_section8_security_and_prompt_sanitization(tmp_path, practice_engine, caplog) -> None:
    """Section 8: Verify SSRF redirect block, prompt secret isolation, and no secret logging."""
    outbound_guard.reset_all_guards()
    app, client, settings, _ = _make_dev_app_and_client(tmp_path, practice_engine)
    caplog.set_level(logging.DEBUG)

    req = AICrossReferenceRequest(
        npi="1234567890", practice_name="Safe GI Clinic", city="Chicago", state="IL"
    )
    prompt_txt = ai_reasoning._build_user_prompt(req)
    assert "AIzaSyDiagGeminiTestKey" not in prompt_txt
    assert "AIzaSyDiagGmapsTestKey" not in prompt_txt

    class _RedirectConn:
        def request(self, *_a, **_kw):
            pass

        def getresponse(self):
            class _R:
                status = 302

                def getheader(self, name):
                    return (
                        "https://169.254.169.254/latest/meta-data/"
                        if name.lower() == "location"
                        else None
                    )

                def read(self, *_a):
                    return b""

            return _R()

        def close(self):
            pass

    c = SafeOutboundClient(
        resolver=lambda _h, _p: ["93.184.216.34"],
        connection_factory=lambda *_a: _RedirectConn(),
    )
    with pytest.raises(OutboundPolicyError):
        c.get("https://publicclinic.org/")

    with client:
        put_r = client.put(
            "/api/v1/research/secrets",
            json={"gemini_api_key": "AIzaSySuperSecretDiagnosticLogCheck_999"},
        )
        assert put_r.status_code == 200
        assert "AIzaSySuperSecretDiagnosticLogCheck_999" not in put_r.text
        assert "AIzaSySuperSecretDiagnosticLogCheck_999" not in caplog.text


def test_diag_deep_debug_alabama_preserved_on_state_all(
    tmp_path, practice_engine, monkeypatch
) -> None:
    """Alabama ('AL') clinics must keep state='AL' when searching state='ALL'."""
    outbound_guard.reset_all_guards()
    _app, client, _settings, _factory = _make_dev_app_and_client(tmp_path, practice_engine)

    async def _mock_places(query: str, **_kwargs):
        return [
            GooglePlaceRecord(
                place_id="al-bham-gi-1",
                name="Gulf Coast GI Associates",
                formatted_address="2100 Magnolia Ave S, Birmingham, AL 35205",
                city="Birmingham",
                state="AL",
                postal_code="35205",
                phone="205-555-0188",
                website_url="https://gulfcoastgi.com/",
                rating=4.8,
                reviews_count=6,
                business_status="OPERATIONAL",
            )
        ]

    async def _empty_cms(_params, **_kwargs):
        return {"result_count": 0, "results": []}

    async def _noop_onsite(*_a, **_kw):
        return onsite_scraper.OnsiteIntelligence(
            website_url="https://gulfcoastgi.com/",
            reachable=False,
            site_status="offline",
        )

    monkeypatch.setattr("app.services.google_maps.search_google_places", _mock_places)
    monkeypatch.setattr("app.services.npi.query_cms_registry", _empty_cms)
    monkeypatch.setattr("app.services.onsite_scraper.scrape_onsite_website", _noop_onsite)
    monkeypatch.setattr(
        "app.services.search_engines.verify_public_profiles",
        lambda **_kw: asyncio.sleep(0, result=PublicProfileMatches()),
    )

    with client:
        resp = client.post(
            "/api/v1/research/discover",
            json={
                "category": "Gastroenterology",
                "country": "US",
                "state": "ALL",
                "limit": 5,
                "force_refresh": True,
                "verify_with_search_engines": False,
                "enable_onsite_scrape": False,
            },
        )
        assert resp.status_code == 200, resp.text
        items = resp.json()["items"]
        assert len(items) == 1
        assert items[0]["state"] == "AL", f"Alabama state wrongly rewritten to {items[0]['state']}"


def test_diag_deep_debug_gmaps_http_error_surfaced_not_silent(
    tmp_path, practice_engine, monkeypatch
) -> None:
    """Google Places HTTP errors must populate error_out and surface in discovery warnings."""
    outbound_guard.reset_all_guards()
    _app, client, _settings, _factory = _make_dev_app_and_client(
        tmp_path, practice_engine, gemini_key=None
    )

    async def _mock_gmaps_403(_client, method, url, **_kwargs):
        return httpx.Response(
            403,
            json={"error": {"message": "API key expired for Places API."}},
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr("app.services.outbound_guard.guarded_async_request", _mock_gmaps_403)
    errs: list[str] = []
    places = asyncio.run(
        google_maps.search_google_places(
            "Gastroenterology in Chicago, IL",
            api_key="AIzaSyDiagSecretKeyDoNotLeak_1234",
            error_out=errs,
        )
    )
    assert places == []
    assert errs and any("403" in e for e in errs), f"Expected sanitized 403 error, got {errs}"
    assert all("AIzaSyDiagSecretKeyDoNotLeak" not in e for e in errs)

    async def _empty_cms(_params, **_kwargs):
        return {"result_count": 0, "results": []}

    monkeypatch.setattr("app.services.npi.query_cms_registry", _empty_cms)

    with client:
        resp = client.post(
            "/api/v1/research/discover",
            json={
                "category": "Gastroenterology",
                "country": "US",
                "state": "IL",
                "city": "Chicago",
                "limit": 5,
                "force_refresh": True,
                "verify_with_search_engines": False,
                "enable_onsite_scrape": False,
                "sources": {"npi": True, "google_maps": True},
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["items"] == []
        assert any("403" in w or "Places" in w for w in body["warnings"]), (
            f"Expected Google Places error in warnings, got {body['warnings']}"
        )


def test_diag_deep_debug_bing_cka_unwrap_and_no_negative_cache_on_failure(
    tmp_path, monkeypatch
) -> None:
    """Bing ck/a u=a1 decode, skip 7d negative cache on failure, ignore extra cache keys."""
    outbound_guard.reset_all_guards()
    encoded = base64.urlsafe_b64encode(b"https://gulfcoastgi.com/team").decode("ascii").rstrip("=")
    raw_bing = f"https://www.bing.com/ck/a?!&&p=123&u=a1{encoded}&ntb=1"
    assert search_engines._unwrap_search_href(raw_bing) == "https://gulfcoastgi.com/team"

    cache_db = str(tmp_path / "search-cache.sqlite")
    phase = {"ok": False}

    async def _mock_search_get(_client, method, url, **_kwargs):
        if not phase["ok"]:
            return httpx.Response(
                503, text="Service Unavailable", request=httpx.Request(method, url)
            )
        if "bing.com" in url:
            html = (
                f'<a href="{raw_bing}">Gulf Coast GI Clinic</a>'
                '<a href="https://www.doximity.com/pub/gulf-coast-gi-clinic">'
                "Gulf Coast GI Clinic Doximity</a>"
            )
            return httpx.Response(200, text=html, request=httpx.Request(method, url))
        return httpx.Response(503, text="Retry", request=httpx.Request(method, url))

    monkeypatch.setattr("app.services.outbound_guard.guarded_async_request", _mock_search_get)

    first = asyncio.run(
        search_engines.find_official_website(
            facility_name="Gulf Coast GI Clinic",
            city="Birmingham",
            state="AL",
            cache_db_path=cache_db,
        )
    )
    assert first is None

    first_prof = asyncio.run(
        search_engines.verify_public_profiles(
            facility_name="Gulf Coast GI Clinic",
            city="Birmingham",
            state="AL",
            cache_db_path=cache_db,
        )
    )
    assert first_prof.doximity_url is None

    phase["ok"] = True
    second = asyncio.run(
        search_engines.find_official_website(
            facility_name="Gulf Coast GI Clinic",
            city="Birmingham",
            state="AL",
            cache_db_path=cache_db,
        )
    )
    assert second == "https://gulfcoastgi.com", f"7-day negative cache blocked retry: {second}"

    second_prof = asyncio.run(
        search_engines.verify_public_profiles(
            facility_name="Gulf Coast GI Clinic",
            city="Birmingham",
            state="AL",
            cache_db_path=cache_db,
        )
    )
    assert second_prof.doximity_url == "https://www.doximity.com/pub/gulf-coast-gi-clinic"

    # Cached dict with unexpected legacy keys must deserialize safely
    local_cache.set_cached_onsite(
        cache_db,
        "profiles:US:IL:Chicago:legacy cached clinic",
        {
            "doximity_url": "https://www.doximity.com/pub/legacy-cached-clinic",
            "yelp_url": None,
            "unexpected_legacy_field": "ignore-me",
        },
    )
    loaded = asyncio.run(
        search_engines.verify_public_profiles(
            facility_name="Legacy Cached Clinic",
            city="Chicago",
            state="IL",
            cache_db_path=cache_db,
        )
    )
    assert loaded.doximity_url == "https://www.doximity.com/pub/legacy-cached-clinic"


def test_diag_deep_debug_onsite_subpage_www_apex_match() -> None:
    """find_subpage_urls must treat www.<domain> and apex <domain> as the same site."""
    html = """
    <html><body>
      <a href="https://www.gulfcoastgi.com/our-doctors">Our Doctors</a>
      <a href="https://www.gulfcoastgi.com/contact-us">Contact Us</a>
      <a href="https://externalclinic.org/contact">External Link</a>
    </body></html>
    """
    subs = onsite_scraper.find_subpage_urls("https://gulfcoastgi.com/", html)
    assert "https://www.gulfcoastgi.com/our-doctors" in subs
    assert "https://www.gulfcoastgi.com/contact-us" in subs
    assert all("externalclinic.org" not in u for u in subs)


def test_diag_deep_debug_secrets_vault_explicit_npi_registry_url(tmp_path) -> None:
    """Explicit Settings.npi_registry_url enables CMS while unconfigured default stays manual."""
    base_settings = Settings(
        app_environment="development",
        standalone_mode=True,
        discovery_cache_path=str(tmp_path / "vault-default.sqlite"),
    )
    eff_default = secrets_vault.resolve_effective_secrets(base_settings)
    assert eff_default.cms_npi_configured is False
    assert eff_default.cms_npi_source == "none"

    explicit_settings = Settings(
        app_environment="development",
        standalone_mode=True,
        discovery_cache_path=str(tmp_path / "vault-explicit.sqlite"),
        npi_registry_url="https://npiregistry.cms.hhs.gov/api/?version=2.1",
    )
    eff_explicit = secrets_vault.resolve_effective_secrets(explicit_settings)
    assert eff_explicit.cms_npi_configured is True
    assert eff_explicit.cms_npi_source == "env"


def test_diag_deep_debug_telemetry_false_positive_denominator_and_dedupe(practice_engine) -> None:
    """Telemetry false_positive_rate must deduplicate subjects and ignore unrelated feedback."""
    with Session(practice_engine) as s:
        p1 = Practice(
            practice_name="Verified Independent GI",
            normalized_name="verified independent gi",
            main_phone="312-555-0111",
            first_discovered_at=datetime.now(UTC),
        )
        p2 = Practice(
            practice_name="Corporate Chain GI",
            normalized_name="corporate chain gi",
            main_phone="312-555-0112",
            first_discovered_at=datetime.now(UTC),
        )
        s.add_all([p1, p2])
        s.flush()
        subj1 = intelligence.get_or_create_practice_subject(s, p1.id)
        subj2 = intelligence.get_or_create_practice_subject(s, p2.id)

        s.add(LeadFeedbackEvent(subject_id=subj1.id, feedback_type="correct_practice"))
        for _ in range(3):
            s.add(LeadFeedbackEvent(subject_id=subj2.id, feedback_type="corporate_owned_practice"))
        for _ in range(5):
            s.add(LeadFeedbackEvent(subject_id=subj1.id, feedback_type="disconnected_phone"))
            s.add(LeadFeedbackEvent(subject_id=subj2.id, feedback_type="interested"))
        s.commit()

        telemetry = job_runner.build_intelligence_telemetry(s)
        assert telemetry["false_positive_rate"] == pytest.approx(0.5, abs=0.01), (
            "Expected false_positive_rate=0.5 (1/2 subjects), "
            f"got {telemetry['false_positive_rate']}"
        )


def test_diag_gmaps_geo_restriction_and_india_out_of_state_filter(
    tmp_path, practice_engine, monkeypatch
) -> None:
    """Google Places searchText must send NY bounds and reject India/MI/AL results."""
    outbound_guard.reset_all_guards()
    _app, client, _settings, _factory = _make_dev_app_and_client(tmp_path, practice_engine)

    # Verify parse_place_item extracts country='IN' & 'US'
    in_parsed = google_maps.parse_place_item(
        {
            "id": "in-chd-1",
            "displayName": {"text": "Sector 19 Maternity Clinic"},
            "formattedAddress": "House No.5, Sector 19-A, Chandigarh, 160019, India",
            "addressComponents": [
                {"types": ["locality"], "longText": "Chandigarh"},
                {"types": ["administrative_area_level_1"], "shortText": "CH"},
                {"types": ["country"], "shortText": "IN"},
            ],
            "nationalPhoneNumber": "098761 30286",
        }
    )
    assert in_parsed.country == "IN"

    captured_payloads: list[dict] = []

    async def _mock_gmaps_post(_client, method, url, **kwargs):
        if "json" in kwargs:
            captured_payloads.append(kwargs["json"])
        return httpx.Response(
            200,
            json={
                "places": [
                    {
                        "id": "in-chd-1",
                        "displayName": {"text": "Chandigarh OB/GYN Care"},
                        "formattedAddress": "House No.5, Sector 19-A, Chandigarh, 160019, India",
                        "addressComponents": [
                            {"types": ["locality"], "longText": "Chandigarh"},
                            {"types": ["administrative_area_level_1"], "shortText": "CH"},
                            {"types": ["country"], "shortText": "IN"},
                        ],
                        "nationalPhoneNumber": "098761 30286",
                    },
                    {
                        "id": "us-mi-1",
                        "displayName": {"text": "Clinton Township Women Clinic"},
                        "formattedAddress": "44200 Garfield Rd, Clinton Township, MI 48038, USA",
                        "addressComponents": [
                            {"types": ["locality"], "longText": "Clinton Township"},
                            {"types": ["administrative_area_level_1"], "shortText": "MI"},
                            {"types": ["country"], "shortText": "US"},
                        ],
                        "nationalPhoneNumber": "(586) 412-5117",
                    },
                    {
                        "id": "us-ny-1",
                        "displayName": {"text": "Hudson Heights Women Clinic"},
                        "formattedAddress": "622 W 168th St Apt 5C, New York, NY 10032, USA",
                        "addressComponents": [
                            {"types": ["locality"], "longText": "New York"},
                            {"types": ["administrative_area_level_1"], "shortText": "NY"},
                            {"types": ["country"], "shortText": "US"},
                        ],
                        "nationalPhoneNumber": "212-305-2500",
                    },
                ]
            },
            request=httpx.Request(method, url),
        )

    async def _empty_cms(_params, **_kwargs):
        return {"result_count": 0, "results": []}

    monkeypatch.setattr("app.services.outbound_guard.guarded_async_request", _mock_gmaps_post)
    monkeypatch.setattr("app.services.npi.query_cms_registry", _empty_cms)
    monkeypatch.setattr(
        "app.services.search_engines.verify_public_profiles",
        lambda **_kw: asyncio.sleep(0, result=PublicProfileMatches()),
    )

    with client:
        resp = client.post(
            "/api/v1/research/discover",
            json={
                "category": "OB/GYN",
                "country": "US",
                "state": "NY",
                "states": ["NY"],
                "limit": 10,
                "force_refresh": True,
                "enable_onsite_scrape": False,
                "verify_with_search_engines": False,
                "sources": {"npi": True, "google_maps": True, "websites": False},
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert captured_payloads, "Expected Google Places JSON request payload"
        rect = (captured_payloads[0].get("locationRestriction") or {}).get("rectangle") or {}
        assert rect.get("low", {}).get("latitude") == regions.US_STATE_BOUNDS["NY"][0]
        assert rect.get("high", {}).get("longitude") == regions.US_STATE_BOUNDS["NY"][3]

        items = body["items"]
        assert len(items) == 1, (
            f"Expected only NY clinic, got {[(i['facility_name'], i['state']) for i in items]}"
        )
        assert items[0]["state"] == "NY"
        assert "Hudson Heights" in items[0]["facility_name"]
        assert any("out-of-region" in w for w in body["warnings"])


def test_diag_phone_no_false_verified_direct_for_maps_website_only() -> None:
    """Google Maps + Website match alone without solo NPI or direct cue is not verified_direct."""
    cls = lead_qualifier.classify_phone_intelligence(
        "098761 30286",
        website_text="Sector 19 Maternity Clinic Chandigarh. Call us for appointments.",
        users_count=1,
        onsite_phone_matched=True,
        sources_corroborated=2,
        is_solo_npi=False,
    )
    assert cls.phone_type == "likely_direct"
    assert cls.phone_type != "verified_direct"

    solo_verified = lead_qualifier.classify_phone_intelligence(
        "212-305-2500",
        users_count=1,
        onsite_phone_matched=True,
        sources_corroborated=2,
        is_solo_npi=True,
    )
    assert solo_verified.phone_type == "verified_direct"


def test_diag_mx_doh_google_fallback_when_cloudflare_timeouts(tmp_path, monkeypatch) -> None:
    """MX check falls back to dns.google when cloudflare-dns.com hits ConnectTimeout."""
    outbound_guard.reset_all_guards()
    cache_db = str(tmp_path / "mx-cache.sqlite")
    seen_hosts: list[str] = []

    async def _mock_doh(_client, method, url, **_kwargs):
        seen_hosts.append(url)
        if "cloudflare-dns.com" in url:
            raise httpx.ConnectTimeout("timeout reaching cloudflare-dns.com")
        return httpx.Response(
            200,
            json={"Status": 0, "Answer": [{"type": 15, "data": "10 mail.nyclinic.org."}]},
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr("app.services.outbound_guard.guarded_async_request", _mock_doh)
    valid = asyncio.run(
        onsite_scraper.check_email_mx_valid("intake@nyclinic.org", cache_db_path=cache_db)
    )
    assert valid is True
    assert any("cloudflare-dns.com" in u for u in seen_hosts)
    assert any("dns.google" in u for u in seen_hosts)


def test_diag_cdp_sidecar_endpoint_and_raw_ws_fallback(tmp_path, monkeypatch) -> None:
    """browser_inspector connects to CDP sidecar even when Playwright is not installed."""
    outbound_guard.reset_all_guards()
    connect_host, port, http_base, host_hdr = browser_inspector._resolve_cdp_target(
        "http://127.0.0.1:9222"
    )
    assert connect_host == "127.0.0.1"
    assert port == 9222
    assert http_base == "http://127.0.0.1:9222"
    assert host_hdr == "127.0.0.1:9222"

    monkeypatch.setattr(
        browser_inspector,
        "validate_https_destination",
        lambda _u: ("ex.org", 443, "93.184.216.34"),
    )

    orig_import = importlib.import_module

    def _no_playwright(name: str, *args, **kwargs):
        if name == "playwright.async_api":
            raise ModuleNotFoundError("No module named 'playwright'")
        return orig_import(name, *args, **kwargs)

    async def _fake_cdp(target_url: str, *, ws_url: str, timeout_sec: int):
        assert ws_url == "http://browser:9222"
        return (
            200,
            "Hudson Gynecology",
            "<html><body><h1>Hudson Gynecology</h1>"
            "<a href='mailto:care@hudsongyn.com'>Email</a></body></html>",
        )

    async def _fake_mx(*_a, **_kw):
        return True

    monkeypatch.setattr(importlib, "import_module", _no_playwright)
    monkeypatch.setattr(browser_inspector, "_fetch_rendered_via_cdp", _fake_cdp)
    monkeypatch.setattr(onsite_scraper, "check_email_mx_valid", _fake_mx)

    settings = Settings(
        _env_file=None,
        standalone_mode=True,
        discovery_cache_path=str(tmp_path / "cdp-cache.sqlite"),
        enable_browser_enrichment=True,
        browser_ws_endpoint="http://browser:9222",
    )
    result = asyncio.run(
        browser_inspector.inspect_site_with_browser("https://hudsongyn.com", settings=settings)
    )
    assert result["mode"] == "browser"
    assert result["reachable"] is True
    assert result["email"] == "care@hudsongyn.com"


def test_diag_batch1_vault_raise_on_error_and_put_409(tmp_path, practice_engine) -> None:
    """Corrupt vault raises when raise_on_error=True and PUT /secrets returns 409."""
    _app, client, settings, _ = _make_dev_app_and_client(tmp_path, practice_engine)
    vault_path = secrets_vault.vault_file_path(settings)
    vault_path.parent.mkdir(parents=True, exist_ok=True)
    vault_path.write_bytes(b"corrupted-vault-payload-not-valid-json")

    with pytest.raises(secrets_vault.VaultError):
        secrets_vault.load_vault(settings, raise_on_error=True)

    # Default read path stays backward-compatible and returns an empty VaultPayload
    assert secrets_vault.load_vault(settings).gemini_api_key is None

    with client:
        resp = client.put(
            "/api/v1/research/secrets",
            json={"gemini_api_key": "AIzaSyShouldNotOverwriteCorruptVault"},
        )
        assert resp.status_code == 409, resp.text
        assert vault_path.read_bytes() == b"corrupted-vault-payload-not-valid-json"


def test_diag_batch1_ai_model_validation_thoughts_tokens_and_boundaries(monkeypatch) -> None:
    """Reject path-injection model names, count thoughtsTokenCount, avoid substring hits."""
    ok, msg = ai_reasoning.verify_gemini_key("AIzaSyFakeKey", model_name="../evil/path")
    assert ok is False
    assert "Invalid Gemini model name" in msg

    def _mock_gemini(_client, method, url, **_kwargs):
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "verification_confidence": 88.0,
                                            "match_status": "VERIFIED_HIGH_CONFIDENCE",
                                            "ai_reasoning": "Matched",
                                            "discrepancies": [],
                                            "detected_ehr_tech": [],
                                            "detected_patient_portal": None,
                                            "b2b_sales_angle": "Pitch",
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 100,
                    "candidatesTokenCount": 25,
                    "thoughtsTokenCount": 75,
                },
            },
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr("app.services.outbound_guard.guarded_sync_request", _mock_gemini)
    req = AICrossReferenceRequest(
        npi="1234567890",
        practice_name="Heart Center",
        npi_official_address="100 Main St, Chicago, IL 60601",
        city="Chicago",
        state="IN",
        website_text_sample="An epic story of clinical care in Springfield.",
    )
    llm_resp = ai_reasoning.cross_reference_with_gemini(req, "AIzaSyFakeKey", "gemini-2.5-flash")
    assert llm_resp.completion_tokens == 100

    heur = ai_reasoning.heuristic_cross_reference(
        AICrossReferenceRequest(
            npi="1234567890",
            practice_name="Heart Center",
            npi_official_address="100 Main St, Chicago, IN 46204",
            city="Chicago",
            state="IN",
            website_text_sample="An epic journey of medicine for patients.",
        )
    )
    assert "Epic" not in heur.detected_ehr_tech
    assert not any(d.field == "state" for d in heur.discrepancies)


def test_diag_batch2_regions_address_suite_domains_and_outbound_guard() -> None:
    """Verify state matching, FL ZIP suite parsing, .co.uk root, search unwrap, guard rules."""
    assert regions.state_matches_requested("US", "Maryland", ["MA"]) is False
    assert regions.state_matches_requested("US", "Minnesota", ["MI"]) is False
    assert regions.state_matches_requested("US", "New York", ["NE"]) is False
    assert regions.state_matches_requested("UK", "ENG", ["LDN"]) is True

    parsed_fl = entity_resolution.parse_address_parts("123 Main St, Miami, FL 33101, USA")
    assert parsed_fl.suite == ""

    assert onsite_scraper._root_domain("clinic.co.uk") == "clinic.co.uk"

    encoded = base64.urlsafe_b64encode(b"https://clinic.org/about").decode("ascii").rstrip("=")
    bing_escaped = f"https://www.bing.com/ck/a?!&amp;p=1&amp;u=a1{encoded}&amp;ntb=1"
    assert search_engines._unwrap_search_href(bing_escaped) == "https://clinic.org/about"
    ddg_escaped = "https://duckduckgo.com/l/?kh=1&amp;uddg=https%3A%2F%2Fclinic.org%2Fcontact"
    assert search_engines._unwrap_search_href(ddg_escaped) == "https://clinic.org/contact"

    assert outbound.is_safe_browser_request_url("https://clinic.com/#/book") is True

    outbound_guard.reset_all_guards()
    policy = outbound_guard.HostGuardPolicy(
        min_delay_ms=1,
        jitter_ms=0,
        max_retries=0,
        backoff_base_ms=1,
        circuit_failures=2,
        circuit_cooldown_sec=30,
    )
    outbound_guard.set_runtime_policy(policy)
    try:
        for _ in range(3):
            res = outbound_guard.run_sync_with_host_guard(
                "https://notfound.example.org/page",
                lambda: (404, None),
            )
            assert res == (404, None)
        report = {r["host"]: r for r in outbound_guard.get_host_health_report()}
        assert report["notfound.example.org"]["state"] == "healthy"

        outbound_guard.record_host_failure(
            "flaky.example.org",
            policy=policy,
            status_code=503,
            reason="upstream 503",
            trip_immediately=True,
        )
        outbound_guard.record_host_success("flaky.example.org", status_code=200)
        report_after = {r["host"]: r for r in outbound_guard.get_host_health_report()}
        assert report_after["flaky.example.org"]["state"] == "open"
    finally:
        outbound_guard.set_runtime_policy(None)
        outbound_guard.reset_all_guards()


def test_diag_batch3_exports_local_cache_job_runner_and_config(
    tmp_path, practice_engine, monkeypatch
) -> None:
    """Verify formula guard, empty Excel export, cache counts/pruning, NPI hint, explicit False."""
    assert exports._safe_cell("  +1+1") == "'  +1+1"

    with Session(practice_engine) as s:
        buf = exports.generate_leads_excel(s, practice_ids=[])
        wb = openpyxl.load_workbook(io.BytesIO(buf.getvalue()))
        assert wb["Leads Overview"].max_row == 1

        prac = Practice(
            practice_name="Hint Resolve Clinic",
            normalized_name="hint resolve clinic",
            first_discovered_at=datetime.now(UTC),
        )
        person = Person(
            first_name="Hint",
            last_name="Doctor",
            full_name="Hint Doctor",
            normalized_name="hint doctor",
        )
        s.add_all([prac, person])
        s.flush()
        prov = Provider(
            person_id=person.id,
            npi="1777666555",
            primary_specialty="Cardiology",
            first_discovered_at=datetime.now(UTC),
        )
        s.add(prov)
        s.flush()
        s.add(ProviderAffiliation(practice_id=prac.id, provider_id=prov.id, is_primary=True))
        s.commit()

        resolved = job_runner.resolve_subject_for_lead_hint(
            s, practice_name="Other Name", npi="1777666555"
        )
        assert resolved is not None and resolved.practice_id == prac.id

    cache_db = str(tmp_path / "batch3-cache.sqlite")
    written = local_cache.replace_saved_leads(
        cache_db,
        [
            {"id": "", "facility_name": "Skip Empty"},
            {"id": "dup-1", "facility_name": "First Copy"},
            {"id": "dup-1", "facility_name": "Second Copy"},
            {"id": "ok-2", "facility_name": "Valid Lead"},
        ],
    )
    assert written == 3
    saved = local_cache.list_saved_leads(cache_db)
    assert len(saved) == 2
    assert {row["id"] for row in saved} == {"dup-1", "ok-2"}

    # Verify search_history pruning caps rows to _MAX_HISTORY_ROWS
    monkeypatch.setattr(local_cache, "_MAX_HISTORY_ROWS", 3)
    for idx in range(5):
        local_cache.record_history(
            cache_db,
            cache_key=f"k-{idx}",
            query_summary=f"Query {idx}",
            country="US",
            state="IL",
            city="Chicago",
            postal_code=None,
            category="Cardiology",
            office_size="any",
            total_count=1,
            duplicates_removed=0,
            emails_found=0,
            source_mode="live",
            from_cache=False,
            revalidated=False,
            response_dict={"items": []},
        )
    assert len(local_cache.list_history(cache_db, limit=20)) == 3

    monkeypatch.setenv("STANDALONE_MODE", "true")
    cfg = Settings(_env_file=None, standalone_mode=False)
    assert cfg.standalone_mode is False


def test_scoring_calibration_minimum_uses_deduplicated_feedback(practice_engine) -> None:
    """Repeated same-subject feedback must not satisfy the calibration sample floor."""
    with Session(practice_engine) as session:
        practice = Practice(
            practice_name="Duplicate Feedback Clinic",
            normalized_name="duplicate feedback clinic",
            first_discovered_at=datetime.now(UTC),
        )
        session.add(practice)
        session.flush()
        subject = intelligence.get_or_create_practice_subject(session, practice.id)
        current = scoring_calibration.ensure_active_scoring_version(session)
        for _ in range(5):
            session.add(
                LeadFeedbackEvent(subject_id=subject.id, feedback_type="wrong_practice")
            )
        session.flush()

        calibrated = scoring_calibration.calibrate_scoring_weights(
            session, min_feedback_samples=5
        )
        assert calibrated.id == current.id
        assert calibrated.evaluation_metrics == {}


def test_audit_upgrade_domain_blocklist_and_weighted_scoring() -> None:
    """Block .gov/.edu/.ac.in, example.*, portals, airlines; score legit clinic >= 50."""
    for bad in (
        "https://ana.co.jp/en/jp/",
        "https://jeeadv.ac.in/",
        "https://www.fremont.gov/services",
        "https://example.org/clinic",
        "https://orthoinfo.aaos.org/en/",
        "https://orthoinfo.org/topic",
        "https://www.webmd.com/heart",
        "https://www.healthline.com/health/cardiology",
    ):
        blocked, _ = domain_matcher.is_blocklisted_domain(bad)
        assert blocked is True, f"Expected blocked: {bad}"
        sc = domain_matcher.score_website_match(
            bad, facility_name="Heart Center", phone="312-555-0199", city="Chicago"
        )
        assert sc.score == -100
        assert sc.status == "blocked"
        assert sc.allow_attach is False

    assert domain_matcher.is_blocklisted_email("info@fremont.gov") is True
    assert domain_matcher.is_blocklisted_email("test@example.org") is True
    assert domain_matcher.is_blocklisted_email("care@midwestheartclinic.com") is False

    good = domain_matcher.score_website_match(
        "https://midwestheartclinic.com",
        facility_name="Midwest Heart Clinic",
        phone="(312) 555-0199",
        city="Chicago",
        postal_code="60611",
        page_title="Midwest Heart Clinic - Cardiology Chicago",
        text_sample="Call our clinic at 312-555-0199 in Chicago, IL 60611 for appointments.",
        onsite_phones=["312-555-0199"],
    )
    assert good.status == "verified_match"
    assert good.allow_attach is True
    assert good.score >= 85

    low_conf = domain_matcher.score_website_match(
        "https://heartinfo-blog.net",
        facility_name="Midwest Heart Clinic",
        phone="(312) 555-0199",
        city="Chicago",
        page_title="Heart wellness articles",
        text_sample="General cardiology reading.",
    )
    assert low_conf.allow_attach is False

    # Search engine URL relevance must reject blocklisted hosts and loose 4-char prefix hits
    assert (
        search_engines._is_relevant_first_party_url("https://ana.co.jp", "Anand Heart Clinic")
        is False
    )
    assert (
        search_engines._is_relevant_first_party_url("https://jeeadv.ac.in", "Advanced Ortho")
        is False
    )
    assert (
        search_engines._is_relevant_first_party_url(
            "https://midwestheart.com", "Midwest Heart Clinic"
        )
        is True
    )


def test_audit_upgrade_openapi_dedupe_preview_crm_patch_and_webhook_ssrf(
    tmp_path, practice_engine
) -> None:
    """Verify /api/v1/openapi.json, duplicate preview, CRM fields, and SSRF webhook block."""
    _app, client, settings, _ = _make_dev_app_and_client(tmp_path, practice_engine)
    with client:
        spec_r = client.get("/api/v1/openapi.json")
        assert spec_r.status_code == 200
        spec = spec_r.json()
        assert "/api/v1/research/discover" in spec.get("paths", {})
        assert "/api/v1/research/webhook-export" in spec.get("paths", {})

        # Save one lead and patch CRM metadata without clobbering status
        save_r = client.put(
            "/api/v1/research/saved-leads",
            json={
                "items": [
                    {
                        "id": "crm_lead_1",
                        "name": "Lakeview Cardio",
                        "facility_name": "Lakeview Cardio",
                        "primary_phone": "312-555-0100",
                        "address": "100 Main St, Chicago, IL 60611",
                        "outreach_status": "contacted",
                    }
                ]
            },
        )
        assert save_r.status_code == 200
        patch_r = client.patch(
            "/api/v1/research/saved-leads/crm_lead_1",
            json={
                "crm_notes": "Ask for Dr. Patel after 2pm",
                "crm_tags": ["Warm"],
                "follow_up_date": "2026-12-30",
            },
        )
        assert patch_r.status_code == 200
        body = patch_r.json()
        assert body["outreach_status"] == "contacted"
        assert body["crm_tags"] == ["Warm"]
        assert body["follow_up_date"] == "2026-12-30"

        # Duplicate preview returns pairs without deleting items
        prev_r = client.post(
            "/api/v1/research/deduplicate/preview",
            json={
                "items": [
                    {
                        "id": "dup_a",
                        "facility_name": "Lakeview Cardiology",
                        "phone": "312-555-0100",
                        "address": "100 Main St, Chicago, IL 60611",
                        "city": "Chicago",
                        "state": "IL",
                    },
                    {
                        "id": "dup_b",
                        "facility_name": "Lakeview Cardiology",
                        "phone": "312-555-0100",
                        "address": "100 Main St, Chicago, IL 60611",
                        "city": "Chicago",
                        "state": "IL",
                        "npi": "1234567890",
                    },
                ]
            },
        )
        assert prev_r.status_code == 200
        assert prev_r.json()["duplicate_count"] == 1

        # Webhook SSRF guard must reject private/internal/HTTP destinations
        ssrf_r = client.post(
            "/api/v1/research/webhook-export",
            json={"webhook_url": "http://127.0.0.1:8000/secret", "leads": [{"id": "x"}]},
        )
        assert ssrf_r.status_code == 422

        ssrf_meta = client.post(
            "/api/v1/research/webhook-export",
            json={
                "webhook_url": "https://169.254.169.254/latest/meta-data/",
                "leads": [{"id": "x"}],
            },
        )
        assert ssrf_meta.status_code == 422


def test_audit_fixes_dedupe_crm_cache_naive_ts_and_ai_provider(
    tmp_path, practice_engine, monkeypatch
) -> None:
    """Regression checks for CRM merge preservation, cache resilience, and active_ai_model."""
    from app.services import dedupe as dedupe_svc
    from app.services import discovery as discovery_svc

    merged = dedupe_svc._merge_lead_dicts(
        {"id": "a", "facility_name": "Oak GI", "outreach_status": "new", "crm_tags": ["Warm"]},
        {
            "id": "b",
            "facility_name": "Oak GI",
            "outreach_status": "contacted",
            "crm_notes": "Spoke with Dr. Lee",
            "crm_tags": ["Warm", "High Value"],
            "follow_up_date": "2026-12-30",
        },
    )
    assert merged["outreach_status"] == "contacted"
    assert merged["crm_notes"] == "Spoke with Dr. Lee"
    assert merged["follow_up_date"] == "2026-12-30"
    assert merged["crm_tags"] == ["Warm", "High Value"]

    # Naive ISO timestamp must not raise TypeError in local_cache._is_expired
    assert local_cache._is_expired("2020-01-01T00:00:00") is True
    assert local_cache._is_expired("2099-01-01T00:00:00") is False

    # Truncated 0-byte SQLite cache file must re-initialize cleanly
    db_file = tmp_path / "truncated-cache.sqlite"
    local_cache.set_cached_onsite(str(db_file), "seed.org", {"ok": True}, ttl_hours=1)
    db_file.write_bytes(b"")
    assert local_cache.get_cached_onsite(str(db_file), "seed.org") is None

    # Explicit ai_provider='gemini' without a Gemini key must not report OpenAI as active
    settings = Settings(
        app_environment="development",
        standalone_mode=True,
        discovery_cache_path=str(tmp_path / "ai-status.sqlite"),
        gemini_api_key=None,
        openai_api_key="sk-test-openai-only",
    )
    secrets_vault.save_vault(
        settings,
        secrets_vault.VaultPayload(ai_provider="gemini", openai_api_key="sk-test-openai-only"),
    )
    status = discovery_svc.get_integrations_status(settings)
    assert status.active_ai_model == "Rule-based check"

    # Single-lead enrich must not wipe saved email/website on unreachable site rejection
    _app, client, _dev_settings, _ = _make_dev_app_and_client(tmp_path, practice_engine)

    async def _unreachable_onsite(url, **_kw):
        return onsite_scraper.OnsiteIntelligence(
            website_url=url, reachable=False, site_status="timeout"
        )

    async def _empty_profiles(**_kw):
        return PublicProfileMatches()

    monkeypatch.setattr("app.services.onsite_scraper.scrape_onsite_website", _unreachable_onsite)
    monkeypatch.setattr("app.services.search_engines.verify_public_profiles", _empty_profiles)
    with client:
        assert (
            client.put(
                "/api/v1/research/saved-leads",
                json={
                    "items": [
                        {
                            "id": "enrich_keep_1",
                            "name": "Riverbend Heart",
                            "facility_name": "Riverbend Heart",
                            "primary_phone": "312-555-0199",
                            "primary_email": "info@riverbendheart.org",
                            "email": "info@riverbendheart.org",
                            "emails": ["info@riverbendheart.org"],
                            "website_url": "https://unrelated-temp-redirect.org",
                        }
                    ]
                },
            ).status_code
            == 200
        )
        enr = client.post("/api/v1/research/saved-leads/enrich_keep_1/enrich")
        assert enr.status_code == 200, enr.text
        body = enr.json()
        assert body["website_url"] == "https://unrelated-temp-redirect.org"
        assert body["primary_email"] == "info@riverbendheart.org"
