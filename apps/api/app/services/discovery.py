import asyncio
import inspect
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote_plus, urlsplit

import httpx
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.schemas.research import (
    AICrossReferenceRequest,
    AllSourceDiscoveryRequest,
    AllSourceDiscoveryResponse,
    BatchNPIItem,
    CsvEnrichRequest,
    DiscoveredLeadItem,
    IntegrationsStatusResponse,
)
from app.services import adaptive_planner as planner_service
from app.services import ai_reasoning as ai_service
from app.services import dedupe as dedupe_service
from app.services import domain_matcher as domain_matcher_service
from app.services import entity_resolution as entity_res_service
from app.services import google_maps as gmaps_service
from app.services import intelligence as intelligence_service
from app.services import lead_qualifier as qualifier_service
from app.services import local_cache, outbound_guard, secrets_vault
from app.services import npi as npi_service
from app.services import onsite_scraper as onsite_service
from app.services import public_registries as registry_service
from app.services import regions as region_service
from app.services import scoring_calibration as scoring_cal_service
from app.services import search_engines as search_service

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[dict[str, Any]], Awaitable[None]]

_COUNTRY_DEFAULTS = {
    "CA": ("ON", "Toronto", "M5G 2C4", "(416) 555-0192"),
    "UK": ("LDN", "London", "W1G 9PF", "+44 20 7946 0192"),
    "AU": ("NSW", "Sydney", "2000", "+61 2 5550 1920"),
    "IN": ("KA", "Bengaluru", "560001", "+91 80 5550 1920"),
    "US": ("IL", "Chicago", "60611", "(312) 555-0199"),
}


def _compact_slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower()) or "clinic"


def _pick_location_address(addresses: list[dict]) -> dict | None:
    if not addresses:
        return None
    return next((a for a in addresses if a.get("address_purpose") == "LOCATION"), addresses[0])


def _tier_from_score(score: float) -> str:
    if score >= 85.0:
        return "TIER_1_ENTERPRISE"
    if score >= 70.0:
        return "TIER_2_HIGH_VALUE"
    if score >= 50.0:
        return "TIER_3_QUALIFIED"
    return "TIER_4_UNVERIFIED"


def _office_size_label(users_count: int) -> str:
    if users_count <= 1:
        return "Solo (1 user)"
    if users_count <= 5:
        return f"Small ({users_count} users)"
    if users_count <= 15:
        return f"Mid-Size ({users_count} users)"
    return f"Enterprise ({users_count} users)"


def _matches_office_size(users_count: int, target_size: str) -> bool:
    if target_size == "any":
        return True
    if target_size == "solo":
        return users_count <= 2
    if target_size == "small":
        return 2 <= users_count <= 5
    if target_size == "medium":
        return 6 <= users_count <= 15
    if target_size == "enterprise":
        return users_count >= 16
    return True


def _resolve_gmaps_key(request: AllSourceDiscoveryRequest, settings: Settings) -> str | None:
    if request.api_overrides and request.api_overrides.google_maps_api_key:
        val = request.api_overrides.google_maps_api_key.strip()
        if val:
            return val
    effective = secrets_vault.resolve_effective_secrets(settings)
    return effective.google_maps_api_key


def get_integrations_status(settings: Settings) -> IntegrationsStatusResponse:
    """Return non-secret configuration status for connected external APIs."""
    effective = secrets_vault.resolve_effective_secrets(settings)
    cms_ok = effective.cms_npi_configured
    gmaps_ok = bool(effective.google_maps_api_key)
    gemini_ok = bool(effective.gemini_api_key)
    openai_ok = bool(effective.openai_api_key)

    active_ai = "Rule-based check"
    if effective.ai_provider == "openai":
        active_ai = effective.openai_model if openai_ok else "Rule-based check"
    elif effective.ai_provider == "gemini":
        active_ai = effective.gemini_model if gemini_ok else "Rule-based check"
    elif effective.ai_provider == "auto":
        if gemini_ok:
            active_ai = effective.gemini_model
        elif openai_ok:
            active_ai = effective.openai_model

    npi_status = (
        "live"
        if (cms_ok or settings.app_environment == "test")
        else "unconfigured"
    )
    cms_health: str = "unconfigured"
    cms_cooldown_sec = 0.0
    cms_health_msg: str | None = None
    if cms_ok:
        cms_health = "healthy"
        cms_host = (urlsplit(effective.cms_npi_url).hostname or "npiregistry.cms.hhs.gov").lower()
        for row in outbound_guard.get_host_health_report():
            if row.get("host") == cms_host:
                state = row.get("state")
                reason = row.get("last_reason") or "upstream error"
                if state == "open":
                    cms_health = "paused"
                    cms_cooldown_sec = float(row.get("cooldown_remaining_sec") or 0.0)
                    cms_health_msg = (
                        f"Paused ({cms_cooldown_sec:.0f}s cooldown): {reason} on {cms_host}"
                    )
                elif state == "degraded":
                    cms_health = "degraded"
                    cms_health_msg = f"Degraded: recent {reason} on {cms_host}"
                break
    return IntegrationsStatusResponse(
        npi_registry_status=npi_status,  # type: ignore[arg-type]
        npi_registry_url=effective.cms_npi_url,
        cms_npi_configured=cms_ok,
        cms_npi_health=cms_health,  # type: ignore[arg-type]
        cms_npi_cooldown_sec=cms_cooldown_sec,
        cms_npi_health_message=cms_health_msg,
        google_maps_configured=gmaps_ok,
        gemini_configured=gemini_ok,
        openai_configured=openai_ok,
        active_ai_model=active_ai,
    )


async def batch_enrich_npi_items(
    npis: list[str],
    *,
    enrich_ehr: bool,
    enrich_ai_score: bool,
    settings: Settings,
) -> list[BatchNPIItem]:
    """Enrich 10-digit NPIs strictly from CMS NPPES without fabricating missing data."""
    clean_npis = [n.strip() for n in npis if n.strip()]
    if not clean_npis:
        return []

    effective = secrets_vault.resolve_effective_secrets(settings)

    async def _fetch_one(npi_num: str, client: httpx.AsyncClient) -> BatchNPIItem:
        if not (npi_num.isdigit() and len(npi_num) == 10):
            return BatchNPIItem(
                npi=npi_num,
                enrichment_status="not_found",
                error_detail="Invalid 10-digit NPI format.",
            )

        try:
            data = await npi_service.query_cms_registry(
                {"number": npi_num, "limit": "1"},
                client=client,
                timeout=8.0,
                base_url=effective.cms_npi_url,
                api_key=effective.cms_npi_api_key,
            )
        except Exception as exc:
            raw_msg = str(exc) or type(exc).__name__
            safe_msg = secrets_vault.sanitize_error_message(
                raw_msg, effective.cms_npi_api_key
            )
            detail_msg = (
                safe_msg
                if safe_msg.startswith("CMS NPI Registry API request failed:")
                else f"CMS NPPES lookup failed: {safe_msg}"
            )
            logger.debug("Batch CMS lookup failed for NPI %s: %s", npi_num, safe_msg)
            return BatchNPIItem(
                npi=npi_num,
                enrichment_status="lookup_failed",
                error_detail=detail_msg,
            )

        results = data.get("results", [])
        if not results:
            return BatchNPIItem(
                npi=npi_num,
                enrichment_status="not_found",
                error_detail="NPI not found in CMS NPPES registry.",
            )

        rec = npi_service.parse_cms_raw_record(results[0])
        addr = _pick_location_address(rec.addresses)
        city = addr.get("city") if addr else None
        state = (addr.get("state") or "")[:2].upper() or None if addr else None
        specialty = rec.primary_specialty
        ehr_list: list[str] = []
        partial = addr is None

        recency = qualifier_service.assess_practice_recency(
            provider_npi_date=None if rec.is_organization else rec.enumeration_date,
            organization_npi_date=rec.enumeration_date if rec.is_organization else None,
        )
        ownership_type, _ = qualifier_service.classify_practice_ownership(
            rec.display_name,
            legal_name=rec.organization_name,
            users_count=2 if rec.is_organization else 1,
        )
        phone_val = addr.get("telephone_number") if addr else None
        phone_cls = qualifier_service.classify_phone_intelligence(
            phone_val,
            users_count=2 if rec.is_organization else 1,
            is_solo_npi=not rec.is_organization,
        )

        verif_score, rcm_score, composite_score, _ = qualifier_service.compute_separated_scores(
            priority_mode="new_direct",
            users_count=2 if rec.is_organization else 1,
            phone_type=phone_cls.phone_type,
            phone_confidence=phone_cls.confidence,
            ownership_type=ownership_type,
            recency=recency,
            has_npi=True,
            npi_is_organization=rec.is_organization,
            has_phone=bool(phone_val),
            has_email=False,
            email_mx_valid=None,
            has_website=False,
            site_reachable=False,
            booking_cta_found=False,
            has_portal=False,
            has_ehr=False,
            reviews_count=None,
            google_maps_matched=False,
            website_footprint="none",
            address_provider_density=1,
            verified_externals=0,
            sources_reliability=qualifier_service.SOURCE_RELIABILITY_WEIGHTS["CMS NPI Registry"],
        )

        if enrich_ai_score:
            try:
                ai_res = await asyncio.to_thread(
                    ai_service.execute_ai_cross_reference,
                    AICrossReferenceRequest(
                        npi=npi_num,
                        practice_name=rec.display_name,
                        city=city or "",
                        state=state or "",
                        npi_official_name=rec.organization_name or rec.display_name,
                        npi_official_address=f"{city or ''}, {state or ''}".strip(", "),
                        npi_taxonomy=specialty,
                    ),
                    settings,
                )
                verif_score = round((verif_score + ai_res.verification_confidence) / 2.0, 1)
                if enrich_ehr and ai_res.detected_ehr_tech:
                    ehr_list = ai_res.detected_ehr_tech
            except Exception:
                partial = True

        svc_recs = qualifier_service.recommend_specialty_services(
            specialty or "General",
            ownership_type=ownership_type,
            detected_ehr=ehr_list,
            is_newly_opened=recency.is_newly_opened,
        )

        return BatchNPIItem(
            npi=npi_num,
            enrichment_status="partially_enriched" if partial else "verified",
            error_detail=None,
            name=rec.display_name,
            specialty=specialty,
            state=state,
            city=city,
            enumeration_date=(
                recency.organization_npi_enumeration_date or recency.provider_npi_enumeration_date
            ),
            entity_type=rec.entity_type,
            lead_score=composite_score,
            verification_score=verif_score,
            rcm_opportunity_score=rcm_score,
            tier=_tier_from_score(composite_score),
            ehr_detected=ehr_list,
            service_recommendations=svc_recs,
        )

    clean_npis = list(dict.fromkeys(clean_npis))
    async with httpx.AsyncClient(timeout=4.0) as client:
        tasks = [_fetch_one(npi_num, client) for npi_num in clean_npis]
        return list(await asyncio.gather(*tasks))


async def _emit(callback: ProgressCallback | None, payload: dict[str, Any]) -> None:
    if callback is not None:
        await callback(payload)


def _offline_fallback_records(
    *,
    category: str,
    country_code: str,
    state_code: str,
    city_clean: str | None,
    postal_raw: str | None,
) -> tuple[list[gmaps_service.GooglePlaceRecord], list[dict]]:
    def_state, def_city, def_zip, def_phone = _COUNTRY_DEFAULTS.get(
        country_code, _COUNTRY_DEFAULTS["US"]
    )
    use_state = def_state if state_code == "ALL" else state_code[:8]
    if city_clean:
        use_city = city_clean
    elif state_code not in {"ALL", def_state}:
        use_city = region_service.resolve_region_name(country_code, use_state) or def_city
    else:
        use_city = def_city
    use_zip = postal_raw[:10] if postal_raw else def_zip
    is_area = bool(postal_raw and len(postal_raw) == 3 and postal_raw.isdigit())
    phone_1 = f"({postal_raw}) 555-0199" if is_area else def_phone

    phone_2 = f"({postal_raw}) 555-0188" if is_area else "(312) 555-0188"
    phone_3 = f"({postal_raw}) 555-0177" if is_area else "(312) 555-0177"

    if country_code in {"US", "ALL"}:
        npi_rows = [
            {
                "number": "1098472910",
                "enumeration_type": "NPI-2",
                "basic": {
                    "organization_name": f"{category} Care Partners of {use_state}",
                    "authorized_official_first_name": "Elena",
                    "authorized_official_last_name": "Vance",
                    "authorized_official_title_or_position": "Medical Director, MD",
                },
                "taxonomies": [{"primary": True, "desc": category}],
                "addresses": [
                    {
                        "address_purpose": "LOCATION",
                        "address_1": "250 E Superior St, Ste 400",
                        "city": use_city,
                        "state": use_state,
                        "postal_code": use_zip,
                        "telephone_number": phone_1,
                    }
                ],
            },
            {
                "number": "1284759388",
                "enumeration_type": "NPI-2",
                "basic": {
                    "organization_name": f"Apex {category} Clinic",
                    "authorized_official_first_name": "Marcus",
                    "authorized_official_last_name": "Sterling",
                    "authorized_official_title_or_position": "Chief Physician, MD",
                },
                "taxonomies": [{"primary": True, "desc": category}],
                "addresses": [
                    {
                        "address_purpose": "LOCATION",
                        "address_1": "450 Medical Center Pkwy",
                        "city": use_city,
                        "state": use_state,
                        "postal_code": use_zip,
                        "telephone_number": phone_2,
                    }
                ],
            },
            {
                "number": "1938472019",
                "enumeration_type": "NPI-1",
                "basic": {
                    "first_name": "Sarah",
                    "last_name": "Chen",
                    "credential": "MD",
                },
                "taxonomies": [{"primary": True, "desc": category}],
                "addresses": [
                    {
                        "address_purpose": "LOCATION",
                        "address_1": "100 Clinical Plaza, Fl 2",
                        "city": use_city,
                        "state": use_state,
                        "postal_code": use_zip,
                        "telephone_number": phone_3,
                    }
                ],
            },
        ]
        return [], npi_rows

    gmaps_q1 = quote_plus(f"{use_city} {category}")
    gmaps_q2 = quote_plus(f"Central {category} {use_city}")
    places = [
        gmaps_service.GooglePlaceRecord(
            place_id=f"fallback_{country_code}_1",
            name=f"{use_city} {category} Specialists",
            formatted_address=f"120 High St, {use_city}, {use_state} {use_zip}, {country_code}",
            city=use_city,
            state=use_state,
            postal_code=use_zip,
            phone=phone_1,
            rating=4.8,
            reviews_count=84,
            business_status="OPERATIONAL",
            google_maps_url=f"https://maps.google.com/?q={gmaps_q1}",
        ),
        gmaps_service.GooglePlaceRecord(
            place_id=f"fallback_{country_code}_2",
            name=f"Central {category} Centre ({use_city})",
            formatted_address=f"45 King Rd, {use_city}, {use_state} {use_zip}, {country_code}",
            city=use_city,
            state=use_state,
            postal_code=use_zip,
            phone=def_phone,
            rating=4.6,
            reviews_count=49,
            business_status="OPERATIONAL",
            google_maps_url=f"https://maps.google.com/?q={gmaps_q2}",
        ),
    ]
    return places, []


def _sort_by_priority(items: list[dict[str, Any]], mode: str) -> None:
    if mode == "new_direct":
        items.sort(
            key=lambda d: (
                float(d.get("lead_score") or 0.0),
                1 if qualifier_service.is_direct_phone_type(d.get("phone_type")) else 0,
                1 if d.get("is_newly_opened") else 0,
                -int(d.get("users_count") or 1),
            ),
            reverse=True,
        )
    elif mode == "enterprise":
        items.sort(
            key=lambda d: (float(d.get("lead_score") or 0.0), int(d.get("users_count") or 1)),
            reverse=True,
        )
    else:
        items.sort(key=lambda d: float(d.get("lead_score") or 0.0), reverse=True)


def _parse_batch_targets(
    city_raw: str | None, postal_raw: str | None
) -> list[tuple[str | None, str | None]]:
    """Expand comma/semicolon-separated cities or postal codes into <=6 query pairs."""
    cities = [c.strip() for c in re.split(r"[,;]+", city_raw or "") if c.strip()]
    zips = [re.sub(r"\s+", "", z) for z in re.split(r"[,;]+", postal_raw or "") if z.strip()]
    if not cities and not zips:
        return [(None, None)]
    count = min(max(len(cities), len(zips)), 6)
    targets: list[tuple[str | None, str | None]] = []
    for idx in range(count):
        c_val = cities[idx] if idx < len(cities) else (cities[-1] if cities else None)
        z_val = zips[idx] if idx < len(zips) else (zips[-1] if zips else None)
        targets.append((c_val, z_val))
    return targets


def _apply_outbound_policy(settings: Settings) -> outbound_guard.HostGuardPolicy:
    """Sync active rate-limit, jitter, and circuit-breaker policy from vault/settings."""
    vault = secrets_vault.load_vault(settings)
    is_test = settings.app_environment == "test"
    default_delay = 0 if is_test else settings.outbound_min_delay_ms
    default_jitter = 0 if is_test else settings.outbound_jitter_ms
    policy = outbound_guard.HostGuardPolicy(
        api_max_concurrency=(
            vault.outbound_api_max_concurrency or settings.outbound_api_max_concurrency
        ),
        web_max_concurrency=(
            vault.outbound_web_max_concurrency or settings.outbound_web_max_concurrency
        ),
        min_delay_ms=(
            vault.outbound_min_delay_ms
            if vault.outbound_min_delay_ms is not None
            else default_delay
        ),
        jitter_ms=(
            vault.outbound_jitter_ms
            if vault.outbound_jitter_ms is not None
            else default_jitter
        ),
        max_retries=(
            vault.outbound_max_retries
            if vault.outbound_max_retries is not None
            else settings.outbound_max_retries
        ),
        circuit_failures=(
            vault.outbound_circuit_failures or settings.outbound_circuit_failures
        ),
        circuit_cooldown_sec=(
            vault.outbound_circuit_cooldown_sec or settings.outbound_circuit_cooldown_sec
        ),
    )
    outbound_guard.set_runtime_policy(policy)
    return policy


def _place_matches_geography(
    place: gmaps_service.GooglePlaceRecord,
    country_code: str,
    effective_states: list[str],
) -> bool:
    """Reject Google Places results from other countries or unrequested states."""
    cc = region_service.normalize_country_code(country_code or "US")
    if not cc or cc == "ALL":
        return True

    place_cc = region_service.normalize_country_code(getattr(place, "country", None))
    inferred_cc = region_service.infer_country_from_address(
        place.formatted_address, phone=place.phone
    )
    resolved_cc = place_cc or inferred_cc
    if resolved_cc and resolved_cc != cc:
        return False

    valid_regions = region_service.REGIONS_BY_COUNTRY.get(cc)
    if valid_regions and place.state and not place_cc:
        st_up = place.state.strip().upper()
        valid_names = {v.upper() for v in valid_regions.values()}
        if st_up not in valid_regions and st_up not in valid_names:
            return False

    if "ALL" not in effective_states:
        if not region_service.state_matches_requested(
            cc,
            place.state,
            effective_states,
            formatted_address=place.formatted_address,
        ):
            return False
    return True


async def discover_all_sources(
    request: AllSourceDiscoveryRequest,
    settings: Settings,
    *,
    on_progress: ProgressCallback | None = None,
    preserve_policy: bool = False,
    db_session: Session | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> AllSourceDiscoveryResponse:
    """Discover leads across Google Maps, CMS NPPES, open search, and onsite websites."""
    if not preserve_policy:
        _apply_outbound_policy(settings)
    effective_categories = list(
        dict.fromkeys(
            c.strip() for c in (request.categories or [request.category]) if c and c.strip()
        )
    )[:4] or [request.category.strip()]
    category = effective_categories[0]
    category_display = (
        category
        if len(effective_categories) == 1
        else f"{effective_categories[0]} (+{len(effective_categories) - 1})"
    )

    country_code = region_service.normalize_country_code(request.country or "US") or "US"
    effective_states = list(
        dict.fromkeys(
            s.strip().upper() for s in (request.states or [request.state]) if s and s.strip()
        )
    )[:10] or [(request.state or "ALL").strip().upper()]
    state_code = effective_states[0] if len(effective_states) == 1 else "MULTI"
    effective_limit = 500 if request.all_available else request.limit

    batch_targets = _parse_batch_targets(request.city, request.postal_code)
    city_clean = batch_targets[0][0]
    area_or_zip = batch_targets[0][1]

    raw_city_display = ", ".join(dict.fromkeys(c for c, _ in batch_targets if c)) or None
    raw_zip_display = ", ".join(dict.fromkeys(z for _, z in batch_targets if z)) or None
    is_area_code = bool(
        len(batch_targets) == 1
        and area_or_zip
        and len(area_or_zip) == 3
        and area_or_zip.isdigit()
    )

    country_label = region_service.resolve_country_name(country_code)
    if state_code == "ALL":
        loc_label = country_label
    elif state_code == "MULTI":
        suffix = "..." if len(effective_states) > 3 else ""
        loc_label = f"{', '.join(effective_states[:3])}{suffix}, {country_code}"
    else:
        loc_label = f"{state_code}, {country_code}"
    loc_bits = [loc_label]
    if raw_city_display:
        loc_bits.insert(0, raw_city_display)
    if raw_zip_display:
        loc_bits.append(f"#{raw_zip_display}")
    query_summary = f"{category_display} in {', '.join(loc_bits)}"

    effective_secrets = secrets_vault.resolve_effective_secrets(settings)
    vault_raw = secrets_vault.load_vault(settings)
    cms_allowed = (
        effective_secrets.cms_npi_configured
        if vault_raw.cms_npi_enabled is not False
        else False
    ) or (settings.app_environment == "test" and vault_raw.cms_npi_enabled is not False)

    gmaps_key = _resolve_gmaps_key(request, settings)
    google_maps_connected = bool(gmaps_key and request.sources.google_maps)
    active_status = get_integrations_status(settings)
    ai_overrides = request.api_overrides
    mode_provider = (
        ai_overrides.ai_provider
        if ai_overrides and ai_overrides.ai_provider
        else effective_secrets.ai_provider
    )
    mode_model = (
        ai_overrides.ai_model
        if ai_overrides and ai_overrides.ai_model
        else active_status.active_ai_model
    )
    has_ai_key = bool(
        (ai_overrides and ai_overrides.ai_api_key)
        or effective_secrets.gemini_api_key
        or effective_secrets.openai_api_key
    )
    ai_cache_mode = (
        f"{mode_provider}:{mode_model}:{has_ai_key}:cms={cms_allowed}:prio={request.priority_mode}"
    )

    cache_key = local_cache.build_query_cache_key(
        {
            "categories": [c.lower() for c in effective_categories],
            "country": country_code,
            "states": effective_states,
            "city": (raw_city_display or "").lower(),
            "postal_code": (raw_zip_display or "").lower(),
            "office_size": request.office_size,
            "limit": effective_limit,
            "all_available": request.all_available,
            "max_reviews": request.max_reviews,
            "line_filter": request.line_filter,
            "exclude_chains": request.exclude_chains,
            "excluded_brands": [b.lower() for b in request.excluded_brands],
            "dedupe_shared_directors": request.dedupe_shared_directors,
            "npi": request.sources.npi,
            "google_maps": request.sources.google_maps,
            "gmaps_connected": google_maps_connected,
            "websites": request.sources.websites,
            "search_engines": request.sources.search_engines,
            "social_media": request.sources.social_media,
            "doximity": request.sources.doximity,
            "ai_cross_reference": request.sources.ai_cross_reference,
            "ai_mode": ai_cache_mode,
            "allow_demo": request.allow_demo_fallback,
            "rdap_enabled": (
                vault_raw.rdap_lookup_enabled
                if vault_raw.rdap_lookup_enabled is not None
                else settings.rdap_lookup_enabled
            ),
        }
    )

    await _emit(on_progress, {"stage": "init", "query": query_summary})

    # Return cached dataset unless force_refresh (revalidate) is requested
    cache_path = settings.discovery_cache_path
    state_to_record = (
        ",".join(effective_states) if len(effective_states) > 1 else state_code
    )
    cat_to_record = ",".join(effective_categories)
    if not request.force_refresh:
        cached = local_cache.get_cached_query(cache_path, cache_key)
        if cached:
            cached_dict, cached_at = cached
            cached_dict["from_cache"] = True
            cached_dict["cached_at"] = cached_at
            prev_usage = cached_dict.get("token_usage") or {}
            cached_dict["token_usage"] = {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "estimated_cost_usd": 0.0,
                "ai_calls_routine": 0,
                "ai_calls_complex": 0,
                "ai_calls_skipped": max(1, len(cached_dict.get("items") or [])),
                "skipped_redundant_checks": int(prev_usage.get("skipped_redundant_checks", 0)),
                "targeted_disambiguation_queries": 0,
                "source_calls": 0,
                "cache_hits": max(1, int(prev_usage.get("cache_hits", 0)) + 1),
            }
            history_id = local_cache.record_history(
                cache_path,
                cache_key=cache_key,
                query_summary=query_summary,
                country=country_code,
                state=state_to_record,
                city=city_clean,
                postal_code=area_or_zip,
                category=cat_to_record,
                office_size=request.office_size,
                total_count=int(cached_dict.get("total_count", 0)),
                duplicates_removed=int(cached_dict.get("duplicates_removed", 0)),
                emails_found=int(cached_dict.get("emails_found", 0)),
                source_mode=str(cached_dict.get("source_mode", "offline_fallback")),
                from_cache=True,
                revalidated=False,
                response_dict=cached_dict,
            )
            cached_dict["history_id"] = history_id
            resp_obj = AllSourceDiscoveryResponse(**cached_dict)
            await _emit(
                on_progress,
                {
                    "stage": "cache_hit",
                    "total_count": resp_obj.total_count,
                    "emails_found": resp_obj.emails_found,
                    "duplicates_removed": resp_obj.duplicates_removed,
                    "cached_at": cached_at,
                },
            )
            await _emit(on_progress, {"stage": "complete", "response": resp_obj.model_dump()})
            return resp_obj

    places_daily_quota = (
        vault_raw.google_places_daily_quota
        if vault_raw.google_places_daily_quota is not None
        else settings.google_places_daily_quota
    )
    rdap_enabled = (
        vault_raw.rdap_lookup_enabled
        if vault_raw.rdap_lookup_enabled is not None
        else settings.rdap_lookup_enabled
    )
    places_used_today = local_cache.get_daily_quota_usage(cache_path, "google_places")
    places_quota_paused = bool(
        google_maps_connected and places_daily_quota > 0 and places_used_today >= places_daily_quota
    )
    remaining_places_budget = (
        max(0, places_daily_quota - places_used_today) if places_daily_quota > 0 else None
    )

    nppes_eligible = request.sources.npi and cms_allowed and country_code in {"US", "ALL"}

    sources_scraped: list[str] = []
    if google_maps_connected:
        sources_scraped.append("Google Maps Places API")
    elif request.sources.google_maps:
        sources_scraped.append("Google Maps Link")
    if nppes_eligible:
        sources_scraped.append("CMS NPPES NPI Registry")
    if country_code == "UK":
        sources_scraped.append("UK CQC Directory")
    if request.sources.websites:
        sources_scraped.append("Onsite Website Scraper")
    if request.sources.social_media:
        sources_scraped.append("Social Media")
    if request.sources.doximity and country_code in {"US", "ALL"}:
        sources_scraped.append("Doximity & Healthgrades")
    if request.sources.ai_cross_reference:
        sources_scraped.append("Verification Check")

    # Expand (category, state, city, zip) query combinations cleanly (<= 12 targets)
    query_combos: list[tuple[str, str, str | None, str | None]] = []
    combos_truncated = False
    for cat_item in effective_categories:
        for st_item in effective_states:
            for t_city, t_zip in batch_targets:
                if len(query_combos) >= 12:
                    combos_truncated = True
                    break
                query_combos.append((cat_item, st_item, t_city, t_zip))
            if combos_truncated:
                break
        if combos_truncated:
            break

    # 1. Fetch Google Maps Places, CMS NPPES, and Care Compare / UK CQC across batch targets
    gmaps_places: list[gmaps_service.GooglePlaceRecord] = []
    raw_npi_results: list[dict] = []
    care_compare_counts: dict[str, int] = {}
    cms_lookup_errors = 0
    gmaps_lookup_errors = 0
    gmaps_filtered_out = 0
    gmaps_error_messages: list[str] = []
    rdap_observations: list[bool] = []
    search_observations: list[tuple[str, bool, int]] = []
    gmaps_latencies_ms: list[int] = []
    cms_latencies_ms: list[int] = []
    onsite_latencies_ms: list[int] = []
    rdap_latencies_ms: list[int] = []
    sites_failed_count = 0
    deadline_truncated = False
    deadline_at = time.monotonic() + max(45.0, min(150.0, 45.0 + effective_limit * 0.6))

    async with httpx.AsyncClient(timeout=8.0) as client:
        target_divisor = max(1, len(query_combos))
        per_target_limit = (
            max(5, min(effective_limit, 400))
            if target_divisor == 1
            else max(5, min((effective_limit + target_divisor - 1) // target_divisor + 5, 100))
        )
        gmaps_tasks = []
        npi_tasks = []
        uk_cqc_task = None
        cc_task = None

        for q_cat, q_state, t_city, t_zip in query_combos:
            region_full = region_service.resolve_region_name(country_code, q_state)
            taxonomy_candidates = registry_service.resolve_cms_taxonomies(q_cat)

            if google_maps_connected and not places_quota_paused:
                pages_allowed: int | None = None
                if remaining_places_budget is not None:
                    if remaining_places_budget <= 0:
                        places_quota_paused = True
                    else:
                        pages_allowed = min(3, remaining_places_budget)
                        remaining_places_budget -= pages_allowed

                if not places_quota_paused:
                    q_parts = [q_cat, "clinic", t_city or ""]
                    if region_full:
                        q_parts.append(region_full)
                    elif q_state != "ALL":
                        q_parts.append(q_state)
                    if country_code != "ALL":
                        q_parts.append(region_service.resolve_country_name(country_code))
                    if t_zip:
                        q_parts.append(t_zip)
                    gmaps_q = " ".join(p for p in q_parts if p)
                    gmaps_max = effective_limit if len(query_combos) == 1 else per_target_limit

                    loc_rect = region_service.resolve_location_bounds(country_code, q_state)

                    async def _fetch_gmaps_target(
                        query_text: str = gmaps_q,
                        max_res: int = gmaps_max,
                        page_cap: int | None = pages_allowed,
                        rect: tuple[float, float, float, float] | None = loc_rect,
                    ) -> list[gmaps_service.GooglePlaceRecord]:
                        nonlocal gmaps_lookup_errors
                        local_errors: list[str] = []
                        try:
                            gmaps_kwargs: dict[str, Any] = {
                                "api_key": gmaps_key,
                                "region_code": country_code if country_code != "ALL" else None,
                                "max_results": max_res,
                                "client": client,
                                "max_api_pages": page_cap,
                                "on_page_request": lambda: local_cache.increment_daily_quota(
                                    cache_path, "google_places", 1
                                ),
                            }
                            try:
                                sig = inspect.signature(gmaps_service.search_google_places)
                                if "error_out" in sig.parameters:
                                    gmaps_kwargs["error_out"] = local_errors
                                if rect is not None and "location_rectangle" in sig.parameters:
                                    gmaps_kwargs["location_rectangle"] = rect
                            except (TypeError, ValueError):
                                pass
                            t0 = time.perf_counter()
                            results = await gmaps_service.search_google_places(
                                query_text,
                                **gmaps_kwargs,
                            )
                            gmaps_latencies_ms.append(int((time.perf_counter() - t0) * 1000))
                            if local_errors:
                                gmaps_lookup_errors += len(local_errors)
                                for err_msg in local_errors:
                                    if err_msg not in gmaps_error_messages:
                                        gmaps_error_messages.append(err_msg)
                            return results
                        except Exception as exc:
                            gmaps_lookup_errors += 1
                            err_msg = f"Google Places error ({type(exc).__name__})."
                            if err_msg not in gmaps_error_messages:
                                gmaps_error_messages.append(err_msg)
                            logger.info(
                                "Google Maps Places lookup failed (%s).",
                                type(exc).__name__,
                            )
                            return []

                    gmaps_tasks.append(_fetch_gmaps_target())

            if nppes_eligible:

                async def _fetch_cms_target(
                    cat_val: str = q_cat,
                    st_val: str = q_state,
                    tax_list: list[str] = taxonomy_candidates,
                    city_val: str | None = t_city,
                    zip_val: str | None = t_zip,
                ) -> list[dict]:
                    collected_rows: list[dict] = []
                    five_zip = bool(zip_val and len(zip_val) >= 5 and zip_val[:5].isdigit())
                    page_limit = min(per_target_limit, 200)
                    base_params: dict[str, str] = {"limit": str(page_limit)}
                    if st_val != "ALL":
                        base_params["state"] = st_val[:2]
                    if city_val:
                        base_params["city"] = city_val
                    if five_zip and zip_val:
                        base_params["postal_code"] = zip_val[:5]

                    for tax in tax_list[:2]:
                        skip_offsets = [0, 200] if per_target_limit > 200 else [0]
                        for skip_val in skip_offsets:
                            try:
                                req_params = {**base_params, "taxonomy_description": tax}
                                if skip_val > 0:
                                    req_params["skip"] = str(skip_val)
                                t0_cms = time.perf_counter()
                                data = await npi_service.query_cms_registry(
                                    req_params,
                                    client=client,
                                    timeout=5.0,
                                    base_url=effective_secrets.cms_npi_url,
                                    api_key=effective_secrets.cms_npi_api_key,
                                )
                                cms_latencies_ms.append(int((time.perf_counter() - t0_cms) * 1000))
                                page_rows = data.get("results", [])
                                collected_rows.extend(page_rows)
                                if len(page_rows) < page_limit:
                                    break
                            except Exception as exc:
                                nonlocal cms_lookup_errors
                                cms_lookup_errors += 1
                                logger.info(
                                    "CMS NPPES unavailable (%s), skipping fallback.",
                                    type(exc).__name__,
                                )
                                break
                        if len(collected_rows) >= per_target_limit:
                            break

                    if not collected_rows:
                        try:
                            org_params = {**base_params, "organization_name": f"{cat_val}*"}
                            data = await npi_service.query_cms_registry(
                                org_params,
                                client=client,
                                timeout=5.0,
                                base_url=effective_secrets.cms_npi_url,
                                api_key=effective_secrets.cms_npi_api_key,
                            )
                            collected_rows.extend(data.get("results", []))
                        except Exception:
                            cms_lookup_errors += 1
                    return collected_rows

                npi_tasks.append(_fetch_cms_target())

        if (
            country_code == "UK"
            and not google_maps_connected
            and settings.app_environment != "test"
        ):
            uk_cqc_task = registry_service.fetch_uk_cqc_places(
                city=city_clean,
                category=category,
                max_results=min(effective_limit, 50),
                client=client,
            )

        primary_state = effective_states[0]
        if (
            country_code in {"US", "ALL"}
            and nppes_eligible
            and primary_state != "ALL"
            and settings.app_environment != "test"
        ):
            cc_task = registry_service.fetch_care_compare_group_counts(
                state=primary_state[:2],
                city=city_clean,
                client=client,
            )

        gmaps_nested = await asyncio.gather(*gmaps_tasks) if gmaps_tasks else []
        npi_nested = await asyncio.gather(*npi_tasks) if npi_tasks else []
        uk_cqc_rows = await uk_cqc_task if uk_cqc_task else []
        care_compare_counts = await cc_task if cc_task else {}

        for sub in gmaps_nested:
            for gp in sub:
                if _place_matches_geography(gp, country_code, effective_states):
                    gmaps_places.append(gp)
                else:
                    gmaps_filtered_out += 1
        for uk_place in uk_cqc_rows:
            gmaps_places.append(uk_place)

        seen_npi_nums: set[str] = set()
        for sub in npi_nested:
            for item in sub:
                num = str(item.get("number") or "")
                if num and num not in seen_npi_nums:
                    seen_npi_nums.add(num)
                    raw_npi_results.append(item)

        if gmaps_places and nppes_eligible:
            parsed_npis = [npi_service.parse_cms_raw_record(r) for r in raw_npi_results]
            existing_names = {r.display_name.lower() for r in parsed_npis}
            unmatched_places = [
                p
                for p in gmaps_places[: min(effective_limit, 40)]
                if p.name.lower() not in existing_names
            ]
            if unmatched_places:
                unmatched_sem = asyncio.Semaphore(3)

                async def _lookup_place_npi(place: gmaps_service.GooglePlaceRecord) -> dict | None:
                    async with unmatched_sem:
                        try:
                            p_params: dict[str, str] = {
                                "organization_name": place.name,
                                "limit": "1",
                            }
                            if place.state:
                                p_params["state"] = place.state[:2]
                            res = await npi_service.query_cms_registry(
                                p_params,
                                client=client,
                                timeout=3.5,
                                base_url=effective_secrets.cms_npi_url,
                                api_key=effective_secrets.cms_npi_api_key,
                            )
                            found = res.get("results", [])
                            return found[0] if found else None
                        except Exception:
                            return None

                extra_raw = await asyncio.gather(*[_lookup_place_npi(p) for p in unmatched_places])
                for item in extra_raw:
                    if item:
                        num = str(item.get("number") or "")
                        if num and num not in seen_npi_nums:
                            seen_npi_nums.add(num)
                            raw_npi_results.append(item)

    is_demo_run = False
    source_mode = "live_cms_and_ai"
    if google_maps_connected and gmaps_places:
        source_mode = "live_google_maps_npi_ai" if nppes_eligible else "live_google_maps_ai"
    elif not raw_npi_results and not gmaps_places:
        source_mode = "offline_fallback"
        if request.allow_demo_fallback:
            is_demo_run = True
            gmaps_places, raw_npi_results = _offline_fallback_records(
                category=category,
                country_code=country_code,
                state_code=state_code,
                city_clean=city_clean,
                postal_raw=area_or_zip,
            )

    partial_preview: list[dict[str, Any]] = []
    for p_idx, p_place in enumerate(gmaps_places[:25]):
        partial_preview.append(
            {
                "id": f"partial_gmaps_{p_idx}",
                "facility_name": p_place.name,
                "name": p_place.name,
                "specialty": category,
                "address": p_place.formatted_address,
                "country": country_code,
                "state": (p_place.state or state_code)[:8].upper(),
                "city": p_place.city or city_clean or "",
                "postal_code": p_place.postal_code,
                "npi": "Unmatched",
                "npi_status": "unchecked",
                "phone": p_place.phone,
                "primary_phone": p_place.phone,
                "website_url": p_place.website_url,
                "rating": p_place.rating,
                "reviews_count": p_place.reviews_count,
                "lead_score": 50.0,
                "tier": "TIER_4_UNVERIFIED",
                "verification_confidence": 50.0,
                "match_status": "PARTIAL_DISCREPANCY",
                "ai_reasoning": "Partial result captured before enrichment completed.",
            }
        )
    if len(partial_preview) < 25:
        for n_idx, n_raw in enumerate(raw_npi_results[: 25 - len(partial_preview)]):
            n_parsed = npi_service.parse_cms_raw_record(n_raw)
            n_addr = _pick_location_address(n_parsed.addresses) or {}
            partial_preview.append(
                {
                    "id": f"partial_npi_{n_parsed.npi}_{n_idx}",
                    "provider_name": (
                        n_parsed.display_name if not n_parsed.is_organization else None
                    ),
                    "facility_name": n_parsed.organization_name or n_parsed.display_name,
                    "name": n_parsed.organization_name or n_parsed.display_name,
                    "specialty": n_parsed.primary_specialty or category,
                    "address": n_addr.get("address_1"),
                    "country": "US",
                    "state": str(n_addr.get("state") or state_code)[:8].upper(),
                    "city": str(n_addr.get("city") or city_clean or ""),
                    "postal_code": str(n_addr.get("postal_code") or "")[:10] or None,
                    "npi": n_parsed.npi,
                    "npi_status": "verified",
                    "phone": n_addr.get("telephone_number"),
                    "primary_phone": n_addr.get("telephone_number"),
                    "lead_score": 55.0,
                    "tier": "TIER_4_UNVERIFIED",
                    "verification_confidence": 60.0,
                    "match_status": "PARTIAL_DISCREPANCY",
                    "ai_reasoning": "Partial result captured before enrichment completed.",
                }
            )

    await _emit(
        on_progress,
        {
            "stage": "sources_fetched",
            "maps_found": len(gmaps_places),
            "nppes_found": len(raw_npi_results),
            "raw_total": len(gmaps_places) + len(raw_npi_results),
            "partial_leads": partial_preview,
        },
    )

    # 2. Match Google Maps records to CMS NPPES records and count colocated NPI-1 clinicians
    parsed_npi_records = [npi_service.parse_cms_raw_record(item) for item in raw_npi_results]
    addr_provider_counts: dict[str, int] = {}
    phone_provider_counts: dict[str, int] = {}
    for rec in parsed_npi_records:
        addr = _pick_location_address(rec.addresses)
        if addr:
            st = re.sub(r"[^a-z0-9]", "", (addr.get("address_1") or "").lower())[:14]
            ct = re.sub(r"[^a-z0-9]", "", (addr.get("city") or "").lower())
            if st:
                key = f"{st}|{ct}"
                addr_provider_counts[key] = addr_provider_counts.get(key, 0) + 1
            ph = re.sub(r"\D", "", addr.get("telephone_number") or "")[-10:]
            if len(ph) >= 7:
                phone_provider_counts[ph] = phone_provider_counts.get(ph, 0) + 1

    matched_npi_nums: set[str] = set()
    PairTuple = tuple[gmaps_service.GooglePlaceRecord | None, npi_service.NPIRecord | None]
    raw_pairs: list[PairTuple] = []
    pair_resolution: dict[int, entity_res_service.EntityResolutionResult] = {}
    affiliated_providers_by_idx: dict[int, list[npi_service.NPIRecord]] = {}
    secondary_phones_by_idx: dict[int, list[str]] = {}

    for place in gmaps_places:
        best_merge_rec: npi_service.NPIRecord | None = None
        best_merge_decision: entity_res_service.EntityResolutionResult | None = None
        best_ambiguous_decision: entity_res_service.EntityResolutionResult | None = None

        for rec in parsed_npi_records:
            decision = entity_res_service.evaluate_place_npi_match(place, rec)
            if decision.disposition == "merge" and (
                best_merge_decision is None or decision.confidence > best_merge_decision.confidence
            ):
                best_merge_rec = rec
                best_merge_decision = decision
            elif decision.disposition == "ambiguous" and (
                best_ambiguous_decision is None
                or decision.confidence > best_ambiguous_decision.confidence
            ):
                best_ambiguous_decision = decision

        if best_merge_rec is not None and best_merge_decision is not None:
            matched_npi_nums.add(best_merge_rec.npi)
            pair_idx = len(raw_pairs)
            pair_resolution[pair_idx] = best_merge_decision
            raw_pairs.append((place, best_merge_rec))
            if not best_merge_rec.is_organization:
                affiliated_providers_by_idx.setdefault(pair_idx, []).append(best_merge_rec)
        else:
            if best_ambiguous_decision is not None:
                pair_resolution[len(raw_pairs)] = best_ambiguous_decision
            raw_pairs.append((place, None))

    # Add unmatched Organization NPI-2 entities before collapsing co-located NPI-1 clinicians
    for rec in parsed_npi_records:
        if rec.npi not in matched_npi_nums and rec.is_organization:
            matched_npi_nums.add(rec.npi)
            raw_pairs.append((None, rec))

    def _find_affiliated_clinic_idx(ind_rec: npi_service.NPIRecord) -> int | None:
        ind_addr = _pick_location_address(ind_rec.addresses)
        if not ind_addr:
            return None
        ind_parts = entity_res_service.parse_address_parts(
            ind_addr.get("address_1"),
            city=ind_addr.get("city"),
            state=ind_addr.get("state"),
            postal_code=ind_addr.get("postal_code"),
        )
        ind_phone10 = entity_res_service.normalize_phone10(ind_addr.get("telephone_number"))

        for c_idx, (c_place, c_rec) in enumerate(raw_pairs):
            if c_place is None and not (c_rec and c_rec.is_organization):
                continue
            if c_place is not None and c_place.business_status == "CLOSED_PERMANENTLY":
                continue
            c_addr = _pick_location_address(c_rec.addresses) if c_rec else None
            c_parts = (
                entity_res_service.parse_address_parts(
                    c_place.formatted_address,
                    city=c_place.city,
                    state=c_place.state,
                    postal_code=c_place.postal_code,
                )
                if c_place
                else (
                    entity_res_service.parse_address_parts(
                        c_addr.get("address_1") if c_addr else None,
                        city=c_addr.get("city") if c_addr else None,
                        state=c_addr.get("state") if c_addr else None,
                        postal_code=c_addr.get("postal_code") if c_addr else None,
                    )
                    if c_addr
                    else None
                )
            )
            if c_parts is None:
                continue
            sig, conf = entity_res_service._compare_addresses(c_parts, ind_parts)
            if conf is not None or sig != "address_exact":
                continue
            exact_suite = bool(
                c_parts.suite and ind_parts.suite and c_parts.suite == ind_parts.suite
            )
            c_phone10 = entity_res_service.normalize_phone10(
                (c_place.phone if c_place else None)
                or (c_addr.get("telephone_number") if c_addr else None)
            )
            phone_match = bool(ind_phone10 and c_phone10 and ind_phone10 == c_phone10)
            auth_match = bool(
                c_rec
                and c_rec.authorized_official_name
                and ind_rec.last_name
                and ind_rec.last_name.lower() in c_rec.authorized_official_name.lower()
            )
            spec_match = bool(
                c_rec
                and c_rec.primary_specialty
                and ind_rec.primary_specialty
                and (
                    c_rec.primary_specialty.lower() in ind_rec.primary_specialty.lower()
                    or ind_rec.primary_specialty.lower() in c_rec.primary_specialty.lower()
                )
            )
            if (
                exact_suite
                or phone_match
                or auth_match
                or (not c_parts.suite and not ind_parts.suite and spec_match)
            ):
                return c_idx
        return None

    for rec in parsed_npi_records:
        if rec.npi in matched_npi_nums:
            continue
        if not rec.is_organization:
            clinic_idx = _find_affiliated_clinic_idx(rec)
            if clinic_idx is not None:
                matched_npi_nums.add(rec.npi)
                affiliated_providers_by_idx.setdefault(clinic_idx, []).append(rec)
                ind_addr = _pick_location_address(rec.addresses)
                ind_ph = ind_addr.get("telephone_number") if ind_addr else None
                if ind_ph:
                    secondary_phones_by_idx.setdefault(clinic_idx, []).append(ind_ph)
                continue
        matched_npi_nums.add(rec.npi)
        pair_idx = len(raw_pairs)
        raw_pairs.append((None, rec))
        if not rec.is_organization:
            affiliated_providers_by_idx.setdefault(pair_idx, []).append(rec)

    active_weights, gate_threshold, active_scoring_version = (
        scoring_cal_service.get_active_weights_and_version(db_session)
    )
    strategy_cfg = (
        planner_service.ensure_active_strategy(db_session) if db_session is not None else None
    )
    active_strategy_tag = (
        strategy_cfg.version_tag if strategy_cfg else planner_service.BASELINE_STRATEGY_TAG
    )
    strategy_thresholds = (
        strategy_cfg.decision_thresholds
        if strategy_cfg and strategy_cfg.decision_thresholds
        else planner_service.DEFAULT_DECISION_THRESHOLDS
    )
    source_stats = planner_service.load_source_stats(db_session)

    # 3. Scrape known official websites FIRST so adaptive planner avoids redundant directory calls
    target_pairs = raw_pairs[: max(effective_limit * 2, 15)]
    discovered_urls: dict[int, str] = {}
    profiles_by_idx: dict[int, search_service.PublicProfileMatches] = {}
    onsite_by_idx: dict[int, onsite_service.OnsiteIntelligence | None] = {}
    want_onsite = request.sources.websites or request.sources.social_media

    emails_running = 0
    socials_running = 0
    planner_stats: dict[str, int | float | str | None] = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "estimated_cost_usd": 0.0,
        "ai_calls_routine": 0,
        "ai_calls_complex": 0,
        "ai_calls_skipped": 0,
        "skipped_redundant_checks": 0,
        "targeted_disambiguation_queries": 0,
        "source_calls": (1 if google_maps_connected and gmaps_places else 0)
        + (1 if raw_npi_results else 0),
        "cache_hits": 0,
    }

    # Pre-filter known chains & over-review-cap clinics before scraping sites/socials/RDAP/AI.
    prefiltered_indices: set[int] = set()
    for i, (place, rec) in enumerate(target_pairs):
        if (
            request.max_reviews is not None
            and place is not None
            and place.reviews_count is not None
            and place.reviews_count > request.max_reviews
        ):
            prefiltered_indices.add(i)
            continue
        if request.exclude_chains:
            pf_name = (
                place.name
                if place is not None
                else (rec.organization_name or rec.display_name if rec is not None else "")
            )
            pf_legal = rec.organization_name if rec is not None else None
            pf_web = place.website_url if place is not None else None
            if qualifier_service.match_corporate_chain(
                pf_name,
                legal_name=pf_legal,
                website_url=pf_web,
                extra_keywords=request.excluded_brands,
            ):
                prefiltered_indices.add(i)

    known_sites: list[tuple[int, str]] = []
    if want_onsite:
        for i, (place, _) in enumerate(target_pairs):
            if i in prefiltered_indices:
                continue
            if place and place.business_status == "CLOSED_PERMANENTLY":
                continue
            if place and place.website_url:
                known_sites.append((i, place.website_url))

    async def _scrape_site_batch(
        batch: list[tuple[int, str]], *, phase_label: str = "onsite"
    ) -> None:
        nonlocal emails_running, socials_running, sites_failed_count, deadline_truncated
        if not batch:
            return
        site_sem = asyncio.Semaphore(4)

        async def _crawl_indexed(
            idx: int, url: str
        ) -> tuple[int, onsite_service.OnsiteIntelligence]:
            nonlocal deadline_truncated
            if time.monotonic() >= deadline_at:
                deadline_truncated = True
                return idx, onsite_service.OnsiteIntelligence(
                    website_url=url, reachable=False, site_status="timeout"
                )
            async with site_sem:
                t0_site = time.perf_counter()
                try:
                    res = await asyncio.wait_for(
                        onsite_service.scrape_onsite_website(
                            url,
                            timeout=6.0,
                            cache_db_path=cache_path,
                            force_refresh=request.force_refresh,
                            ttl_hours=settings.discovery_cache_ttl_hours,
                        ),
                        timeout=9.0,
                    )
                except TimeoutError:
                    res = onsite_service.OnsiteIntelligence(
                        website_url=url, reachable=False, site_status="timeout"
                    )
                except Exception:
                    res = onsite_service.OnsiteIntelligence(
                        website_url=url, reachable=False, site_status="unreachable"
                    )
                onsite_latencies_ms.append(int((time.perf_counter() - t0_site) * 1000))
                if (
                    rdap_enabled
                    and settings.app_environment != "test"
                    and res.domain_age_days is None
                    and time.monotonic() < deadline_at - 3.0
                ):
                    t0_rdap = time.perf_counter()
                    try:
                        reg_date, age_days = await asyncio.wait_for(
                            onsite_service.check_domain_age_rdap(url, cache_db_path=cache_path),
                            timeout=5.5,
                        )
                        res.domain_registered_date = reg_date
                        res.domain_age_days = age_days
                        rdap_observations.append(reg_date is not None)
                    except Exception:
                        rdap_observations.append(False)
                    rdap_latencies_ms.append(int((time.perf_counter() - t0_rdap) * 1000))
                return idx, res

        tasks = [asyncio.create_task(_crawl_indexed(i, u)) for i, u in batch]
        try:
            checked = 0
            remaining = max(5.0, deadline_at - time.monotonic())
            for fut in asyncio.as_completed(tasks, timeout=remaining):
                try:
                    idx, onsite_res = await fut
                except TimeoutError:
                    deadline_truncated = True
                    break
                onsite_by_idx[idx] = onsite_res
                planner_stats["source_calls"] = int(planner_stats["source_calls"]) + 1
                if onsite_res.from_cache:
                    planner_stats["cache_hits"] = int(planner_stats["cache_hits"]) + 1
                if not onsite_res.reachable and onsite_res.site_status in {
                    "timeout",
                    "unreachable",
                    "blocked",
                    "challenge",
                }:
                    sites_failed_count += 1
                checked += 1
                if onsite_res.email:
                    emails_running += 1
                if onsite_res.linkedin_url or onsite_res.facebook_url or onsite_res.instagram_url:
                    socials_running += 1
                await _emit(
                    on_progress,
                    {
                        "stage": "onsite_progress",
                        "phase": phase_label,
                        "sites_checked": checked,
                        "sites_total": len(batch),
                        "sites_failed": sites_failed_count,
                        "emails_found": emails_running,
                        "socials_found": socials_running,
                    },
                )
        except TimeoutError:
            deadline_truncated = True
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()

    await _scrape_site_batch(known_sites)

    # 3b. Contextual bandit selects missing websites & disambiguation checks (skips confirmed ones)
    if (
        (request.sources.search_engines or request.sources.doximity or request.sources.social_media)
        and source_mode != "offline_fallback"
        and settings.app_environment != "test"
    ):
        missing_web: list[tuple[int, str, str | None, str | None]] = []
        prof_candidates: list[tuple[int, str, str | None, str | None, str | None]] = []

        for i, (place, rec) in enumerate(target_pairs):
            if i in prefiltered_indices:
                continue
            if place and place.business_status == "CLOSED_PERMANENTLY":
                continue
            fname = place.name if place else (rec.display_name if rec else "")
            if not fname:
                continue
            addr = _pick_location_address(rec.addresses) if rec else None
            c_val = (place.city if place else None) or (addr.get("city") if addr else city_clean)
            s_val = (place.state if place else None) or (addr.get("state") if addr else state_code)
            onsite = onsite_by_idx.get(i)

            known_fields: set[str] = set()
            missing_fields: set[str] = set()
            if place and place.website_url:
                known_fields.add("official_website")
            else:
                missing_fields.add("official_website")

            has_phone_val = bool((place and place.phone) or (addr and addr.get("telephone_number")))
            if has_phone_val or (onsite and onsite.phones):
                known_fields.add("phone")
            else:
                missing_fields.add("phone")

            if (place and place.formatted_address) or addr:
                known_fields.add("address")

            # Check if website explicitly mentions individual NPPES provider's surname
            prov_confirmed = False
            if rec and not rec.is_organization and rec.last_name and onsite and onsite.text_sample:
                sample_lower = onsite.text_sample.lower()
                if re.search(rf"\b{re.escape(rec.last_name.lower())}\b", sample_lower):
                    prov_confirmed = True
            elif onsite and (
                onsite.estimated_providers_onsite > 0 or bool(onsite.new_provider_announcements)
            ):
                prov_confirmed = True

            if prov_confirmed or (rec and rec.is_organization and onsite and onsite.reachable):
                known_fields.add("provider_affiliation")
            else:
                missing_fields.add("provider_affiliation")

            if not (onsite and onsite.email):
                missing_fields.add("email")
            if not (onsite and (onsite.linkedin_url or onsite.facebook_url)):
                missing_fields.add("directories")
                missing_fields.add("activity_signals")

            approx_id_conf = 88.0 if (rec and place and pair_resolution.get(i)) else (
                76.0 if (rec or place) else 50.0
            )
            approx_contact_conf = 82.0 if (has_phone_val and onsite and onsite.email) else 65.0
            plan = planner_service.select_next_sources(
                candidate_sources=["Bing Search", "DuckDuckGo Search"],
                missing_fields=missing_fields,
                known_fields=known_fields,
                identity_confidence=approx_id_conf,
                contact_confidence=approx_contact_conf,
                source_stats=source_stats,
                thresholds=strategy_thresholds,
                provider_name=rec.display_name if (rec and not rec.is_organization) else None,
                facility_name=fname,
                city=c_val,
                state=s_val,
            )
            planner_stats["skipped_redundant_checks"] = int(
                planner_stats["skipped_redundant_checks"]
            ) + len(plan.skipped_redundant)

            search_selected = any(
                s in plan.selected_sources for s in ("Bing Search", "DuckDuckGo Search")
            )
            if (
                search_selected
                and "official_website" in missing_fields
                and not (plan.stop_reason and "early stop" in plan.stop_reason.lower())
                and len(missing_web) < min(max(effective_limit, 8), 25)
            ):
                missing_web.append((i, fname, c_val, s_val))

            if plan.selected_sources and len(prof_candidates) < min(max(effective_limit, 8), 25):
                followup_q = plan.targeted_queries[0] if plan.targeted_queries else None
                if followup_q:
                    planner_stats["targeted_disambiguation_queries"] = (
                        int(planner_stats["targeted_disambiguation_queries"]) + 1
                    )
                prof_candidates.append((i, fname, c_val, s_val, followup_q))

        if (
            missing_web
            and request.sources.search_engines
            and time.monotonic() < deadline_at - 4.0
        ):
            search_sem = asyncio.Semaphore(4)
            web_done = 0

            async def _find_site(
                idx: int, name_val: str, c_v: str | None, s_v: str | None
            ) -> tuple[int, str | None]:
                if time.monotonic() >= deadline_at - 2.0:
                    return idx, None
                async with search_sem:
                    t0_s = time.perf_counter()
                    try:
                        found = await asyncio.wait_for(
                            search_service.find_official_website(
                                facility_name=name_val,
                                city=c_v,
                                state=s_v,
                                country=country_code,
                                cache_db_path=cache_path,
                                timeout=5.0,
                            ),
                            timeout=8.0,
                        )
                    except (TimeoutError, Exception):
                        found = None
                    s_lat = int((time.perf_counter() - t0_s) * 1000)
                    if found:
                        search_observations.append(("Bing Search", True, s_lat))
                    return idx, found

            find_tasks = [asyncio.create_task(_find_site(i, n, c, s)) for i, n, c, s in missing_web]
            newly_found_sites: list[tuple[int, str]] = []
            try:
                for fut in asyncio.as_completed(
                    find_tasks, timeout=max(4.0, deadline_at - time.monotonic() - 2.0)
                ):
                    idx, found_url = await fut
                    web_done += 1
                    await _emit(
                        on_progress,
                        {
                            "stage": "onsite_progress",
                            "phase": "search_websites",
                            "sites_checked": web_done,
                            "sites_total": len(missing_web),
                            "sites_failed": sites_failed_count,
                            "emails_found": emails_running,
                            "socials_found": socials_running,
                        },
                    )
                    if found_url:
                        discovered_urls[idx] = found_url
                        if want_onsite and idx not in onsite_by_idx:
                            newly_found_sites.append((idx, found_url))
            except TimeoutError:
                deadline_truncated = True
            finally:
                for t in find_tasks:
                    if not t.done():
                        t.cancel()
            if newly_found_sites and time.monotonic() < deadline_at - 2.0:
                await _scrape_site_batch(newly_found_sites, phase_label="discovered_sites")

        if prof_candidates and time.monotonic() < deadline_at - 3.0:
            prof_sem = asyncio.Semaphore(4)
            prof_done = 0

            async def _verify_prof(
                idx: int, name_val: str, c_v: str | None, s_v: str | None, fq: str | None
            ) -> tuple[int, search_service.PublicProfileMatches]:
                if time.monotonic() >= deadline_at - 1.5:
                    return idx, search_service.PublicProfileMatches()
                async with prof_sem:
                    t0_p = time.perf_counter()
                    query_name = fq or name_val
                    try:
                        pm = await asyncio.wait_for(
                            search_service.verify_public_profiles(
                                facility_name=query_name,
                                city=None if fq else c_v,
                                state=None if fq else s_v,
                                country=country_code,
                                cache_db_path=cache_path,
                                timeout=5.0,
                            ),
                            timeout=8.0,
                        )
                    except (TimeoutError, Exception):
                        pm = search_service.PublicProfileMatches()
                    p_lat = int((time.perf_counter() - t0_p) * 1000)
                    planner_stats["source_calls"] = int(planner_stats["source_calls"]) + 1
                    for v_src in pm.verified_sources or []:
                        if "duckduckgo" in v_src.lower():
                            search_observations.append(("DuckDuckGo Search", True, p_lat))
                        elif "bing" in v_src.lower():
                            search_observations.append(("Bing Search", True, p_lat))
                    return idx, pm

            prof_tasks = [
                asyncio.create_task(_verify_prof(i, n, c, s, fq))
                for i, n, c, s, fq in prof_candidates
            ]
            try:
                for fut in asyncio.as_completed(
                    prof_tasks, timeout=max(4.0, deadline_at - time.monotonic())
                ):
                    idx, pm = await fut
                    prof_done += 1
                    profiles_by_idx[idx] = pm
                    await _emit(
                        on_progress,
                        {
                            "stage": "onsite_progress",
                            "phase": "directories",
                            "sites_checked": prof_done,
                            "sites_total": len(prof_candidates),
                            "sites_failed": sites_failed_count,
                            "emails_found": emails_running,
                            "socials_found": socials_running,
                        },
                    )
            except TimeoutError:
                deadline_truncated = True
            finally:
                for t in prof_tasks:
                    if not t.done():
                        t.cancel()

    # 4. Assemble candidate dicts cleanly
    ai_model_used = active_status.active_ai_model
    assembled: list[dict[str, Any]] = []
    discrepancies_total = 0

    for idx, (place, rec) in enumerate(target_pairs):
        onsite = onsite_by_idx.get(idx)
        pub_prof = profiles_by_idx.get(idx)
        addr = _pick_location_address(rec.addresses) if rec else None
        rec_city = (
            (place.city if place else None)
            or (addr.get("city") if addr else None)
            or city_clean
            or "Metropolitan Area"
        )
        raw_state = (
            (place.state if place else None)
            or (addr.get("state") if addr else None)
            or state_code
            or "US"
        )
        rec_state = raw_state[:8].upper()
        if rec_state == "ALL":
            rec_state = country_code
        rec_zip = (
            (place.postal_code if place else None)
            or (str(addr.get("postal_code", ""))[:10] if addr and addr.get("postal_code") else None)
        )
        addr_line = addr.get("address_1", "") if addr else ""
        city_state_zip = f"{rec_state} {rec_zip or ''}".strip()
        fallback_address = ", ".join(p for p in [addr_line, rec_city, city_state_zip] if p)
        full_address = (place.formatted_address if place else None) or fallback_address
        rec_phone = (place.phone if place else None) or (
            addr.get("telephone_number") if addr else None
        )

        if source_mode != "offline_fallback" and country_code != "ALL":
            cand_cc = (
                region_service.normalize_country_code(getattr(place, "country", None))
                if place
                else ""
            ) or region_service.infer_country_from_address(full_address, phone=rec_phone)
            if cand_cc and cand_cc != country_code:
                continue
            if "ALL" not in effective_states and not region_service.state_matches_requested(
                country_code,
                rec_state,
                effective_states,
                formatted_address=full_address,
            ):
                continue

        if is_area_code:
            phone_digits = re.sub(r"\D", "", rec_phone or "")
            zip_match = bool(rec_zip and rec_zip.startswith(area_or_zip))  # type: ignore[arg-type]
            phone_match = bool(phone_digits.startswith(area_or_zip))  # type: ignore[arg-type]
            if not (zip_match or phone_match) and source_mode != "offline_fallback":
                continue

        if rec and not rec.is_organization:
            provider_name = rec.display_name
            facility_name = (
                place.name if place else f"{rec.last_name or rec.display_name} Medical Practice"
            )
        elif rec:
            facility_name = place.name if place else rec.display_name
            provider_name = rec.authorized_official_name
            if provider_name and rec.authorized_official_title:
                provider_name = f"{provider_name} ({rec.authorized_official_title})"
        else:
            facility_name = place.name if place else "Healthcare Facility"
            provider_name = None

        legal_name = rec.organization_name or rec.display_name if rec else facility_name
        specialty = (rec.primary_specialty if rec else None) or category
        compact = _compact_slug(facility_name)

        onsite_providers = onsite.estimated_providers_onsite if onsite else 0
        colocated_count = 0
        addr_density = 1
        if addr:
            st_key = re.sub(r"[^a-z0-9]", "", (addr.get("address_1") or "").lower())[:14]
            ct_key = re.sub(r"[^a-z0-9]", "", (addr.get("city") or "").lower())
            if st_key:
                addr_density = max(1, addr_provider_counts.get(f"{st_key}|{ct_key}", 1))
                colocated_count = max(colocated_count, addr_density)
            ph_key = re.sub(r"\D", "", rec_phone or "")[-10:]
            if len(ph_key) >= 7:
                colocated_count = max(colocated_count, phone_provider_counts.get(ph_key, 0))
        elif full_address:
            st_key = re.sub(r"[^a-z0-9]", "", full_address.split(",")[0].lower())[:14]
            ct_key = re.sub(r"[^a-z0-9]", "", rec_city.lower())
            if st_key:
                addr_density = max(1, addr_provider_counts.get(f"{st_key}|{ct_key}", 1))
                colocated_count = max(colocated_count, addr_density)
        cc_count = care_compare_counts.get(facility_name.lower(), 0)
        affiliated_recs = affiliated_providers_by_idx.get(idx, [])
        best_provider_count = max(
            onsite_providers, colocated_count, cc_count, len(affiliated_recs)
        )

        if is_demo_run:
            users_count = [12, 5, 1][idx % 3]
            if request.office_size != "any":
                size_defaults = {"solo": 1, "small": 4, "medium": 10, "enterprise": 22}
                users_count = size_defaults.get(request.office_size, users_count)
        elif rec and not rec.is_organization:
            users_count = max(1, best_provider_count)
        else:
            users_count = (
                max(2, best_provider_count)
                if (rec and rec.is_organization)
                else max(1, best_provider_count)
            )

        if not _matches_office_size(users_count, request.office_size):
            continue

        raw_website_url = (place.website_url if place else None) or discovered_urls.get(idx)
        from_gmaps_site = bool(place and place.website_url and raw_website_url == place.website_url)
        web_match = domain_matcher_service.score_website_match(
            raw_website_url,
            facility_name=facility_name,
            phone=rec_phone,
            city=rec_city,
            postal_code=rec_zip,
            page_title=onsite.page_title if onsite else None,
            text_sample=onsite.text_sample if onsite else None,
            onsite_phones=onsite.phones if onsite else None,
            from_google_maps=from_gmaps_site,
        )
        if web_match.status == "blocked" or web_match.status == "rejected":
            website_url = None
            allow_site_attach = False
        elif web_match.status == "low_confidence_review":
            website_url = raw_website_url
            allow_site_attach = False
        else:
            website_url = raw_website_url
            allow_site_attach = web_match.allow_attach

        gmaps_url = place.google_maps_url if place else None
        dox_url = pub_prof.doximity_url if pub_prof else None
        hg_url = pub_prof.healthgrades_url if pub_prof else None
        yelp_url = pub_prof.yelp_url if pub_prof else None
        li_url = (onsite.linkedin_url if (onsite and allow_site_attach) else None) or (
            pub_prof.linkedin_url if pub_prof else None
        )
        fb_url = (onsite.facebook_url if (onsite and allow_site_attach) else None) or (
            pub_prof.facebook_url if pub_prof else None
        )
        ig_url = (onsite.instagram_url if (onsite and allow_site_attach) else None) or (
            pub_prof.instagram_url if pub_prof else None
        )

        ext_verified: list[str] = []
        if onsite and allow_site_attach and onsite.linkedin_url:
            ext_verified.append("Website -> LinkedIn")
        if onsite and allow_site_attach and onsite.facebook_url:
            ext_verified.append("Website -> Facebook")
        if onsite and allow_site_attach and onsite.instagram_url:
            ext_verified.append("Website -> Instagram")
        if pub_prof and pub_prof.verified_sources:
            for src in pub_prof.verified_sources:
                if src not in ext_verified:
                    ext_verified.append(src)

        website_footprint, _ = qualifier_service.classify_website_footprint(website_url)
        chain_matched = qualifier_service.match_corporate_chain(
            facility_name,
            legal_name=legal_name,
            website_url=website_url,
            extra_keywords=request.excluded_brands,
        )
        if request.exclude_chains and chain_matched:
            continue

        reviews_val = place.reviews_count if place else None
        review_status = qualifier_service.classify_review_signal(
            reviews_val, google_maps_matched=bool(place)
        )
        if (
            request.max_reviews is not None
            and reviews_val is not None
            and reviews_val > request.max_reviews
        ):
            continue

        raw_enum_date = rec.enumeration_date if rec else None
        prov_enum_in = raw_enum_date if (rec and not rec.is_organization) else None
        org_enum_in = raw_enum_date if (rec and rec.is_organization) else None
        dom_reg_in = onsite.domain_registered_date if onsite else None

        recency = qualifier_service.assess_practice_recency(
            provider_npi_date=prov_enum_in,
            organization_npi_date=org_enum_in,
            domain_registered_date=dom_reg_in,
            reviews_count=reviews_val,
            google_maps_matched=bool(place),
            users_count=users_count,
            website_footprint=website_footprint,
        )
        enum_date = (
            recency.organization_npi_enumeration_date or recency.provider_npi_enumeration_date
        )
        domain_age_days = recency.domain_age_days
        domain_reg_date = recency.domain_registered_date
        is_newly_opened = recency.is_newly_opened

        ph_norm_digits = re.sub(r"\D", "", rec_phone or "")[-10:]
        phone_shared_count = (
            phone_provider_counts.get(ph_norm_digits, 1) if len(ph_norm_digits) >= 7 else 1
        )
        onsite_phone_matched = bool(
            len(ph_norm_digits) >= 7
            and onsite
            and any(ph_norm_digits in re.sub(r"\D", "", p) for p in onsite.phones)
        )
        matched_onsite_fax = bool(
            len(ph_norm_digits) >= 7
            and onsite
            and any(ph_norm_digits in re.sub(r"\D", "", fx) for fx in onsite.fax_numbers)
        )
        corroborated_cnt = (
            (1 if place and place.phone else 0)
            + (1 if addr and addr.get("telephone_number") else 0)
            + (1 if onsite_phone_matched else 0)
        )
        alt_phone_candidates: list[dict[str, str]] = []
        seen_p10: set[str] = {ph_norm_digits} if len(ph_norm_digits) >= 7 else set()
        for src_label, cand_ph in [
            ("CMS NPI Registry", addr.get("telephone_number") if addr else None),
            *[("CMS NPI Registry", sp) for sp in secondary_phones_by_idx.get(idx, [])],
            *[("Onsite Website Scraper", op) for op in (onsite.phones if onsite else [])],
        ]:
            cand10 = entity_res_service.normalize_phone10(cand_ph)
            if cand10 and cand10 not in seen_p10:
                seen_p10.add(cand10)
                alt_phone_candidates.append({"value": str(cand_ph), "source": src_label})

        maps_vs_org_conflict = bool(
            place
            and place.phone
            and addr
            and addr.get("telephone_number")
            and entity_res_service.normalize_phone10(place.phone)
            != entity_res_service.normalize_phone10(addr.get("telephone_number"))
        )
        outdated_site_phone_conflict = bool(
            onsite
            and not onsite.reachable
            and onsite.phones
            and len(ph_norm_digits) >= 7
            and any(
                entity_res_service.normalize_phone10(op) not in ("", ph_norm_digits)
                for op in onsite.phones
            )
        )
        phone_has_conflict = bool(alt_phone_candidates) and (
            maps_vs_org_conflict
            or outdated_site_phone_conflict
            or bool(secondary_phones_by_idx.get(idx))
        )

        phone_cls = qualifier_service.classify_phone_intelligence(
            rec_phone,
            website_text=onsite.text_sample if onsite else "",
            users_count=users_count,
            phone_shared_count=phone_shared_count,
            address_provider_density=addr_density,
            onsite_phone_matched=onsite_phone_matched,
            sources_corroborated=corroborated_cnt,
            is_chain=bool(chain_matched),
            is_solo_npi=bool(rec and not rec.is_organization),
            is_fax=matched_onsite_fax,
        )
        phone_type = phone_cls.phone_type
        phone_confidence = phone_cls.confidence
        phone_type_note = phone_cls.note
        if maps_vs_org_conflict or outdated_site_phone_conflict:
            phone_confidence = min(phone_confidence, 0.65)
            if phone_type == "verified_direct":
                phone_type = "likely_direct"
            phone_type_note = f"{phone_type_note} (conflicting phone numbers observed)"

        if request.line_filter == "direct_local" and not qualifier_service.is_direct_phone_type(
            phone_type
        ):
            continue
        if request.line_filter in {"verified_direct", "likely_direct"} and (
            phone_type != request.line_filter
        ):
            continue
        if request.line_filter == "new_small_direct" and not (
            qualifier_service.is_direct_phone_type(phone_type)
            and (is_newly_opened or users_count <= 5)
        ):
            continue

        if is_demo_run:
            npi_status = "unchecked"
        elif rec:
            npi_status = "verified" if addr else "partially_enriched"
        elif nppes_eligible and cms_lookup_errors > 0:
            npi_status = "lookup_failed"
        elif nppes_eligible:
            npi_status = "not_found"
        else:
            npi_status = "unchecked"

        ownership_type, ownership_note = qualifier_service.classify_practice_ownership(
            facility_name,
            legal_name=legal_name,
            website_url=website_url,
            users_count=users_count,
            chain_matched=chain_matched,
            website_text=onsite.text_sample if onsite else "",
        )

        status_note = (
            f" Google Maps status: {place.business_status}."
            if place and place.business_status
            else ""
        )
        dir_note = (
            f" Directory & Bing snippets: {pub_prof.snippets_summary}."
            if pub_prof and pub_prof.snippets_summary
            else ""
        )
        recency_ctx = f" NPI enumerated: {enum_date}." if enum_date else ""
        phone_ctx = f" Phone connectivity: {phone_type} ({phone_type_note})."
        sample_text = (
            (onsite.text_sample if onsite and onsite.text_sample else "")
            or f"{facility_name} specialty {specialty} in {rec_city}.{status_note}"
        ) + recency_ctx + phone_ctx + dir_note

        ai_conf = 88.0 if rec else (76.0 if place else 65.0)
        match_status = "VERIFIED_HIGH_CONFIDENCE" if (rec and place) else (
            "PARTIAL_DISCREPANCY" if (rec or place) else "MISMATCH_ALERT"
        )
        item_sources = list(sources_scraped)
        if ext_verified and "Bing Search" not in item_sources:
            item_sources.append("Bing Search")
        ai_reason = f"Matched across {len(item_sources)} sources."
        detected_ehr = list(onsite.detected_ehr) if onsite else []
        detected_portal = onsite.detected_portal if onsite else None

        dq_issues: list[dict[str, Any]] = list(recency.rejected_anomalies)
        if npi_status == "lookup_failed":
            dq_issues.append(
                {
                    "field_name": "npi",
                    "issue_type": "npi_lookup_failed",
                    "details": {"reason": "CMS NPPES API lookup failed during search"},
                }
            )
        if web_match.status == "blocked":
            dq_issues.append(
                {
                    "field_name": "website_url",
                    "issue_type": "website_domain_blocked",
                    "details": {
                        "candidate_url": raw_website_url,
                        "score": web_match.score,
                        "reason": web_match.block_reason,
                    },
                }
            )
        elif web_match.status == "low_confidence_review":
            dq_issues.append(
                {
                    "field_name": "website_url",
                    "issue_type": "low_confidence_website_match",
                    "details": {
                        "candidate_url": raw_website_url,
                        "score": web_match.score,
                        "reasons": web_match.reasons,
                    },
                }
            )
        if place is None or review_status == "unknown":
            dq_issues.append(
                {
                    "field_name": "reviews_count",
                    "issue_type": "missing_reviews_unknown",
                    "details": {"reason": "Google reviews missing or Maps source unavailable"},
                }
            )
        if place and place.business_status == "CLOSED_PERMANENTLY":
            dq_issues.append(
                {
                    "field_name": "business_status",
                    "issue_type": "closed_permanently",
                    "details": {"value": "CLOSED_PERMANENTLY"},
                }
            )
        if addr_density >= 10:
            dq_issues.append(
                {
                    "field_name": "address",
                    "issue_type": "dense_plaza_shared_address",
                    "details": {"providers_at_address": addr_density},
                }
            )
        if phone_has_conflict:
            dq_issues.append(
                {
                    "field_name": "phone",
                    "issue_type": "conflicting_phone_numbers",
                    "details": {
                        "primary": rec_phone,
                        "alternatives": alt_phone_candidates,
                    },
                }
            )

        rcm_signals_payload = {
            "billing_coding_hiring": bool(onsite and onsite.billing_coding_hiring),
            "front_desk_hiring": bool(onsite and onsite.front_desk_hiring),
            "prior_auth_mentions": bool(onsite and onsite.prior_auth_mentions),
            "accepted_insurances": list(onsite.accepted_insurances) if onsite else [],
            "hiring_evidence": list(onsite.hiring_evidence) if onsite else [],
            "new_provider_announcements": (
                list(onsite.new_provider_announcements) if onsite else []
            ),
            "expansion_signals": list(onsite.expansion_signals) if onsite else [],
        }
        pub_activity = list(pub_prof.activity_signals) if pub_prof else []
        res_info = pair_resolution.get(idx)
        res_conf = res_info.confidence if res_info else None

        src_reliability = qualifier_service.compute_source_reliability_score(
            item_sources, ext_verified
        )
        five_axis = qualifier_service.compute_five_axis_scores(
            priority_mode=request.priority_mode,
            users_count=users_count,
            phone_type=phone_type,
            phone_confidence=phone_confidence,
            ownership_type=ownership_type,
            recency=recency,
            has_npi=bool(rec),
            npi_is_organization=bool(rec and rec.is_organization),
            has_phone=bool(rec_phone),
            has_email=bool(onsite and onsite.email),
            email_mx_valid=onsite.email_mx_valid if onsite else None,
            has_website=bool(website_url),
            site_reachable=bool(onsite and onsite.reachable),
            booking_cta_found=bool(onsite and onsite.booking_cta_found),
            has_portal=bool(detected_portal),
            has_ehr=bool(detected_ehr),
            reviews_count=reviews_val,
            google_maps_matched=bool(place),
            website_footprint=website_footprint,
            address_provider_density=addr_density,
            verified_externals=len(ext_verified),
            sources_reliability=src_reliability,
            business_status=place.business_status if place else None,
            discrepancies_count=len(dq_issues),
            entity_resolution_confidence=res_conf,
            specialty=specialty,
            rcm_signals=rcm_signals_payload,
            activity_signals=pub_activity,
            scoring_weights=active_weights,
            identity_gate_threshold=gate_threshold,
            scoring_version=active_scoring_version,
        )
        verif_score = five_axis.verification_score
        rcm_score = five_axis.rcm_opportunity_score
        lead_score = five_axis.overall_priority
        priority_reasons = five_axis.reasons
        service_recs = qualifier_service.recommend_specialty_services(
            specialty,
            ownership_type=ownership_type,
            has_portal=bool(detected_portal),
            booking_cta_found=bool(onsite and onsite.booking_cta_found),
            detected_ehr=detected_ehr,
            is_newly_opened=is_newly_opened,
            users_count=users_count,
        )

        field_evidence: dict[str, dict[str, Any]] = {}
        if facility_name:
            name_corroborated = bool(
                place and rec and res_info and res_info.disposition == "merge"
            )
            field_evidence["facility_name"] = {
                "value": facility_name,
                "source": "Google Maps Places API" if place else "CMS NPI Registry",
                "confidence": 0.94 if name_corroborated else (0.78 if place else 0.85),
                "status": "verified" if name_corroborated else "likely",
            }
        if rec_phone:
            primary_phone_source = (
                "Onsite Website Scraper"
                if onsite_phone_matched
                else ("Google Maps Places API" if place and place.phone else "CMS NPI Registry")
            )
            phone_status = (
                "conflicting"
                if phone_has_conflict
                else ("verified" if phone_type == "verified_direct" else "unverified")
            )
            field_evidence["phone"] = {
                "value": rec_phone,
                "source": primary_phone_source,
                "confidence": phone_confidence,
                "status": phone_status,
                "conflicting_values": alt_phone_candidates if alt_phone_candidates else None,
            }
            field_evidence["phone_type"] = {
                "value": phone_type,
                "source": primary_phone_source,
                "confidence": phone_confidence,
                "status": "verified" if phone_type == "verified_direct" else "unverified",
            }
        if recency.provider_npi_enumeration_date:
            field_evidence["provider_npi_enumeration_date"] = {
                "value": recency.provider_npi_enumeration_date,
                "source": "CMS NPI Registry",
                "confidence": 0.95,
                "status": "verified",
            }
        if recency.organization_npi_enumeration_date:
            field_evidence["organization_npi_enumeration_date"] = {
                "value": recency.organization_npi_enumeration_date,
                "source": "CMS NPI Registry",
                "confidence": 0.95,
                "status": "verified",
            }
        if domain_reg_date:
            field_evidence["domain_registered_date"] = {
                "value": domain_reg_date,
                "source": "RDAP Domain Registry",
                "confidence": 0.85,
                "status": "verified",
            }
        if website_url:
            field_evidence["website_url"] = {
                "value": website_url,
                "source": (
                    "Google Maps Places API" if (place and place.website_url) else "Bing Search"
                ),
                "source_url": website_url,
                "confidence": 0.90 if (onsite and onsite.reachable) else 0.65,
                "status": "verified" if (onsite and onsite.reachable) else "unverified",
            }
        if onsite and onsite.email:
            field_evidence["email"] = {
                "value": onsite.email,
                "source": "Onsite Website Scraper",
                "source_url": website_url,
                "confidence": 0.90 if onsite.email_mx_valid else 0.65,
                "status": "verified" if onsite.email_mx_valid else "unverified",
            }

        assembled.append(
            {
                "id": f"lead_{rec.npi if rec else compact[:10]}_{idx}",
                "provider_name": provider_name,
                "facility_name": facility_name,
                "name": facility_name,
                "legal_name": legal_name,
                "specialty": specialty,
                "address": full_address,
                "country": country_code,
                "state": rec_state,
                "city": rec_city,
                "postal_code": rec_zip,
                "npi": rec.npi if rec else "Unmatched",
                "npi_status": npi_status,
                "enumeration_date": enum_date,
                "provider_npi_enumeration_date": recency.provider_npi_enumeration_date,
                "organization_npi_enumeration_date": recency.organization_npi_enumeration_date,
                "confirmed_opening_date": recency.confirmed_opening_date,
                "estimated_opening_period": recency.estimated_opening_period,
                "recency_confidence": recency.recency_confidence,
                "domain_registered_date": domain_reg_date,
                "domain_age_days": domain_age_days,
                "is_newly_opened": is_newly_opened,
                "phone": rec_phone,
                "primary_phone": rec_phone,
                "phone_type": phone_type,
                "phone_confidence": phone_confidence,
                "phone_type_note": phone_type_note,
                "ownership_type": ownership_type,
                "ownership_note": ownership_note,
                "priority_reasons": priority_reasons,
                "email": (onsite.email if (onsite and allow_site_attach) else None),
                "emails": (list(onsite.emails) if (onsite and allow_site_attach) else []),
                "email_mx_valid": (
                    onsite.email_mx_valid if (onsite and allow_site_attach) else None
                ),
                "website_url": website_url,
                "website_footprint": website_footprint,
                "website_match_score": web_match.score if raw_website_url else None,
                "website_match_status": web_match.status if raw_website_url else "none",
                "website_match_reasons": web_match.reasons,
                "site_status": (
                    onsite.site_status
                    if onsite
                    else ("no_site" if website_footprint == "none" else "unchecked")
                ),
                "page_title": onsite.page_title if onsite else None,
                "booking_cta_found": onsite.booking_cta_found if onsite else False,
                "users_count": users_count,
                "address_provider_density": addr_density,
                "shared_director_count": 1,
                "chain_matched": chain_matched,
                "office_size_label": _office_size_label(users_count),
                "rating": place.rating if place else None,
                "reviews_count": reviews_val,
                "review_status": review_status,
                "business_status": place.business_status if place else None,
                "lead_score": lead_score,
                "verification_score": verif_score,
                "rcm_opportunity_score": rcm_score,
                "identity_confidence": five_axis.identity_confidence,
                "business_existence_confidence": five_axis.business_existence_confidence,
                "contact_accuracy_confidence": five_axis.contact_accuracy_confidence,
                "practice_independence_confidence": five_axis.practice_independence_confidence,
                "scoring_version": five_axis.scoring_version,
                "score_explanations": five_axis.score_explanations,
                "source_reliability_score": src_reliability,
                "service_recommendations": service_recs,
                "rcm_signals": rcm_signals_payload,
                "activity_signals": pub_activity,
                "field_evidence": field_evidence,
                "data_quality_issues": dq_issues,
                "is_demo_data": is_demo_run,
                "tier": _tier_from_score(lead_score),
                "google_maps_url": gmaps_url,
                "yelp_url": yelp_url,
                "doximity_url": dox_url,
                "healthgrades_url": hg_url,
                "linkedin_url": li_url,
                "facebook_url": fb_url,
                "instagram_url": ig_url,
                "external_verified_sources": ext_verified,
                "detected_ehr": detected_ehr,
                "detected_portal": detected_portal,
                "accepting_new_patients": onsite.accepting_new_patients if onsite else None,
                "telehealth_available": onsite.telehealth_available if onsite else False,
                "verification_confidence": ai_conf,
                "match_status": match_status,
                "discrepancies_count": len(dq_issues),
                "ai_reasoning": ai_reason,
                "b2b_sales_angle": None,
                "sources_scraped": item_sources,
                "_has_rec": bool(rec),
                "_sample_text": sample_text,
                "_res_conf": res_conf,
                "_affiliated_providers": [
                    {
                        "npi": ap.npi,
                        "first_name": ap.first_name,
                        "middle_name": ap.middle_name,
                        "last_name": ap.last_name,
                        "display_name": ap.display_name,
                        "credential": ap.credential,
                        "specialty": ap.primary_specialty,
                        "taxonomy_code": ap.primary_taxonomy_code,
                        "enumeration_date": ap.enumeration_date,
                        "gender": ap.gender,
                    }
                    for ap in affiliated_recs
                ],
            }
        )

    # Compute shared director counts across discovered clinics before deduplication
    director_counts: dict[str, int] = {}
    for d in assembled:
        d_key = dedupe_service._normalize_director_name(d.get("provider_name"))
        if d_key:
            director_counts[d_key] = director_counts.get(d_key, 0) + 1
    for d in assembled:
        d_key = dedupe_service._normalize_director_name(d.get("provider_name"))
        if d_key and director_counts.get(d_key, 1) > 1:
            d["shared_director_count"] = director_counts[d_key]

    # 5. Multi-Signal Entity Resolution Deduplication & Priority Sorting BEFORE paid AI checks
    deduped_dicts, duplicates_removed, _, duplicate_pairs, ambiguous_pairs = (
        dedupe_service.deduplicate_records_with_resolution(
            assembled, dedupe_shared_directors=request.dedupe_shared_directors
        )
    )
    _sort_by_priority(deduped_dicts, request.priority_mode)
    kept_dicts = deduped_dicts[:effective_limit]

    # 6. Run Adaptive Tiered AI / Rule Cross-Referencing (cached + batched for routine leads)
    if request.sources.ai_cross_reference and kept_dicts:
        sem = asyncio.Semaphore(4)
        routine_queue: list[tuple[dict[str, Any], AICrossReferenceRequest]] = []
        complex_queue: list[tuple[dict[str, Any], AICrossReferenceRequest]] = []

        def _build_ai_req(d: dict[str, Any], complexity: str) -> AICrossReferenceRequest:
            has_rec = bool(d.get("_has_rec"))
            return AICrossReferenceRequest(
                npi=d["npi"] if has_rec else None,
                practice_name=d["facility_name"],
                city=d["city"],
                state=d["state"],
                phone=d.get("phone"),
                website_url=d.get("website_url"),
                website_text_sample=d.get("_sample_text"),
                npi_official_name=d.get("legal_name") if has_rec else None,
                npi_official_address=d.get("address"),
                npi_taxonomy=d.get("specialty"),
                task_complexity="complex" if complexity == "complex" else "routine",
            )

        def _apply_ai_result(
            d: dict[str, Any], ai_res: Any, tier: str, *, cache_hit: bool = False
        ) -> None:
            if cache_hit:
                planner_stats["cache_hits"] = int(planner_stats["cache_hits"]) + 1
            elif tier == "complex":
                planner_stats["ai_calls_complex"] = int(planner_stats["ai_calls_complex"]) + 1
            else:
                planner_stats["ai_calls_routine"] = int(planner_stats["ai_calls_routine"]) + 1
            planner_stats["prompt_tokens"] = (
                int(planner_stats["prompt_tokens"]) + ai_res.prompt_tokens
            )
            planner_stats["completion_tokens"] = (
                int(planner_stats["completion_tokens"]) + ai_res.completion_tokens
            )
            planner_stats["estimated_cost_usd"] = round(
                float(planner_stats["estimated_cost_usd"] or 0.0) + ai_res.estimated_cost_usd,
                6,
            )
            d["verification_confidence"] = ai_res.verification_confidence
            d["match_status"] = ai_res.match_status
            d["discrepancies_count"] = max(
                int(d.get("discrepancies_count", 0)),
                len(ai_res.discrepancies),
            )
            d["ai_reasoning"] = ai_res.ai_reasoning
            existing_ehr = list(d.get("detected_ehr") or [])
            for tech in ai_res.detected_ehr_tech:
                if tech not in existing_ehr:
                    existing_ehr.append(tech)
            d["detected_ehr"] = existing_ehr
            d["detected_portal"] = d.get("detected_portal") or ai_res.detected_patient_portal
            d["b2b_sales_angle"] = ai_res.b2b_sales_angle
            d["_ai_model_used"] = ai_res.llm_model_used

        for d in kept_dicts:
            tier, tier_reason = planner_service.classify_ai_task_complexity(
                identity_confidence=float(d.get("identity_confidence") or 50.0),
                contact_confidence=float(d.get("contact_accuracy_confidence") or 50.0),
                discrepancies_count=int(d.get("discrepancies_count") or 0),
                entity_resolution_confidence=d.get("_res_conf"),
                business_status=d.get("business_status"),
                chain_matched=d.get("chain_matched"),
                has_website_text=bool(d.get("website_url") and d.get("_sample_text")),
                has_npi=bool(d.get("_has_rec")),
                ambiguous_threshold=float(
                    strategy_thresholds.get("ambiguous_ai_trigger_high", 85.0)
                ),
            )
            if tier == "skip":
                planner_stats["ai_calls_skipped"] = int(planner_stats["ai_calls_skipped"]) + 1
                d["ai_reasoning"] = f"{d.get('ai_reasoning', '')} ({tier_reason})".strip()
                continue
            ai_req = _build_ai_req(d, tier)
            if tier == "complex":
                complex_queue.append((d, ai_req))
            else:
                routine_queue.append((d, ai_req))

        async def _run_routine_batch() -> None:
            if not routine_queue:
                return
            try:
                batch_results = await asyncio.to_thread(
                    ai_service.execute_ai_cross_reference_batch,
                    [req for _, req in routine_queue],
                    settings,
                    override_provider=ai_overrides.ai_provider if ai_overrides else None,
                    override_api_key=ai_overrides.ai_api_key if ai_overrides else None,
                    override_model=ai_overrides.ai_model if ai_overrides else None,
                    cache_db_path=cache_path,
                    use_cache=not request.force_refresh,
                )
                for (d, _), (ai_res, is_hit) in zip(
                    routine_queue, batch_results, strict=False
                ):
                    _apply_ai_result(d, ai_res, "routine", cache_hit=is_hit)
            except Exception as ai_exc:
                logger.warning("AI routine batch skipped (%s).", type(ai_exc).__name__)

        async def _run_complex_item(d: dict[str, Any], ai_req: AICrossReferenceRequest) -> None:
            async with sem:
                try:
                    ai_res = await asyncio.to_thread(
                        ai_service.execute_ai_cross_reference,
                        ai_req,
                        settings,
                        override_provider=ai_overrides.ai_provider if ai_overrides else None,
                        override_api_key=ai_overrides.ai_api_key if ai_overrides else None,
                        override_model=ai_overrides.ai_model if ai_overrides else None,
                        cache_db_path=cache_path,
                        use_cache=not request.force_refresh,
                    )
                    is_cache_hit = bool(
                        not request.force_refresh
                        and ai_res.prompt_tokens == 0
                        and ai_res.completion_tokens == 0
                        and ai_res.estimated_cost_usd == 0.0
                        and not ai_service._is_llm_fallback(ai_res)
                        and "Rule-based" not in (ai_res.llm_model_used or "")
                    )
                    _apply_ai_result(d, ai_res, "complex", cache_hit=is_cache_hit)
                except Exception as ai_exc:
                    logger.warning("AI verification skipped for lead (%s).", type(ai_exc).__name__)

        await asyncio.gather(
            _run_routine_batch(),
            *[_run_complex_item(d, req) for d, req in complex_queue],
        )

    for d in kept_dicts:
        d.pop("_has_rec", None)
        d.pop("_sample_text", None)
        d.pop("_res_conf", None)
        model_tag = d.pop("_ai_model_used", None)
        if model_tag:
            ai_model_used = model_tag
        if d.get("business_status") == "CLOSED_PERMANENTLY":
            d["discrepancies_count"] = int(d.get("discrepancies_count", 0)) + 1
            d["verification_confidence"] = min(float(d["verification_confidence"]), 45.0)
            d["match_status"] = "MISMATCH_ALERT"
            d["lead_score"] = min(float(d["lead_score"]), 20.0)
            d["tier"] = "TIER_4_UNVERIFIED"
        elif float(d.get("verification_confidence", 0.0)) >= 90.0:
            d["verification_score"] = round(
                min(99.0, float(d.get("verification_score") or d["verification_confidence"]) + 2.0),
                1,
            )
        discrepancies_total += int(d.get("discrepancies_count", 0))

    _sort_by_priority(kept_dicts, request.priority_mode)

    if db_session is not None and not is_demo_run:
        cms_avg_lat = (
            int(sum(cms_latencies_ms) / len(cms_latencies_ms)) if cms_latencies_ms else 0
        )
        gmaps_avg_lat = (
            int(sum(gmaps_latencies_ms) / len(gmaps_latencies_ms)) if gmaps_latencies_ms else 0
        )
        onsite_avg_lat = (
            int(sum(onsite_latencies_ms) / len(onsite_latencies_ms)) if onsite_latencies_ms else 0
        )
        rdap_avg_lat = (
            int(sum(rdap_latencies_ms) / len(rdap_latencies_ms)) if rdap_latencies_ms else 0
        )
        if nppes_eligible:
            if cms_lookup_errors > 0 and not parsed_npi_records:
                planner_service.record_source_observation(
                    db_session,
                    source_name="CMS NPI Registry",
                    verified_useful=False,
                    latency_ms=cms_avg_lat,
                )
            elif parsed_npi_records:
                planner_service.record_source_observation(
                    db_session,
                    source_name="CMS NPI Registry",
                    verified_useful=True,
                    latency_ms=cms_avg_lat,
                )
            else:
                intelligence_service.ensure_research_source(
                    db_session,
                    name="CMS NPI Registry",
                )
        if google_maps_connected:
            if gmaps_lookup_errors > 0 and not gmaps_places:
                planner_service.record_source_observation(
                    db_session,
                    source_name="Google Maps Places API",
                    verified_useful=False,
                    latency_ms=gmaps_avg_lat,
                )
            elif gmaps_places:
                planner_service.record_source_observation(
                    db_session,
                    source_name="Google Maps Places API",
                    verified_useful=True,
                    latency_ms=gmaps_avg_lat,
                )
            else:
                intelligence_service.ensure_research_source(
                    db_session,
                    name="Google Maps Places API",
                )
        if sites_checked := len(onsite_by_idx):
            any_reachable = any(o and o.reachable for o in onsite_by_idx.values())
            planner_service.record_source_observation(
                db_session,
                source_name="Onsite Website Scraper",
                verified_useful=any_reachable and sites_checked > 0,
                latency_ms=onsite_avg_lat,
            )
        if rdap_observations:
            planner_service.record_source_observation(
                db_session,
                source_name="RDAP Domain Registry",
                verified_useful=any(rdap_observations),
                latency_ms=rdap_avg_lat,
            )
        for s_name, s_ok, s_lat in search_observations:
            planner_service.record_source_observation(
                db_session,
                source_name=s_name,
                verified_useful=s_ok,
                latency_ms=s_lat,
            )

    if db_session is not None and not is_demo_run and kept_dicts:
        try:
            intelligence_service.persist_discovery_intelligence(
                db_session,
                lead_items=kept_dicts,
                duplicate_pairs=duplicate_pairs,
                actor_user_id=actor_user_id,
                query_summary=query_summary,
            )
        except Exception as persist_exc:
            logger.warning(
                "Discovery intelligence DB persistence skipped (%s).",
                type(persist_exc).__name__,
            )

    for d in kept_dicts:
        d.pop("_affiliated_providers", None)

    final_items = [DiscoveredLeadItem(**d) for d in kept_dicts]
    emails_found = sum(1 for item in final_items if item.email)
    run_warnings = outbound_guard.collect_open_circuit_warnings()
    if deadline_truncated:
        run_warnings.append(
            "Website enrichment reached the run timeout budget; returned partial enriched results."
        )
    if sites_failed_count > 0:
        run_warnings.append(
            f"{sites_failed_count} clinic website(s) timed out, blocked, or were unreachable."
        )
    planner_stats["sites_failed"] = sites_failed_count
    if gmaps_filtered_out > 0:
        run_warnings.append(
            f"Filtered {gmaps_filtered_out} out-of-region Google Maps result(s) "
            f"outside {loc_label}."
        )
    for err_msg in gmaps_error_messages[:3]:
        if err_msg not in run_warnings:
            run_warnings.append(err_msg)
    if source_mode == "offline_fallback" and not is_demo_run:
        if cms_lookup_errors > 0:
            run_warnings.append(
                "CMS NPPES lookup failed or timed out and no Google Maps results were returned."
            )
        elif not gmaps_error_messages:
            run_warnings.append(
                "No live matches returned (enable CMS NPPES / Google Maps or pass "
                "allow_demo_fallback=true for sample data)."
            )
    if places_quota_paused:
        current_used = local_cache.get_daily_quota_usage(cache_path, "google_places")
        run_warnings.insert(
            0,
            (
                f"Google Places daily quota reached ({current_used}/{places_daily_quota} "
                "requests today). Paused live Google Maps lookups until reset; "
                "using cached/CMS sources."
            ),
        )

    await _emit(
        on_progress,
        {
            "stage": "verify_progress",
            "verified": len(final_items),
            "total": len(final_items),
            "discrepancies": discrepancies_total,
        },
    )

    await _emit(
        on_progress,
        {
            "stage": "dedupe",
            "before": len(assembled),
            "after": len(final_items),
            "duplicates_removed": duplicates_removed,
            "emails_found": emails_found,
            "warnings": run_warnings,
        },
    )

    response = AllSourceDiscoveryResponse(
        query_summary=query_summary,
        source_mode=source_mode,  # type: ignore[arg-type]
        google_maps_connected=google_maps_connected,
        ai_model_used=ai_model_used,
        from_cache=False,
        cached_at=None,
        duplicates_removed=duplicates_removed,
        emails_found=emails_found,
        strategy_version_tag=active_strategy_tag,
        token_usage=planner_stats,
        total_count=len(final_items),
        warnings=run_warnings,
        items=final_items,
    )

    if combos_truncated:
        run_warnings.append(
            "Search combinations capped at 12 targets per run; "
            "narrow states or categories for full coverage."
        )
    response_dict = response.model_dump()
    should_cache_query = (
        source_mode != "offline_fallback"
        and not is_demo_run
        and cms_lookup_errors == 0
        and gmaps_lookup_errors == 0
        and not places_quota_paused
    )
    if should_cache_query:
        cached_at = local_cache.set_cached_query(
            cache_path,
            cache_key,
            query_summary=query_summary,
            response_dict=response_dict,
            ttl_hours=settings.discovery_cache_ttl_hours,
        )
        response.cached_at = cached_at
        response_dict["cached_at"] = cached_at

    history_id = local_cache.record_history(
        cache_path,
        cache_key=cache_key,
        query_summary=query_summary,
        country=country_code,
        state=state_to_record,
        city=city_clean,
        postal_code=area_or_zip,
        category=cat_to_record,
        office_size=request.office_size,
        total_count=len(final_items),
        duplicates_removed=duplicates_removed,
        emails_found=emails_found,
        source_mode=source_mode,
        from_cache=False,
        revalidated=request.force_refresh,
        response_dict=response_dict,
    )
    response.history_id = history_id

    await _emit(on_progress, {"stage": "complete", "response": response.model_dump()})
    return response


async def enrich_csv_rows(
    payload: CsvEnrichRequest,
    settings: Settings,
) -> AllSourceDiscoveryResponse:
    """Enrich uploaded CSV clinic rows using configured NPPES, search, onsite email, and AI."""
    effective = secrets_vault.resolve_effective_secrets(settings)
    vault_raw = secrets_vault.load_vault(settings)
    cms_allowed = (
        effective.cms_npi_configured if vault_raw.cms_npi_enabled is not False else False
    ) or (settings.app_environment == "test" and vault_raw.cms_npi_enabled is not False)
    cache_path = settings.discovery_cache_path

    enriched_dicts: list[dict[str, Any]] = []
    sem = asyncio.Semaphore(4)

    async def _enrich_row(idx: int, row: Any) -> dict[str, Any]:
        async with sem:
            name = row.name.strip()
            city = (row.city or "").strip() or "Unknown"
            state = (row.state or "").strip().upper() or None
            country = region_service.normalize_country_code(row.country or "US") or "US"
            zip_code = (row.postal_code or "").strip() or None
            phone = (row.phone or "").strip() or None
            website_url = (row.website_url or "").strip() or None
            npi_val = (row.npi or "").strip() or None
            specialty = (row.specialty or "Healthcare Practice").strip()
            addr_full = ", ".join(
                p for p in [city, state, zip_code] if p and p != "Unknown"
            )

            rec: npi_service.NPIRecord | None = None
            cms_failed = False
            if cms_allowed and country in {"US", "ALL"}:
                try:
                    params: dict[str, str] = {"limit": "1"}
                    if npi_val and npi_val.isdigit() and len(npi_val) == 10:
                        params["number"] = npi_val
                    else:
                        params["organization_name"] = name
                        if state and len(state) == 2 and state != "US":
                            params["state"] = state
                        if city and city != "Unknown":
                            params["city"] = city
                    cms_res = await npi_service.query_cms_registry(
                        params,
                        client=csv_client,
                        timeout=4.0,
                        base_url=effective.cms_npi_url,
                        api_key=effective.cms_npi_api_key,
                    )
                    hits = cms_res.get("results", [])
                    if hits:
                        rec = npi_service.parse_cms_raw_record(hits[0])
                        npi_val = rec.npi
                        specialty = rec.primary_specialty or specialty
                        rec_addr = _pick_location_address(rec.addresses)
                        if rec_addr:
                            phone = phone or rec_addr.get("telephone_number")
                            zip_code = zip_code or str(rec_addr.get("postal_code", ""))[:10]
                            addr_full = ", ".join(
                                p
                                for p in [
                                    rec_addr.get("address_1"),
                                    rec_addr.get("city"),
                                    f"{rec_addr.get('state', '')} {zip_code or ''}".strip(),
                                ]
                                if p
                            )
                except Exception:
                    cms_failed = True

            if payload.scrape_websites and not website_url and settings.app_environment != "test":
                website_url = await search_service.find_official_website(
                    facility_name=name,
                    city=city if city != "Unknown" else None,
                    state=state,
                    country=country,
                    cache_db_path=cache_path,
                    timeout=3.0,
                )

            onsite: onsite_service.OnsiteIntelligence | None = None
            if payload.scrape_websites and website_url:
                onsite = await onsite_service.scrape_onsite_website(
                    website_url,
                    timeout=3.5,
                    cache_db_path=cache_path,
                    ttl_hours=settings.discovery_cache_ttl_hours,
                )

            provider_name = (
                f"{rec.authorized_official_name} ({rec.authorized_official_title})"
                if rec and rec.authorized_official_name and rec.authorized_official_title
                else (rec.authorized_official_name if rec else None)
            )
            users_count = max(1, onsite.estimated_providers_onsite if onsite else 1)
            compact = _compact_slug(name)
            ai_conf = 85.0 if rec else 65.0
            match_status = "VERIFIED_HIGH_CONFIDENCE" if rec else "PARTIAL_DISCREPANCY"
            ai_reason = "Enriched from uploaded CSV."
            ai_model = "Rule-based check"
            detected_ehr = list(onsite.detected_ehr) if onsite else []
            detected_portal = onsite.detected_portal if onsite else None

            if payload.ai_cross_reference:
                try:
                    ai_res = await asyncio.to_thread(
                        ai_service.execute_ai_cross_reference,
                        AICrossReferenceRequest(
                            npi=npi_val,
                            practice_name=name,
                            city=city,
                            state=state or "",
                            phone=phone,
                            website_url=website_url,
                            website_text_sample=onsite.text_sample if onsite else "",
                            npi_official_name=rec.organization_name if rec else None,
                            npi_official_address=addr_full,
                            npi_taxonomy=specialty,
                        ),
                        settings,
                    )
                    ai_conf = ai_res.verification_confidence
                    match_status = ai_res.match_status
                    ai_reason = ai_res.ai_reasoning
                    ai_model = ai_res.llm_model_used
                    for tech in ai_res.detected_ehr_tech:
                        if tech not in detected_ehr:
                            detected_ehr.append(tech)
                    detected_portal = detected_portal or ai_res.detected_patient_portal
                except Exception as ai_exc:
                    logger.warning("CSV AI cross-ref skipped (%s).", type(ai_exc).__name__)

            npi_status = (
                ("verified" if rec.addresses else "partially_enriched")
                if rec
                else (
                    "lookup_failed"
                    if cms_failed
                    else (
                        "not_found"
                        if (cms_allowed and country in {"US", "ALL"})
                        else "unchecked"
                    )
                )
            )
            prov_dt_in = rec.enumeration_date if (rec and not rec.is_organization) else None
            org_dt_in = rec.enumeration_date if (rec and rec.is_organization) else None
            web_footprint, _ = qualifier_service.classify_website_footprint(website_url)
            recency = qualifier_service.assess_practice_recency(
                provider_npi_date=prov_dt_in,
                organization_npi_date=org_dt_in,
                domain_registered_date=onsite.domain_registered_date if onsite else None,
                users_count=users_count,
                website_footprint=web_footprint,
            )
            ph_digits = re.sub(r"\D", "", phone or "")[-10:]
            onsite_ph_match = bool(
                len(ph_digits) >= 7
                and onsite
                and any(ph_digits in re.sub(r"\D", "", p) for p in onsite.phones)
            )
            matched_onsite_fax = bool(
                len(ph_digits) >= 7
                and onsite
                and any(ph_digits in re.sub(r"\D", "", p) for p in onsite.fax_numbers)
            )
            phone_cls = qualifier_service.classify_phone_intelligence(
                phone,
                website_text=onsite.text_sample if onsite else "",
                users_count=users_count,
                onsite_phone_matched=onsite_ph_match,
                sources_corroborated=(1 if rec else 0) + (1 if onsite_ph_match else 0),
                is_solo_npi=bool(rec and not rec.is_organization),
                is_fax=matched_onsite_fax,
            )
            ownership_type, ownership_note = qualifier_service.classify_practice_ownership(
                name,
                legal_name=rec.organization_name if rec else name,
                website_url=website_url,
                users_count=users_count,
                website_text=onsite.text_sample if onsite else "",
            )
            src_list = ["CSV Upload"]
            if rec:
                src_list.append("CMS NPPES NPI Registry")
            if onsite and onsite.reachable:
                src_list.append("Onsite Website Scraper")
            rel_score = qualifier_service.compute_source_reliability_score(src_list)
            rcm_signals_payload = {
                "billing_coding_hiring": bool(onsite and onsite.billing_coding_hiring),
                "front_desk_hiring": bool(onsite and onsite.front_desk_hiring),
                "prior_auth_mentions": bool(onsite and onsite.prior_auth_mentions),
                "accepted_insurances": list(onsite.accepted_insurances) if onsite else [],
                "hiring_evidence": list(onsite.hiring_evidence) if onsite else [],
                "new_provider_announcements": (
                    list(onsite.new_provider_announcements) if onsite else []
                ),
                "expansion_signals": list(onsite.expansion_signals) if onsite else [],
            }
            five_axis = qualifier_service.compute_five_axis_scores(
                priority_mode="new_direct",
                users_count=users_count,
                phone_type=phone_cls.phone_type,
                phone_confidence=phone_cls.confidence,
                ownership_type=ownership_type,
                recency=recency,
                has_npi=bool(rec),
                npi_is_organization=bool(rec and rec.is_organization),
                has_phone=bool(phone),
                has_email=bool(onsite and onsite.email),
                email_mx_valid=onsite.email_mx_valid if onsite else None,
                has_website=bool(website_url),
                site_reachable=bool(onsite and onsite.reachable),
                booking_cta_found=bool(onsite and onsite.booking_cta_found),
                has_portal=bool(detected_portal),
                has_ehr=bool(detected_ehr),
                reviews_count=None,
                google_maps_matched=False,
                website_footprint=web_footprint,
                address_provider_density=1,
                verified_externals=0,
                sources_reliability=rel_score,
                discrepancies_count=len(recency.rejected_anomalies),
                specialty=specialty,
                rcm_signals=rcm_signals_payload,
            )
            verif_score = five_axis.verification_score
            rcm_score = five_axis.rcm_opportunity_score
            lead_score = five_axis.overall_priority
            priority_reasons = five_axis.reasons
            svc_recs = qualifier_service.recommend_specialty_services(
                specialty,
                ownership_type=ownership_type,
                has_portal=bool(detected_portal),
                booking_cta_found=bool(onsite and onsite.booking_cta_found),
                detected_ehr=detected_ehr,
                is_newly_opened=recency.is_newly_opened,
                users_count=users_count,
            )

            return {
                "id": f"csv_{compact[:10]}_{idx}",
                "provider_name": provider_name,
                "facility_name": name,
                "name": name,
                "legal_name": rec.organization_name if rec else name,
                "specialty": specialty,
                "address": addr_full or None,
                "country": country,
                "state": state,
                "city": city,
                "postal_code": zip_code,
                "npi": npi_val or "Unmatched",
                "npi_status": npi_status,
                "enumeration_date": (
                    recency.organization_npi_enumeration_date
                    or recency.provider_npi_enumeration_date
                ),
                "provider_npi_enumeration_date": recency.provider_npi_enumeration_date,
                "organization_npi_enumeration_date": recency.organization_npi_enumeration_date,
                "confirmed_opening_date": recency.confirmed_opening_date,
                "estimated_opening_period": recency.estimated_opening_period,
                "recency_confidence": recency.recency_confidence,
                "domain_registered_date": recency.domain_registered_date,
                "domain_age_days": recency.domain_age_days,
                "is_newly_opened": recency.is_newly_opened,
                "phone": phone,
                "primary_phone": phone,
                "phone_type": phone_cls.phone_type,
                "phone_confidence": phone_cls.confidence,
                "phone_type_note": phone_cls.note,
                "ownership_type": ownership_type,
                "ownership_note": ownership_note,
                "priority_reasons": priority_reasons,
                "email": onsite.email if onsite else None,
                "emails": list(onsite.emails) if onsite else [],
                "email_mx_valid": onsite.email_mx_valid if onsite else None,
                "website_url": website_url,
                "website_footprint": web_footprint,
                "users_count": users_count,
                "office_size_label": _office_size_label(users_count),
                "lead_score": lead_score,
                "verification_score": verif_score,
                "rcm_opportunity_score": rcm_score,
                "identity_confidence": five_axis.identity_confidence,
                "business_existence_confidence": five_axis.business_existence_confidence,
                "contact_accuracy_confidence": five_axis.contact_accuracy_confidence,
                "practice_independence_confidence": five_axis.practice_independence_confidence,
                "scoring_version": five_axis.scoring_version,
                "score_explanations": five_axis.score_explanations,
                "rcm_signals": rcm_signals_payload,
                "source_reliability_score": rel_score,
                "service_recommendations": svc_recs,
                "data_quality_issues": list(recency.rejected_anomalies),
                "tier": _tier_from_score(lead_score),
                "google_maps_url": None,
                "linkedin_url": onsite.linkedin_url if onsite else None,
                "facebook_url": onsite.facebook_url if onsite else None,
                "instagram_url": onsite.instagram_url if onsite else None,
                "detected_ehr": detected_ehr,
                "detected_portal": detected_portal,
                "accepting_new_patients": onsite.accepting_new_patients if onsite else None,
                "telehealth_available": onsite.telehealth_available if onsite else False,
                "verification_confidence": ai_conf,
                "match_status": match_status,
                "discrepancies_count": len(recency.rejected_anomalies),
                "ai_reasoning": ai_reason,
                "sources_scraped": src_list,
                "_ai_model": ai_model,
            }

    async with httpx.AsyncClient(timeout=6.0) as csv_client:
        enriched_dicts = list(
            await asyncio.gather(*[_enrich_row(i, row) for i, row in enumerate(payload.rows)])
        )
    ai_model_used = next(
        (d.pop("_ai_model") for d in enriched_dicts if "_ai_model" in d),
        "Rule-based check",
    )
    for d in enriched_dicts:
        d.pop("_ai_model", None)

    deduped, dupes_removed, _ = dedupe_service.deduplicate_records(enriched_dicts)
    final_items = [DiscoveredLeadItem(**d) for d in deduped]
    emails_found = sum(1 for item in final_items if item.email)

    return AllSourceDiscoveryResponse(
        query_summary=f"CSV upload ({len(payload.rows)} rows)",
        source_mode="live_cms_and_ai",
        google_maps_connected=bool(effective.google_maps_api_key),
        ai_model_used=ai_model_used,
        from_cache=False,
        duplicates_removed=dupes_removed,
        emails_found=emails_found,
        total_count=len(final_items),
        items=final_items,
    )
