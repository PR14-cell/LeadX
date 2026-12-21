import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from app.services import outbound_guard
from app.services import regions as region_service
from app.services.secrets_vault import sanitize_error_message

logger = logging.getLogger(__name__)

PLACES_TEXT_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
_FIELD_MASK = ",".join(
    [
        "places.id",
        "places.displayName",
        "places.formattedAddress",
        "places.addressComponents",
        "places.nationalPhoneNumber",
        "places.internationalPhoneNumber",
        "places.websiteUri",
        "places.rating",
        "places.userRatingCount",
        "places.businessStatus",
        "places.googleMapsUri",
        "nextPageToken",
    ]
)


@dataclass
class GooglePlaceRecord:
    place_id: str
    name: str
    formatted_address: str | None = None
    city: str | None = None
    state: str | None = None
    country: str | None = None
    postal_code: str | None = None
    phone: str | None = None
    website_url: str | None = None
    rating: float | None = None
    reviews_count: int | None = None
    business_status: str | None = None
    google_maps_url: str | None = None


def _extract_address_component(
    components: list[dict[str, Any]], target_type: str, *, short: bool = True
) -> str | None:
    for comp in components:
        types = comp.get("types", [])
        if target_type in types:
            key = "shortText" if short else "longText"
            val = comp.get(key) or comp.get("longText")
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def parse_place_item(item: dict[str, Any]) -> GooglePlaceRecord:
    """Parse one Google Places API (New) place JSON object."""
    display = item.get("displayName", {})
    name = display.get("text") if isinstance(display, dict) else str(display or "Unknown Clinic")
    components = item.get("addressComponents", [])
    if not isinstance(components, list):
        components = []

    city = (
        _extract_address_component(components, "locality", short=False)
        or _extract_address_component(components, "postal_town", short=False)
        or _extract_address_component(components, "sublocality", short=False)
    )
    state = _extract_address_component(components, "administrative_area_level_1", short=True)
    raw_country = _extract_address_component(components, "country", short=True)
    formatted_addr = item.get("formattedAddress")
    phone = item.get("nationalPhoneNumber") or item.get("internationalPhoneNumber")
    country = region_service.normalize_country_code(raw_country) or (
        region_service.infer_country_from_address(formatted_addr, phone=phone)
    )
    if not state and formatted_addr and country:
        state = region_service.extract_state_code_from_address(country, formatted_addr)
    postal_code = _extract_address_component(components, "postal_code", short=True)

    rating_val = item.get("rating")
    reviews_val = item.get("userRatingCount")

    return GooglePlaceRecord(
        place_id=str(item.get("id", "")),
        name=str(name or "Healthcare Facility").strip(),
        formatted_address=formatted_addr,
        city=city,
        state=state,
        country=country or None,
        postal_code=postal_code,
        phone=phone,
        website_url=item.get("websiteUri"),
        rating=float(rating_val) if rating_val is not None else None,
        reviews_count=int(reviews_val) if reviews_val is not None else None,
        business_status=item.get("businessStatus"),
        google_maps_url=item.get("googleMapsUri"),
    )


async def search_google_places(
    query: str,
    *,
    api_key: str | None,
    region_code: str | None = None,
    location_rectangle: tuple[float, float, float, float] | None = None,
    max_results: int = 10,
    client: httpx.AsyncClient | None = None,
    timeout: float = 6.0,
    on_page_request: Callable[[], None] | None = None,
    max_api_pages: int | None = None,
    error_out: list[str] | None = None,
) -> list[GooglePlaceRecord]:
    """Search Google Maps Places API (New). Returns [] cleanly if no key or offline."""
    if not api_key or not api_key.strip():
        return []
    clean_key = api_key.strip()

    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": clean_key,
        "X-Goog-FieldMask": _FIELD_MASK,
    }
    body: dict[str, Any] = {
        "textQuery": query,
        "pageSize": max(1, min(max_results, 20)),
    }
    if region_code and len(region_code.strip()) == 2 and region_code.upper() != "US":
        body["regionCode"] = "GB" if region_code.upper() == "UK" else region_code.upper()
    elif region_code and region_code.upper() == "US":
        body["regionCode"] = "US"
    if location_rectangle is not None:
        low_lat, low_lng, high_lat, high_lng = location_rectangle
        body["locationRestriction"] = {
            "rectangle": {
                "low": {"latitude": low_lat, "longitude": low_lng},
                "high": {"latitude": high_lat, "longitude": high_lng},
            }
        }

    should_close = False
    http_client = client
    if http_client is None:
        http_client = httpx.AsyncClient(timeout=timeout)
        should_close = True

    collected: list[GooglePlaceRecord] = []
    target_cap = max(1, min(max_results, 60))
    page_token: str | None = None

    try:
        for page_idx in range(3):
            if max_api_pages is not None and page_idx >= max_api_pages:
                break
            req_body = dict(body)
            if page_token:
                req_body["pageToken"] = page_token
            resp = await outbound_guard.guarded_async_request(
                http_client,
                "POST",
                PLACES_TEXT_SEARCH_URL,
                headers=headers,
                json=req_body,
                timeout=timeout,
            )
            if on_page_request is not None:
                on_page_request()
            if resp.status_code != 200:
                detail = ""
                try:
                    err = resp.json().get("error", {})
                    detail = str(err.get("message") or "").strip()
                except Exception:
                    detail = ""
                safe_detail = sanitize_error_message(detail, clean_key)
                logger.warning("Google Places API returned status %s", resp.status_code)
                if error_out is not None:
                    msg = f"HTTP {resp.status_code}"
                    if safe_detail:
                        msg = f"{msg}: {safe_detail}"
                    error_out.append(msg)
                break
            data = resp.json()
            raw_places = data.get("places", [])
            collected.extend(parse_place_item(p) for p in raw_places if isinstance(p, dict))
            page_token = data.get("nextPageToken")
            if not page_token or len(collected) >= target_cap or page_idx >= 2:
                break
            # Google Places nextPageToken requires a short pause before activation
            await asyncio.sleep(1.5)
        return collected[:target_cap]
    except Exception as exc:
        logger.warning("Google Places lookup failed: %s", type(exc).__name__)
        if error_out is not None:
            error_out.append(type(exc).__name__)
        return collected
    finally:
        if should_close:
            await http_client.aclose()


async def verify_google_maps_key(api_key: str, *, timeout: float = 8.0) -> tuple[bool, str]:
    """Validate a Google Maps API key against Places API (New)."""
    clean_key = (api_key or "").strip()
    if not clean_key:
        return False, "No Google Maps API key provided."

    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": clean_key,
        "X-Goog-FieldMask": "places.id,places.displayName",
    }
    body = {"textQuery": "Clinic Chicago IL", "pageSize": 1}

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await outbound_guard.guarded_async_request(
                client,
                "POST",
                PLACES_TEXT_SEARCH_URL,
                headers=headers,
                json=body,
            )
        if resp.status_code == 200:
            places = resp.json().get("places", [])
            return True, f"Places API (New) connected ({len(places)} test place returned)."

        detail = ""
        try:
            err = resp.json().get("error", {})
            detail = str(err.get("message") or "").strip()
        except Exception:
            detail = resp.text.strip()

        safe_detail = sanitize_error_message(detail, clean_key)
        if "Places API (New) has not been used" in safe_detail or "SERVICE_DISABLED" in safe_detail:
            return (
                False,
                "Enable 'Places API (New)' in Google Cloud Console and ensure billing is active.",
            )
        if "referer" in safe_detail.lower() or "referrer" in safe_detail.lower():
            return (
                False,
                "Google rejected HTTP referrer restrictions. Remove referrer restrictions "
                "or switch to IP restrictions.",
            )
        err_note = safe_detail or "Request rejected"
        return False, f"Google Maps error (HTTP {resp.status_code}): {err_note}"
    except Exception as exc:
        return False, f"Network error reaching Google Places API: {type(exc).__name__}"


def _digits(phone: str | None) -> str:
    return re.sub(r"\D", "", phone or "")[-10:]


def _name_tokens(value: str | None) -> set[str]:
    stop = {"clinic", "medical", "center", "health", "healthcare", "care", "llc", "inc", "pc", "md"}
    tokens = set(re.findall(r"[a-z0-9]+", (value or "").lower())) - stop
    return tokens or set(re.findall(r"[a-z0-9]+", (value or "").lower()))


def match_place_to_npi(
    places: list[GooglePlaceRecord],
    *,
    name: str,
    phone: str | None = None,
) -> GooglePlaceRecord | None:
    """Match a Google Place record against an NPPES record using phone or name token overlap."""
    target_digits = _digits(phone)
    target_tokens = _name_tokens(name)

    best_place: GooglePlaceRecord | None = None
    best_score = 0

    for place in places:
        score = 0
        place_digits = _digits(place.phone)
        if target_digits and place_digits and target_digits == place_digits:
            score += 5
        overlap = len(target_tokens & _name_tokens(place.name))
        score += overlap * 2
        same_phone = bool(target_digits and target_digits == place_digits)
        if score > best_score and (overlap >= 1 or same_phone):
            best_score = score
            best_place = place

    return best_place
