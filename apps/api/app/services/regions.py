"""Complete country, region metadata, geographic bounding boxes, and address validation."""

from __future__ import annotations

import re

COUNTRY_NAMES: dict[str, str] = {
    "US": "United States",
    "CA": "Canada",
    "UK": "United Kingdom",
    "AU": "Australia",
    "IN": "India",
    "ALL": "Global",
}

REGIONS_BY_COUNTRY: dict[str, dict[str, str]] = {
    "US": {
        "AL": "Alabama",
        "AK": "Alaska",
        "AZ": "Arizona",
        "AR": "Arkansas",
        "CA": "California",
        "CO": "Colorado",
        "CT": "Connecticut",
        "DE": "Delaware",
        "DC": "District of Columbia",
        "FL": "Florida",
        "GA": "Georgia",
        "HI": "Hawaii",
        "ID": "Idaho",
        "IL": "Illinois",
        "IN": "Indiana",
        "IA": "Iowa",
        "KS": "Kansas",
        "KY": "Kentucky",
        "LA": "Louisiana",
        "ME": "Maine",
        "MD": "Maryland",
        "MA": "Massachusetts",
        "MI": "Michigan",
        "MN": "Minnesota",
        "MS": "Mississippi",
        "MO": "Missouri",
        "MT": "Montana",
        "NE": "Nebraska",
        "NV": "Nevada",
        "NH": "New Hampshire",
        "NJ": "New Jersey",
        "NM": "New Mexico",
        "NY": "New York",
        "NC": "North Carolina",
        "ND": "North Dakota",
        "OH": "Ohio",
        "OK": "Oklahoma",
        "OR": "Oregon",
        "PA": "Pennsylvania",
        "PR": "Puerto Rico",
        "RI": "Rhode Island",
        "SC": "South Carolina",
        "SD": "South Dakota",
        "TN": "Tennessee",
        "TX": "Texas",
        "UT": "Utah",
        "VT": "Vermont",
        "VA": "Virginia",
        "WA": "Washington",
        "WV": "West Virginia",
        "WI": "Wisconsin",
        "WY": "Wyoming",
    },
    "CA": {
        "AB": "Alberta",
        "BC": "British Columbia",
        "MB": "Manitoba",
        "NB": "New Brunswick",
        "NL": "Newfoundland and Labrador",
        "NT": "Northwest Territories",
        "NS": "Nova Scotia",
        "NU": "Nunavut",
        "ON": "Ontario",
        "PE": "Prince Edward Island",
        "QC": "Quebec",
        "SK": "Saskatchewan",
        "YT": "Yukon",
    },
    "UK": {
        "ENG": "England",
        "LDN": "London",
        "EE": "East of England",
        "EM": "East Midlands",
        "NE": "North East England",
        "NW": "North West England",
        "SE": "South East England",
        "SW": "South West England",
        "WM": "West Midlands",
        "YH": "Yorkshire and the Humber",
        "NIR": "Northern Ireland",
        "SCT": "Scotland",
        "WLS": "Wales",
    },
    "AU": {
        "ACT": "Australian Capital Territory",
        "NSW": "New South Wales",
        "NT": "Northern Territory",
        "QLD": "Queensland",
        "SA": "South Australia",
        "TAS": "Tasmania",
        "VIC": "Victoria",
        "WA": "Western Australia",
    },
    "IN": {
        "AN": "Andaman and Nicobar Islands",
        "AP": "Andhra Pradesh",
        "AR": "Arunachal Pradesh",
        "AS": "Assam",
        "BR": "Bihar",
        "CH": "Chandigarh",
        "CG": "Chhattisgarh",
        "DN": "Dadra and Nagar Haveli and Daman and Diu",
        "DL": "Delhi NCR",
        "GA": "Goa",
        "GJ": "Gujarat",
        "HR": "Haryana",
        "HP": "Himachal Pradesh",
        "JK": "Jammu and Kashmir",
        "JH": "Jharkhand",
        "KA": "Karnataka",
        "KL": "Kerala",
        "LA": "Ladakh",
        "LD": "Lakshadweep",
        "MP": "Madhya Pradesh",
        "MH": "Maharashtra",
        "MN": "Manipur",
        "ML": "Meghalaya",
        "MZ": "Mizoram",
        "NL": "Nagaland",
        "OD": "Odisha",
        "PY": "Puducherry",
        "PB": "Punjab",
        "RJ": "Rajasthan",
        "SK": "Sikkim",
        "TN": "Tamil Nadu",
        "TG": "Telangana",
        "TR": "Tripura",
        "UP": "Uttar Pradesh",
        "UK": "Uttarakhand",
        "WB": "West Bengal",
    },
}


def resolve_country_name(country_code: str) -> str:
    """Return full country name for display and search queries."""
    return COUNTRY_NAMES.get(country_code.strip().upper(), country_code.strip().upper())


def resolve_region_name(country_code: str, state_code: str) -> str | None:
    """Resolve a region/state/province code to its full name."""
    cc = normalize_country_code(country_code or "US")
    sc = (state_code or "ALL").strip().upper()
    if not sc or sc == "ALL":
        return None
    country_regions = REGIONS_BY_COUNTRY.get(cc, {})
    return country_regions.get(sc, sc)


# Bounding rectangles (low_lat, low_lng, high_lat, high_lng), each <= 180° longitude span
COUNTRY_BOUNDS: dict[str, tuple[float, float, float, float]] = {
    "US": (18.8, -179.2, 71.5, -65.2),
    "CA": (41.6, -141.0, 70.0, -52.6),
    "UK": (49.8, -8.7, 60.9, 1.8),
    "AU": (-43.7, 112.9, -10.5, 153.7),
    "IN": (6.7, 68.1, 35.6, 97.4),
}

US_STATE_BOUNDS: dict[str, tuple[float, float, float, float]] = {
    "AL": (30.1, -88.5, 35.1, -84.8),
    "AK": (51.1, -179.2, 71.5, -129.9),
    "AZ": (31.3, -114.9, 37.1, -109.0),
    "AR": (33.0, -94.7, 36.6, -89.6),
    "CA": (32.5, -124.5, 42.1, -114.1),
    "CO": (36.9, -109.1, 41.1, -102.0),
    "CT": (40.9, -73.8, 42.1, -71.7),
    "DE": (38.4, -75.8, 39.9, -75.0),
    "DC": (38.75, -77.15, 39.05, -76.85),
    "FL": (24.4, -87.7, 31.1, -79.9),
    "GA": (30.3, -85.7, 35.1, -80.8),
    "HI": (18.8, -160.3, 22.4, -154.7),
    "ID": (41.9, -117.3, 49.1, -111.0),
    "IL": (36.9, -91.6, 42.6, -87.0),
    "IN": (37.7, -88.2, 41.8, -84.7),
    "IA": (40.3, -96.7, 43.6, -90.1),
    "KS": (36.9, -102.1, 40.1, -94.5),
    "KY": (36.4, -89.6, 39.2, -81.9),
    "LA": (28.9, -94.1, 33.1, -88.8),
    "ME": (43.0, -71.1, 47.5, -66.9),
    "MD": (37.9, -79.5, 39.8, -75.0),
    "MA": (41.2, -73.6, 42.9, -69.8),
    "MI": (41.6, -90.5, 48.3, -82.3),
    "MN": (43.4, -97.3, 49.4, -89.4),
    "MS": (30.1, -91.7, 35.1, -88.0),
    "MO": (35.9, -95.8, 40.7, -89.0),
    "MT": (44.3, -116.1, 49.1, -104.0),
    "NE": (39.9, -104.1, 43.1, -95.3),
    "NV": (35.0, -120.1, 42.1, -114.0),
    "NH": (42.6, -72.6, 45.4, -70.6),
    "NJ": (38.9, -75.6, 41.4, -73.8),
    "NM": (31.3, -109.1, 37.1, -103.0),
    "NY": (40.45, -79.8, 45.05, -71.8),
    "NC": (33.8, -84.4, 36.6, -75.4),
    "ND": (45.9, -104.1, 49.1, -96.5),
    "OH": (38.4, -84.9, 42.0, -80.5),
    "OK": (33.6, -103.1, 37.1, -94.4),
    "OR": (41.9, -124.7, 46.3, -116.4),
    "PA": (39.7, -80.6, 42.3, -74.6),
    "PR": (17.8, -68.0, 18.6, -65.2),
    "RI": (41.1, -71.9, 42.1, -71.1),
    "SC": (32.0, -83.4, 35.3, -78.5),
    "SD": (42.4, -104.1, 46.0, -96.4),
    "TN": (34.9, -90.4, 36.7, -81.6),
    "TX": (25.8, -106.7, 36.6, -93.5),
    "UT": (36.9, -114.1, 42.1, -109.0),
    "VT": (42.7, -73.5, 45.1, -71.4),
    "VA": (36.5, -83.7, 39.5, -75.2),
    "WA": (45.5, -124.9, 49.1, -116.9),
    "WV": (37.1, -82.7, 40.7, -77.7),
    "WI": (42.4, -92.9, 47.1, -86.2),
    "WY": (40.9, -111.1, 45.1, -104.0),
}

_COUNTRY_ALIASES: dict[str, str] = {
    "GB": "UK",
    "GBR": "UK",
    "UNITED KINGDOM": "UK",
    "USA": "US",
    "UNITED STATES": "US",
    "UNITED STATES OF AMERICA": "US",
    "CANADA": "CA",
    "AUSTRALIA": "AU",
    "INDIA": "IN",
}

_FOREIGN_COUNTRY_INDICATORS: dict[str, tuple[str, ...]] = {
    "IN": (", india", " india", "chandigarh", "punjab", "haryana", "mohali", "sahibzada"),
    "CA": (", canada",),
    "UK": (", united kingdom", ", uk"),
    "AU": (", australia",),
    "US": (", usa", ", united states"),
}


def normalize_country_code(raw: str | None) -> str:
    val = (raw or "").strip().upper()
    if not val:
        return ""
    return _COUNTRY_ALIASES.get(val, val)


def resolve_location_bounds(
    country_code: str, state_code: str | None = None
) -> tuple[float, float, float, float] | None:
    """Return (low_lat, low_lng, high_lat, high_lng) bounding rectangle for country/state."""
    cc = normalize_country_code(country_code)
    sc = (state_code or "").strip().upper()
    if cc == "US" and sc and sc != "ALL":
        box = US_STATE_BOUNDS.get(sc[:2])
        if box:
            return box
    return COUNTRY_BOUNDS.get(cc)


def infer_country_from_address(
    formatted_address: str | None, *, phone: str | None = None
) -> str | None:
    """Best-effort country inference from formatted address tail / dialing format."""
    raw_addr = (formatted_address or "").strip()
    addr_low = f" {raw_addr.lower()}"
    if raw_addr:
        # Check unambiguous trailing US ZIP + USA first so US streets named 'India St' pass
        if re.search(
            r",\s*[A-Z]{2}\s+\d{5}(?:-\d{4})?(?:,\s*(?:USA|United States))?\s*$",
            raw_addr,
        ):
            return "US"
        if re.search(r",\s*india\s*$", addr_low) or re.search(
            r"\b(?:chandigarh|punjab|haryana|mohali|karnataka|maharashtra|delhi)\b.{0,20}\b\d{6}\b",
            addr_low,
        ):
            return "IN"
        for code, markers in _FOREIGN_COUNTRY_INDICATORS.items():
            if any(addr_low.endswith(m) or f"{m}," in addr_low for m in markers):
                return code
    clean_phone = (phone or "").strip()
    if clean_phone.startswith("+91") or (
        re.match(r"^0[6-9]\d{4}\s*\d{5}$", clean_phone)
    ):
        return "IN"
    return None


def extract_state_code_from_address(country_code: str, formatted_address: str | None) -> str | None:
    """Extract sub-national code like 'NY' from formatted address strings."""
    if not formatted_address:
        return None
    cc = normalize_country_code(country_code)
    valid_codes = set(REGIONS_BY_COUNTRY.get(cc, {}))
    if not valid_codes:
        return None
    if cc == "US":
        m_zip = re.search(
            r",\s*([A-Z]{2})\s+\d{5}(?:-\d{4})?(?:,\s*(?:USA|United States))?\s*$",
            formatted_address,
        )
        if m_zip and m_zip.group(1).upper() in valid_codes:
            return m_zip.group(1).upper()
    # Match ', NY 10032' or ', NY' patterns from right to left, skipping credentials
    ignore_tokens = {"MD", "DO", "NP", "PA"} if cc != "US" else set()
    matches = re.finditer(r",\s*([A-Z]{2,3})(?:\s+\d{4,6}|\s*,|\s*$)", formatted_address)
    for m in reversed(list(matches)):
        cand = m.group(1).upper()
        if cand in valid_codes and cand not in ignore_tokens:
            return cand
    return None


def state_matches_requested(
    country_code: str,
    candidate_state: str | None,
    requested_states: list[str],
    *,
    formatted_address: str | None = None,
) -> bool:
    """Verify a candidate region/address belongs to requested_states unless 'ALL'."""
    req_norm = [s.strip().upper() for s in requested_states if s and s.strip()]
    if not req_norm or "ALL" in req_norm:
        return True

    cc = normalize_country_code(country_code)
    # Google Places returns 'England' / 'ENG' for English sub-regions (LDN, NW, SE, etc.)
    uk_english_regions = {"LDN", "EE", "EM", "NE", "NW", "SE", "SW", "WM", "YH"}
    region_map = REGIONS_BY_COUNTRY.get(cc, {})
    name_to_code = {name.lower(): code for code, name in region_map.items()}
    accepted_codes: set[str] = set()
    for s in req_norm:
        mapped = name_to_code.get(s.lower(), s)
        accepted_codes.add(mapped)
        if cc == "UK" and mapped in uk_english_regions:
            accepted_codes.add("ENG")

    raw_cand = (candidate_state or "").strip()
    if raw_cand:
        cand_upper = raw_cand.upper()
        if cc == "UK" and cand_upper in {"UK", "GB"}:
            return True
        cand_mapped = name_to_code.get(raw_cand.lower(), cand_upper)
        return cand_mapped in accepted_codes

    extracted = extract_state_code_from_address(cc, formatted_address)
    if extracted:
        return extracted in accepted_codes

    # Check if full state name appears in formatted address for non-abbreviated strings
    if formatted_address:
        addr_low = formatted_address.lower()
        for code, full_name in region_map.items():
            if code not in accepted_codes and re.search(
                rf",\s*{re.escape(full_name.lower())}\b", addr_low
            ):
                return False
    return True
