"""Public clinical registry helpers (CMS Care Compare, UK CQC, taxonomy aliases)."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import httpx

from app.services import outbound_guard
from app.services.google_maps import GooglePlaceRecord

logger = logging.getLogger(__name__)
_CARE_COMPARE_COOLDOWN_UNTIL: float = 0.0
_CARE_COMPARE_FORBIDDEN_COOLDOWN_SEC: float = 3600.0

_TAXONOMY_ALIASES: dict[str, list[str]] = {
    "primary care": ["Family Medicine", "Internal Medicine"],
    "medspa": ["Dermatology", "Plastic and Reconstructive Surgery"],
    "med spa": ["Dermatology", "Plastic and Reconstructive Surgery"],
    "dental": ["Dentist", "General Practice"],
    "ent": ["Otolaryngology"],
    "obgyn": ["Obstetrics & Gynecology"],
    "ob/gyn": ["Obstetrics & Gynecology"],
    "urgent care": ["Urgent Care", "Emergency Medicine"],
    "mental health": ["Psychiatry", "Clinical Psychologist"],
    "pt": ["Physical Therapist"],
    "physical therapy": ["Physical Therapist"],
    "eye care": ["Optometrist", "Ophthalmology"],
}


def resolve_cms_taxonomies(category: str) -> list[str]:
    """Return expanded CMS NPPES taxonomy query candidates for a specialty label."""
    clean = category.strip()
    key = re.sub(r"\s+", " ", clean.lower())
    if key in _TAXONOMY_ALIASES:
        return _TAXONOMY_ALIASES[key]
    return [clean]


async def fetch_care_compare_group_counts(
    *,
    state: str | None,
    city: str | None,
    client: httpx.AsyncClient,
    timeout: float = 3.0,
) -> dict[str, int]:
    """Query public CMS Care Compare Doctors & Clinicians dataset for group member counts."""
    global _CARE_COMPARE_COOLDOWN_UNTIL
    if not state or state == "ALL" or len(state) != 2:
        return {}
    if time.monotonic() < _CARE_COMPARE_COOLDOWN_UNTIL:
        return {}

    url = "https://data.cms.gov/provider-data/api/1/datastore/query/mj5m-pzi6/0"
    params: dict[str, Any] = {
        "limit": 40,
        "offset": 0,
        "conditions[0][property]": "state",
        "conditions[0][value]": state.upper(),
        "conditions[0][operator]": "=",
    }
    if city:
        params["conditions[1][property]"] = "citytown"
        params["conditions[1][value]"] = city.upper()
        params["conditions[1][operator]"] = "="

    try:
        resp = await outbound_guard.guarded_async_request(
            client, "GET", url, params=params, timeout=timeout
        )
        if resp.status_code in {401, 403}:
            _CARE_COMPARE_COOLDOWN_UNTIL = time.monotonic() + _CARE_COMPARE_FORBIDDEN_COOLDOWN_SEC
            logger.info(
                "CMS Care Compare returned HTTP %s; pausing optional lookups for 1h.",
                resp.status_code,
            )
            return {}
        if resp.status_code != 200:
            return {}
        data = resp.json()
        rows = data.get("results", [])
        counts: dict[str, int] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            org = str(row.get("org_nm") or "").strip().lower()
            mem_raw = row.get("num_org_mem")
            if org and str(mem_raw).isdigit():
                val = int(mem_raw)
                counts[org] = max(counts.get(org, 0), val)
        return counts
    except Exception as exc:
        logger.debug("CMS Care Compare lookup skipped: %s", type(exc).__name__)
        return {}


async def fetch_uk_cqc_places(
    *,
    city: str | None,
    category: str,
    max_results: int = 10,
    client: httpx.AsyncClient,
    timeout: float = 3.5,
) -> list[GooglePlaceRecord]:
    """Fetch public UK Care Quality Commission (CQC) locations when querying UK."""
    url = "https://api.cqc.org.uk/public/v1/locations"
    params: dict[str, Any] = {"perPage": min(max(max_results, 5), 25), "page": 1}
    if city:
        params["town"] = city

    try:
        resp = await outbound_guard.guarded_async_request(
            client,
            "GET",
            url,
            params=params,
            headers={"Accept": "application/json"},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return []
        locations = resp.json().get("locations", [])
        out: list[GooglePlaceRecord] = []
        cat_token = category.lower().split()[0] if category else ""
        for item in locations:
            if not isinstance(item, dict):
                continue
            name = str(item.get("locationName") or "").strip()
            if not name:
                continue
            if cat_token and cat_token not in name.lower():
                continue
            postcode = str(item.get("postalCode") or "").strip() or None
            loc_id = str(item.get("locationId") or len(out))
            out.append(
                GooglePlaceRecord(
                    place_id=f"cqc_{loc_id}",
                    name=name,
                    formatted_address=", ".join(
                        p for p in [city, postcode, "United Kingdom"] if p
                    ),
                    city=city,
                    state="UK",
                    country="UK",
                    postal_code=postcode,
                    business_status="OPERATIONAL",
                    google_maps_url=(
                        f"https://www.cqc.org.uk/location/{loc_id}" if loc_id else None
                    ),
                )
            )
            if len(out) >= max_results:
                break
        return out
    except Exception as exc:
        logger.debug("UK CQC directory lookup skipped: %s", type(exc).__name__)
        return []
