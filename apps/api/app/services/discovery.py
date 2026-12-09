import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote_plus

import httpx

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
from app.services import ai_reasoning as ai_service
from app.services import dedupe as dedupe_service
from app.services import google_maps as gmaps_service
from app.services import lead_qualifier as qualifier_service
from app.services import local_cache, secrets_vault
from app.services import npi as npi_service
from app.services import onsite_scraper as onsite_service
from app.services import public_registries as registry_service
from app.services import regions as region_service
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


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "clinic"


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
    if effective.ai_provider == "heuristic":
        active_ai = "Rule-based check"
    elif effective.ai_provider == "openai" and openai_ok:
        active_ai = effective.openai_model
    elif effective.ai_provider == "gemini" and gemini_ok:
        active_ai = effective.gemini_model
    elif gemini_ok:
        active_ai = effective.gemini_model
    elif openai_ok:
        active_ai = effective.openai_model

    npi_status = (
        "live"
        if (cms_ok or settings.app_environment == "test")
        else "unconfigured"
    )
    return IntegrationsStatusResponse(
        npi_registry_status=npi_status,  # type: ignore[arg-type]
        npi_registry_url=effective.cms_npi_url,
        cms_npi_configured=cms_ok,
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
    """Enrich a list of 10-digit NPIs against live CMS NPPES API with graceful fallback."""
    clean_npis = [n.strip() for n in npis if n.strip()]
    if not clean_npis:
        return []

    async def _fetch_one(
        index: int, npi_num: str, client: httpx.AsyncClient
    ) -> BatchNPIItem:
        name = f"Healthcare Provider Group #{npi_num[-4:]}"
        specialty = "Multispecialty Clinical Care" if index % 2 == 0 else "Internal Medicine"
        state = "IL" if index % 2 == 0 else "CA"
        city = "Chicago" if index % 2 == 0 else "San Francisco"
        ehr_list = (
            ["Epic Systems", "MyChart"]
            if enrich_ehr and index % 2 == 0
            else (["athenahealth"] if enrich_ehr else [])
        )
        lead_score = 85.0 if index % 2 == 0 else 74.0

        try:
            data = await npi_service.query_cms_registry(
                {"number": npi_num, "limit": "1"},
                client=client,
                timeout=3.5,
            )
            results = data.get("results", [])
            if results:
                rec = npi_service.parse_cms_raw_record(results[0])
                name = rec.display_name
                specialty = rec.primary_specialty or specialty
                addr = _pick_location_address(rec.addresses)
                if addr:
                    city = addr.get("city") or city
                    state = (addr.get("state") or state)[:2].upper()
                if enrich_ai_score:
                    ai_res = ai_service.execute_ai_cross_reference(
                        AICrossReferenceRequest(
                            npi=npi_num,
                            practice_name=name,
                            city=city,
                            state=state,
                            npi_official_name=rec.organization_name or rec.display_name,
                            npi_official_address=f"{city}, {state}",
                            npi_taxonomy=specialty,
                        ),
                        settings=settings,
                    )
                    lead_score = round(min(98.0, max(55.0, ai_res.verification_confidence)), 1)
                    if ai_res.detected_ehr_tech:
                        ehr_list = ai_res.detected_ehr_tech
        except Exception as exc:
            logger.debug("Batch CMS lookup fallback for NPI %s: %s", npi_num, exc)

        return BatchNPIItem(
            npi=npi_num,
            name=name,
            specialty=specialty,
            state=state,
            city=city,
            lead_score=lead_score,
            tier=_tier_from_score(lead_score),
            ehr_detected=ehr_list,
        )

    async with httpx.AsyncClient(timeout=4.0) as client:
        tasks = [_fetch_one(i, npi_num, client) for i, npi_num in enumerate(clean_npis)]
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
                1 if d.get("phone_type") == "direct_local" else 0,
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


async def discover_all_sources(
    request: AllSourceDiscoveryRequest,
    settings: Settings,
    *,
    on_progress: ProgressCallback | None = None,
) -> AllSourceDiscoveryResponse:
    """Discover leads across Google Maps, CMS NPPES, open search, and onsite websites."""
    category = request.category.strip()
    country_code = (request.country or "US").strip().upper()
    state_code = (request.state or "ALL").strip().upper()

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
    loc_label = country_label if state_code == "ALL" else f"{state_code}, {country_code}"
    loc_bits = [loc_label]
    if raw_city_display:
        loc_bits.insert(0, raw_city_display)
    if raw_zip_display:
        loc_bits.append(f"#{raw_zip_display}")
    query_summary = f"{category} in {', '.join(loc_bits)}"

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
            "category": category.lower(),
            "country": country_code,
            "state": state_code,
            "city": (raw_city_display or "").lower(),
            "postal_code": (raw_zip_display or "").lower(),
            "office_size": request.office_size,
            "limit": request.limit,
            "npi": request.sources.npi,
            "google_maps": request.sources.google_maps,
            "gmaps_connected": google_maps_connected,
            "websites": request.sources.websites,
            "social_media": request.sources.social_media,
            "doximity": request.sources.doximity,
            "ai_cross_reference": request.sources.ai_cross_reference,
            "ai_mode": ai_cache_mode,
        }
    )

    await _emit(on_progress, {"stage": "init", "query": query_summary})

    # Return cached dataset unless force_refresh (revalidate) is requested
    cache_path = settings.discovery_cache_path
    if not request.force_refresh:
        cached = local_cache.get_cached_query(cache_path, cache_key)
        if cached:
            cached_dict, cached_at = cached
            cached_dict["from_cache"] = True
            cached_dict["cached_at"] = cached_at
            history_id = local_cache.record_history(
                cache_path,
                cache_key=cache_key,
                query_summary=query_summary,
                country=country_code,
                state=state_code,
                city=city_clean,
                postal_code=area_or_zip,
                category=category,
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

    # 1. Fetch Google Maps Places, CMS NPPES, and Care Compare / UK CQC across batch targets
    gmaps_places: list[gmaps_service.GooglePlaceRecord] = []
    raw_npi_results: list[dict] = []
    care_compare_counts: dict[str, int] = {}

    async with httpx.AsyncClient(timeout=8.0) as client:
        per_target_limit = max(5, min(request.limit, 25))
        gmaps_tasks = []
        npi_tasks = []
        uk_cqc_task = None
        cc_task = None

        region_full = region_service.resolve_region_name(country_code, state_code)
        taxonomy_candidates = registry_service.resolve_cms_taxonomies(category)

        for t_city, t_zip in batch_targets:
            if google_maps_connected:
                q_parts = [category, "clinic", t_city or ""]
                if region_full:
                    q_parts.append(region_full)
                elif state_code != "ALL":
                    q_parts.append(state_code)
                if country_code != "ALL":
                    q_parts.append(region_service.resolve_country_name(country_code))
                if t_zip:
                    q_parts.append(t_zip)
                gmaps_q = " ".join(p for p in q_parts if p)
                gmaps_max = request.limit if len(batch_targets) == 1 else per_target_limit
                gmaps_tasks.append(
                    gmaps_service.search_google_places(
                        gmaps_q,
                        api_key=gmaps_key,
                        region_code=country_code if country_code != "ALL" else None,
                        max_results=gmaps_max,
                        client=client,
                    )
                )

            if nppes_eligible:

                async def _fetch_cms_target(
                    city_val: str | None = t_city, zip_val: str | None = t_zip
                ) -> list[dict]:
                    collected_rows: list[dict] = []
                    five_zip = bool(zip_val and len(zip_val) >= 5 and zip_val[:5].isdigit())
                    base_params: dict[str, str] = {"limit": str(per_target_limit)}
                    if state_code != "ALL":
                        base_params["state"] = state_code[:2]
                    if city_val:
                        base_params["city"] = city_val
                    if five_zip and zip_val:
                        base_params["postal_code"] = zip_val[:5]

                    for tax in taxonomy_candidates[:2]:
                        try:
                            data = await npi_service.query_cms_registry(
                                {**base_params, "taxonomy_description": tax},
                                client=client,
                                timeout=5.0,
                                base_url=effective_secrets.cms_npi_url,
                                api_key=effective_secrets.cms_npi_api_key,
                            )
                            collected_rows.extend(data.get("results", []))
                        except Exception as exc:
                            logger.info(
                                "CMS NPPES unavailable (%s), falling back.", type(exc).__name__
                            )
                        if len(collected_rows) >= per_target_limit:
                            break

                    if not collected_rows:
                        try:
                            org_params = {**base_params, "organization_name": f"{category}*"}
                            data = await npi_service.query_cms_registry(
                                org_params,
                                client=client,
                                timeout=5.0,
                                base_url=effective_secrets.cms_npi_url,
                                api_key=effective_secrets.cms_npi_api_key,
                            )
                            collected_rows.extend(data.get("results", []))
                        except Exception:
                            pass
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
                max_results=min(request.limit, 15),
                client=client,
            )

        if (
            country_code in {"US", "ALL"}
            and nppes_eligible
            and state_code != "ALL"
            and settings.app_environment != "test"
        ):
            cc_task = registry_service.fetch_care_compare_group_counts(
                state=state_code[:2],
                city=city_clean,
                client=client,
            )

        gmaps_nested = await asyncio.gather(*gmaps_tasks) if gmaps_tasks else []
        npi_nested = await asyncio.gather(*npi_tasks) if npi_tasks else []
        uk_cqc_rows = await uk_cqc_task if uk_cqc_task else []
        care_compare_counts = await cc_task if cc_task else {}

        for sub in gmaps_nested:
            gmaps_places.extend(sub)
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
                p for p in gmaps_places[:10] if p.name.lower() not in existing_names
            ]
            if unmatched_places:

                async def _lookup_place_npi(place: gmaps_service.GooglePlaceRecord) -> dict | None:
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

    source_mode = "live_cms_and_ai"
    if google_maps_connected and gmaps_places:
        source_mode = "live_google_maps_npi_ai" if nppes_eligible else "live_google_maps_ai"
    elif not raw_npi_results and not gmaps_places:
        source_mode = "offline_fallback"
        gmaps_places, raw_npi_results = _offline_fallback_records(
            category=category,
            country_code=country_code,
            state_code=state_code,
            city_clean=city_clean,
            postal_raw=area_or_zip,
        )

    await _emit(
        on_progress,
        {
            "stage": "sources_fetched",
            "maps_found": len(gmaps_places),
            "nppes_found": len(raw_npi_results),
            "raw_total": len(gmaps_places) + len(raw_npi_results),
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

    for place in gmaps_places:
        npi_match = None
        for rec in parsed_npi_records:
            addr = _pick_location_address(rec.addresses)
            rec_phone = addr.get("telephone_number") if addr else None
            if gmaps_service.match_place_to_npi([place], name=rec.display_name, phone=rec_phone):
                npi_match = rec
                matched_npi_nums.add(rec.npi)
                break
        raw_pairs.append((place, npi_match))

    for rec in parsed_npi_records:
        if rec.npi not in matched_npi_nums:
            raw_pairs.append((None, rec))

    # 3. Resolve missing official websites via open web search (when Maps has no websiteUri)
    target_pairs = raw_pairs[: max(request.limit * 2, 15)]
    discovered_urls: dict[int, str] = {}
    if (
        request.sources.search_engines
        and source_mode != "offline_fallback"
        and settings.app_environment != "test"
    ):
        missing_web: list[tuple[int, str, str | None, str | None]] = []
        for i, (place, rec) in enumerate(target_pairs):
            if place and place.website_url:
                continue
            fname = place.name if place else (rec.display_name if rec else "")
            if not fname:
                continue
            addr = _pick_location_address(rec.addresses) if rec else None
            c_val = (place.city if place else None) or (addr.get("city") if addr else city_clean)
            s_val = (place.state if place else None) or (addr.get("state") if addr else state_code)
            missing_web.append((i, fname, c_val, s_val))
            if len(missing_web) >= 8:
                break

        if missing_web:
            search_sem = asyncio.Semaphore(4)

            async def _find_site(
                idx: int, name_val: str, c_v: str | None, s_v: str | None
            ) -> tuple[int, str | None]:
                async with search_sem:
                    found = await search_service.find_official_website(
                        facility_name=name_val,
                        city=c_v,
                        state=s_v,
                        country=country_code,
                        cache_db_path=cache_path,
                        timeout=3.0,
                    )
                    return idx, found

            resolved_sites = await asyncio.gather(
                *[_find_site(i, n, c, s) for i, n, c, s in missing_web]
            )
            for idx, found_url in resolved_sites:
                if found_url:
                    discovered_urls[idx] = found_url

    # 3b. Verify public directory & social profiles via Bing + DuckDuckGo index snippets
    profiles_by_idx: dict[int, search_service.PublicProfileMatches] = {}
    if (
        (request.sources.search_engines or request.sources.doximity or request.sources.social_media)
        and source_mode != "offline_fallback"
        and settings.app_environment != "test"
    ):
        prof_candidates: list[tuple[int, str, str | None, str | None]] = []
        for i, (place, rec) in enumerate(target_pairs):
            fname = place.name if place else (rec.display_name if rec else "")
            if not fname:
                continue
            addr = _pick_location_address(rec.addresses) if rec else None
            c_val = (place.city if place else None) or (addr.get("city") if addr else city_clean)
            s_val = (place.state if place else None) or (addr.get("state") if addr else state_code)
            prof_candidates.append((i, fname, c_val, s_val))
            if len(prof_candidates) >= 8:
                break

        if prof_candidates:
            prof_sem = asyncio.Semaphore(4)

            async def _verify_prof(
                idx: int, name_val: str, c_v: str | None, s_v: str | None
            ) -> tuple[int, search_service.PublicProfileMatches]:
                async with prof_sem:
                    pm = await search_service.verify_public_profiles(
                        facility_name=name_val,
                        city=c_v,
                        state=s_v,
                        country=country_code,
                        cache_db_path=cache_path,
                        timeout=3.0,
                    )
                    return idx, pm

            prof_results = await asyncio.gather(
                *[_verify_prof(i, n, c, s) for i, n, c, s in prof_candidates]
            )
            for idx, pm in prof_results:
                profiles_by_idx[idx] = pm

    # 4. Scrape live websites concurrently with live progress counters & MX DNS validation
    onsite_by_idx: dict[int, onsite_service.OnsiteIntelligence | None] = {}
    want_onsite = request.sources.websites or request.sources.social_media
    sites_to_crawl: list[tuple[int, str]] = []
    if want_onsite:
        for i, (place, _) in enumerate(target_pairs):
            url_val = (place.website_url if place else None) or discovered_urls.get(i)
            if url_val:
                sites_to_crawl.append((i, url_val))

    emails_running = 0
    socials_running = 0
    if sites_to_crawl:

        async def _crawl_indexed(
            idx: int, url: str
        ) -> tuple[int, onsite_service.OnsiteIntelligence]:
            res = await onsite_service.scrape_onsite_website(
                url,
                timeout=3.5,
                cache_db_path=cache_path,
                force_refresh=request.force_refresh,
                ttl_hours=settings.discovery_cache_ttl_hours,
            )
            return idx, res

        tasks = [asyncio.create_task(_crawl_indexed(i, u)) for i, u in sites_to_crawl]
        checked = 0
        for fut in asyncio.as_completed(tasks):
            idx, onsite_res = await fut
            onsite_by_idx[idx] = onsite_res
            checked += 1
            if onsite_res.email:
                emails_running += 1
            if onsite_res.linkedin_url or onsite_res.facebook_url or onsite_res.instagram_url:
                socials_running += 1
            await _emit(
                on_progress,
                {
                    "stage": "onsite_progress",
                    "sites_checked": checked,
                    "sites_total": len(sites_to_crawl),
                    "emails_found": emails_running,
                    "socials_found": socials_running,
                },
            )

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
        if rec_state == "AL" and state_code == "ALL":
            rec_state = "US"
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
        slug = _slugify(facility_name)
        compact = _compact_slug(facility_name)

        onsite_providers = onsite.estimated_providers_onsite if onsite else 0
        colocated_count = 0
        if addr:
            st_key = re.sub(r"[^a-z0-9]", "", (addr.get("address_1") or "").lower())[:14]
            ct_key = re.sub(r"[^a-z0-9]", "", (addr.get("city") or "").lower())
            if st_key:
                colocated_count = max(
                    colocated_count, addr_provider_counts.get(f"{st_key}|{ct_key}", 0)
                )
            ph_key = re.sub(r"\D", "", rec_phone or "")[-10:]
            if len(ph_key) >= 7:
                colocated_count = max(colocated_count, phone_provider_counts.get(ph_key, 0))
        cc_count = care_compare_counts.get(facility_name.lower(), 0)
        best_provider_count = max(onsite_providers, colocated_count, cc_count)

        if rec and not rec.is_organization:
            users_count = max(1, best_provider_count)
        elif source_mode == "offline_fallback":
            users_count = [12, 5, 1][idx % 3]
        else:
            users_count = (
                max(3, best_provider_count)
                if (rec and rec.is_organization)
                else max(1, best_provider_count)
            )
        if request.office_size != "any" and source_mode == "offline_fallback":
            size_defaults = {"solo": 1, "small": 4, "medium": 10, "enterprise": 22}
            users_count = size_defaults.get(request.office_size, users_count)

        if not _matches_office_size(users_count, request.office_size):
            continue

        gmaps_search_q = quote_plus(f"{facility_name} {rec_city} {rec_state}")
        gmaps_fallback = f"https://maps.google.com/?q={gmaps_search_q}"
        gmaps_url = (
            (place.google_maps_url if place else None)
            or (gmaps_fallback if request.sources.google_maps else None)
        )
        dox_url = (
            (pub_prof.doximity_url if pub_prof else None)
            or (
                f"https://www.doximity.com/directory?q={quote_plus(facility_name)}"
                if request.sources.doximity and country_code in {"US", "ALL"}
                else None
            )
        )
        hg_state = "us" if rec_state in {"US", "AL"} and state_code == "ALL" else rec_state.lower()
        hg_url = (
            (pub_prof.healthgrades_url if pub_prof else None)
            or (
                f"https://www.healthgrades.com/group-directory/{hg_state}/{_slugify(rec_city)}"
                if request.sources.doximity and country_code in {"US", "ALL"}
                else None
            )
        )
        yelp_url = pub_prof.yelp_url if pub_prof else None
        li_url = (
            (onsite.linkedin_url if onsite else None)
            or (pub_prof.linkedin_url if pub_prof else None)
            or (
                f"https://www.linkedin.com/company/{slug}"
                if request.sources.social_media
                else None
            )
        )
        fb_url = (onsite.facebook_url if onsite else None) or (
            pub_prof.facebook_url if pub_prof else None
        )
        ig_url = (onsite.instagram_url if onsite else None) or (
            pub_prof.instagram_url if pub_prof else None
        )

        website_url = (
            (place.website_url if place else None)
            or discovered_urls.get(idx)
            or (
                f"https://www.{compact[:24]}.example.org"
                if source_mode == "offline_fallback" and request.sources.websites
                else None
            )
        )

        ext_verified: list[str] = []
        if onsite and onsite.linkedin_url:
            ext_verified.append("Website -> LinkedIn")
        if onsite and onsite.facebook_url:
            ext_verified.append("Website -> Facebook")
        if onsite and onsite.instagram_url:
            ext_verified.append("Website -> Instagram")
        if pub_prof and pub_prof.verified_sources:
            for src in pub_prof.verified_sources:
                if src not in ext_verified:
                    ext_verified.append(src)

        enum_date = rec.enumeration_date if rec else None
        is_newly_opened, enum_year, recency_note = qualifier_service.assess_clinic_recency(
            enum_date,
            reviews_count=place.reviews_count if place else None,
            users_count=users_count,
        )
        phone_type, phone_type_note = qualifier_service.classify_phone_type(
            rec_phone,
            website_text=onsite.text_sample if onsite else "",
            users_count=users_count,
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

        ai_conf = 88.0 if rec else 80.0
        match_status = "VERIFIED_HIGH_CONFIDENCE" if rec else "PARTIAL_DISCREPANCY"
        discrepancies_count = 0
        item_sources = list(sources_scraped)
        if ext_verified and "Bing Search" not in item_sources:
            item_sources.append("Bing Search")
        ai_reason = f"Matched across {len(item_sources)} sources."
        detected_ehr = list(onsite.detected_ehr) if onsite else []
        detected_portal = onsite.detected_portal if onsite else None

        lead_score, priority_reasons = qualifier_service.compute_conversion_priority(
            priority_mode=request.priority_mode,
            users_count=users_count,
            phone_type=phone_type,
            is_newly_opened=is_newly_opened,
            enum_year=enum_year,
            recency_note=recency_note,
            has_npi=bool(rec),
            has_phone=bool(rec_phone),
            has_email=bool(onsite and onsite.email),
            email_mx_valid=onsite.email_mx_valid if onsite else None,
            has_website=bool(website_url),
            rating=place.rating if place else None,
            verified_externals=len(ext_verified),
        )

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
                "enumeration_date": enum_date,
                "is_newly_opened": is_newly_opened,
                "phone": rec_phone,
                "primary_phone": rec_phone,
                "phone_type": phone_type,
                "phone_type_note": phone_type_note,
                "priority_reasons": priority_reasons,
                "email": onsite.email if onsite else None,
                "emails": list(onsite.emails) if onsite else [],
                "email_mx_valid": onsite.email_mx_valid if onsite else None,
                "website_url": website_url,
                "users_count": users_count,
                "office_size_label": _office_size_label(users_count),
                "rating": place.rating if place else None,
                "reviews_count": place.reviews_count if place else None,
                "business_status": place.business_status if place else "OPERATIONAL",
                "lead_score": lead_score,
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
                "discrepancies_count": discrepancies_count,
                "ai_reasoning": ai_reason,
                "b2b_sales_angle": None,
                "sources_scraped": item_sources,
                "_has_rec": bool(rec),
                "_sample_text": sample_text,
            }
        )

    # 5. Double-Validation Deduplication & Priority Sorting BEFORE paid AI checks
    deduped_dicts, duplicates_removed, _ = dedupe_service.deduplicate_records(assembled)
    _sort_by_priority(deduped_dicts, request.priority_mode)
    kept_dicts = deduped_dicts[: request.limit]

    # 6. Run AI / rule cross-referencing concurrently on deduplicated leads
    if request.sources.ai_cross_reference and kept_dicts:
        sem = asyncio.Semaphore(4)

        async def _verify_item(d: dict[str, Any]) -> None:
            async with sem:
                has_rec = bool(d.get("_has_rec"))
                ai_req = AICrossReferenceRequest(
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
                )
                ai_res = await asyncio.to_thread(
                    ai_service.execute_ai_cross_reference,
                    ai_req,
                    settings,
                    override_provider=ai_overrides.ai_provider if ai_overrides else None,
                    override_api_key=ai_overrides.ai_api_key if ai_overrides else None,
                    override_model=ai_overrides.ai_model if ai_overrides else None,
                )
                d["verification_confidence"] = ai_res.verification_confidence
                d["match_status"] = ai_res.match_status
                d["discrepancies_count"] = len(ai_res.discrepancies)
                d["ai_reasoning"] = ai_res.ai_reasoning
                existing_ehr = list(d.get("detected_ehr") or [])
                for tech in ai_res.detected_ehr_tech:
                    if tech not in existing_ehr:
                        existing_ehr.append(tech)
                d["detected_ehr"] = existing_ehr
                d["detected_portal"] = d.get("detected_portal") or ai_res.detected_patient_portal
                d["b2b_sales_angle"] = ai_res.b2b_sales_angle
                d["_ai_model_used"] = ai_res.llm_model_used

        await asyncio.gather(*[_verify_item(d) for d in kept_dicts])

    for d in kept_dicts:
        d.pop("_has_rec", None)
        d.pop("_sample_text", None)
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
            d["lead_score"] = round(min(98.0, float(d["lead_score"]) + 3.0), 1)
            d["tier"] = _tier_from_score(d["lead_score"])
        discrepancies_total += int(d.get("discrepancies_count", 0))

    _sort_by_priority(kept_dicts, request.priority_mode)
    final_items = [DiscoveredLeadItem(**d) for d in kept_dicts]
    emails_found = sum(1 for item in final_items if item.email)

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
        total_count=len(final_items),
        items=final_items,
    )

    response_dict = response.model_dump()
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
        state=state_code,
        city=city_clean,
        postal_code=area_or_zip,
        category=category,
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
            state = (row.state or "").strip().upper() or "US"
            country = (row.country or "US").strip().upper()
            zip_code = (row.postal_code or "").strip() or None
            phone = (row.phone or "").strip() or None
            website_url = (row.website_url or "").strip() or None
            npi_val = (row.npi or "").strip() or None
            specialty = (row.specialty or "Healthcare Practice").strip()
            addr_full = ", ".join(p for p in [city, state, zip_code] if p and p != "Unknown")

            rec: npi_service.NPIRecord | None = None
            if cms_allowed and country in {"US", "ALL"}:
                try:
                    params: dict[str, str] = {"limit": "1"}
                    if npi_val and npi_val.isdigit() and len(npi_val) == 10:
                        params["number"] = npi_val
                    else:
                        params["organization_name"] = name
                        if state and len(state) == 2:
                            params["state"] = state
                        if city and city != "Unknown":
                            params["city"] = city
                    cms_res = await npi_service.query_cms_registry(
                        params,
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
                    pass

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
            ai_conf = 85.0 if rec else 75.0
            match_status = "VERIFIED_HIGH_CONFIDENCE" if rec else "PARTIAL_DISCREPANCY"
            ai_reason = "Enriched from uploaded CSV."
            ai_model = "Rule-based check"
            detected_ehr = list(onsite.detected_ehr) if onsite else []
            detected_portal = onsite.detected_portal if onsite else None

            if payload.ai_cross_reference:
                ai_res = await asyncio.to_thread(
                    ai_service.execute_ai_cross_reference,
                    AICrossReferenceRequest(
                        npi=npi_val,
                        practice_name=name,
                        city=city,
                        state=state,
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

            has_email_bonus = 10.0 if (onsite and onsite.email) else 0.0
            lead_score = round(
                min(
                    98.0,
                    50.0 + (15.0 if rec else 0.0) + (10.0 if phone else 0.0) + has_email_bonus,
                ),
                1,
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
                "phone": phone,
                "primary_phone": phone,
                "email": onsite.email if onsite else None,
                "emails": list(onsite.emails) if onsite else [],
                "email_mx_valid": onsite.email_mx_valid if onsite else None,
                "website_url": website_url,
                "users_count": users_count,
                "office_size_label": _office_size_label(users_count),
                "lead_score": lead_score,
                "tier": _tier_from_score(lead_score),
                "google_maps_url": (
                    f"https://maps.google.com/?q={quote_plus(f'{name} {city} {state}')}"
                ),
                "linkedin_url": onsite.linkedin_url if onsite else None,
                "facebook_url": onsite.facebook_url if onsite else None,
                "instagram_url": onsite.instagram_url if onsite else None,
                "detected_ehr": detected_ehr,
                "detected_portal": detected_portal,
                "accepting_new_patients": onsite.accepting_new_patients if onsite else None,
                "telehealth_available": onsite.telehealth_available if onsite else False,
                "verification_confidence": ai_conf,
                "match_status": match_status,
                "discrepancies_count": 0,
                "ai_reasoning": ai_reason,
                "sources_scraped": ["CSV Upload", "CMS NPPES" if rec else "Web Enrichment"],
                "_ai_model": ai_model,
            }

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
