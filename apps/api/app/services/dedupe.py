import re
from typing import Any

from app.services import entity_resolution


def _merge_lead_dicts(primary: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    """Merge non-empty fields from duplicate into the retained primary record."""
    merged = {**primary}
    fill_fields = (
        "provider_name",
        "npi_status",
        "email",
        "email_mx_valid",
        "website_url",
        "google_maps_url",
        "doximity_url",
        "healthgrades_url",
        "yelp_url",
        "linkedin_url",
        "facebook_url",
        "instagram_url",
        "twitter_url",
        "detected_portal",
        "rating",
        "reviews_count",
        "address",
        "postal_code",
        "phone",
        "primary_phone",
        "crm_notes",
        "follow_up_date",
    )
    for field in fill_fields:
        if not merged.get(field) and incoming.get(field):
            merged[field] = incoming[field]
    if (
        (not merged.get("outreach_status") or merged.get("outreach_status") == "new")
        and incoming.get("outreach_status")
        and incoming.get("outreach_status") != "new"
    ):
        merged["outreach_status"] = incoming["outreach_status"]
    merged_tags = list(
        dict.fromkeys([*(merged.get("crm_tags") or []), *(incoming.get("crm_tags") or [])])
    )
    if merged_tags:
        merged["crm_tags"] = merged_tags
    if (
        (not merged.get("npi") or merged.get("npi") == "Unmatched")
        and incoming.get("npi")
        and incoming.get("npi") != "Unmatched"
    ):
        merged["npi"] = incoming["npi"]
    for list_field in ("external_verified_sources", "data_quality_issues"):
        comb = [*(merged.get(list_field) or []), *(incoming.get(list_field) or [])]
        if comb:
            seen_j: set[str] = set()
            deduped_l: list[Any] = []
            for entry in comb:
                k = str(entry)
                if k not in seen_j:
                    seen_j.add(k)
                    deduped_l.append(entry)
            merged[list_field] = deduped_l

    merged_ev = merged.get("field_evidence")
    incoming_ev = incoming.get("field_evidence")
    if isinstance(merged_ev, dict) or isinstance(incoming_ev, dict):
        combined_ev: dict[str, Any] = dict(incoming_ev) if isinstance(incoming_ev, dict) else {}
        if isinstance(merged_ev, dict):
            combined_ev.update(merged_ev)
        merged["field_evidence"] = combined_ev

    # Combine unique emails and EHRs
    combined_emails = list(
        dict.fromkeys([*(merged.get("emails") or []), *(incoming.get("emails") or [])])
    )
    if combined_emails:
        merged["emails"] = combined_emails
        if not merged.get("email"):
            merged["email"] = combined_emails[0]

    combined_ehr = list(
        dict.fromkeys([*(merged.get("detected_ehr") or []), *(incoming.get("detected_ehr") or [])])
    )
    if combined_ehr:
        merged["detected_ehr"] = combined_ehr

    raw_aff = [
        *(merged.get("_affiliated_providers") or []),
        *(incoming.get("_affiliated_providers") or []),
    ]
    if raw_aff:
        seen_aff: dict[str, dict[str, Any]] = {}
        for ap in raw_aff:
            if isinstance(ap, dict) and ap.get("npi"):
                seen_aff.setdefault(str(ap["npi"]), ap)
        merged["_affiliated_providers"] = list(seen_aff.values())

    if (incoming.get("users_count") or 0) > (merged.get("users_count") or 0):
        merged["users_count"] = incoming["users_count"]
    return merged


def _normalize_director_name(provider_name: str | None) -> str:
    raw = re.sub(r"\([^)]*\)", "", (provider_name or "")).strip().lower()
    raw = re.sub(r"\b(?:md|do|dds|dmd|np|pa|pa-c|pharmd|dr)\b", "", raw)
    tokens = re.findall(r"[a-z]+", raw)
    return " ".join(tokens)


def deduplicate_records_with_resolution(
    records: list[dict[str, Any]],
    *,
    dedupe_shared_directors: bool = False,
) -> tuple[
    list[dict[str, Any]],
    int,
    list[str],
    list[tuple[dict[str, Any], dict[str, Any], list[str]]],
    list[tuple[dict[str, Any], dict[str, Any], entity_resolution.EntityResolutionResult]],
]:
    """Deduplicate via multi-signal resolution and capture ambiguous pairs for AI/queue review."""
    kept: list[dict[str, Any]] = []
    duplicates_removed = 0
    reasons: list[str] = []
    duplicate_pairs: list[tuple[dict[str, Any], dict[str, Any], list[str]]] = []
    ambiguous_pairs: list[
        tuple[dict[str, Any], dict[str, Any], entity_resolution.EntityResolutionResult]
    ] = []

    for candidate in records:
        matched_idx: int | None = None
        matched_sigs: list[str] = []

        cand_director = (
            _normalize_director_name(candidate.get("provider_name"))
            if dedupe_shared_directors
            else ""
        )
        cand_dom = entity_resolution.extract_owned_domain(candidate.get("website_url"))
        cand_city = (candidate.get("city") or "").strip().lower()

        for idx, existing in enumerate(kept):
            decision = entity_resolution.evaluate_lead_pair(existing, candidate)
            if decision.disposition == "merge" and len(decision.matched_signals) >= 2:
                matched_idx = idx
                matched_sigs = list(decision.matched_signals)
                break
            if decision.disposition == "ambiguous":
                ambiguous_pairs.append((existing, candidate, decision))
            if (
                dedupe_shared_directors
                and cand_director
                and decision.disposition != "separate"
            ):
                ex_director = _normalize_director_name(existing.get("provider_name"))
                ex_dom = entity_resolution.extract_owned_domain(existing.get("website_url"))
                ex_city = (existing.get("city") or "").strip().lower()
                if ex_director and ex_director == cand_director and (
                    (cand_dom and ex_dom and cand_dom == ex_dom)
                    or (cand_city and ex_city and cand_city == ex_city)
                ):
                    matched_idx = idx
                    matched_sigs = ["shared_director"]
                    break

        if matched_idx is not None:
            duplicates_removed += 1
            duplicate_pairs.append((kept[matched_idx], candidate, matched_sigs))
            kept[matched_idx] = _merge_lead_dicts(kept[matched_idx], candidate)
            label = candidate.get("facility_name") or candidate.get("name") or "Record"
            reasons.append(f"{label} ({'+'.join(matched_sigs)})")
        else:
            kept.append(candidate)

    return kept, duplicates_removed, reasons, duplicate_pairs, ambiguous_pairs


def deduplicate_records_with_pairs(
    records: list[dict[str, Any]],
    *,
    dedupe_shared_directors: bool = False,
) -> tuple[
    list[dict[str, Any]],
    int,
    list[str],
    list[tuple[dict[str, Any], dict[str, Any], list[str]]],
]:
    """Deduplicate leads via double validation and emit matched duplicate pairs."""
    kept, removed, reasons, pairs, _ = deduplicate_records_with_resolution(
        records, dedupe_shared_directors=dedupe_shared_directors
    )
    return kept, removed, reasons, pairs


def deduplicate_records(
    records: list[dict[str, Any]],
    *,
    dedupe_shared_directors: bool = False,
) -> tuple[list[dict[str, Any]], int, list[str]]:
    """Deduplicate leads using double validation (>= 2 signals, or optional shared director)."""
    kept, removed, reasons, _ = deduplicate_records_with_pairs(
        records, dedupe_shared_directors=dedupe_shared_directors
    )
    return kept, removed, reasons
