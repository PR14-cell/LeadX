import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.core import Location, Person, Practice
from app.models.research import ResearchCacheEntry, ResearchHistory, ResearchSource, ResearchSubject
from app.repositories import practices as practice_repo
from app.repositories import providers as provider_repo
from app.schemas.npi import (
    NPIImportRequest,
    NPIImportResponse,
    NPIRecord,
    NPISearchRequest,
    NPISearchResponse,
)
from app.services import outbound_guard, secrets_vault
from app.services.normalization import normalize_address, normalize_name, normalize_phone
from app.services.outbound import OutboundPolicyError, validate_outbound_url_syntax
from app.services.secrets_vault import sanitize_error_message

CMS_API_URL = "https://npiregistry.cms.hhs.gov/api/"
SOURCE_NAME = "CMS NPI Registry"


class NPIError(Exception):
    """Base exception for NPI operations."""


class NPIRegistryAPIError(NPIError):
    """CMS NPI API returned an error or failed to connect."""


class NPINotFoundError(NPIError):
    """NPI number was not found in CMS registry."""


def ensure_cms_source(session: Session) -> ResearchSource:
    """Ensure the CMS NPI Registry research source row exists."""
    statement = select(ResearchSource).where(ResearchSource.name == SOURCE_NAME)
    source = session.scalar(statement)
    if not source:
        source = ResearchSource(
            name=SOURCE_NAME,
            source_type="api",
            base_domain="npiregistry.cms.hhs.gov",
            source_category="government_registry",
            access_method="rest_api",
            terms_reference="https://npiregistry.cms.hhs.gov/api/api-demo",
            requests_per_minute=240,
            max_concurrency=4,
            request_timeout_seconds=10,
            max_response_bytes=2_000_000,
            enabled=True,
            health_status="healthy",
        )
        session.add(source)
        session.flush()
    return source


def parse_cms_raw_record(item: dict[str, Any]) -> NPIRecord:
    """Parse a single raw CMS JSON dictionary into a typed NPIRecord."""
    npi_num = str(item.get("number", ""))
    enumeration_type = item.get("enumeration_type", "")
    is_org = enumeration_type == "NPI-2"
    basic = item.get("basic", {})

    first_name = basic.get("first_name")
    last_name = basic.get("last_name")
    middle_name = basic.get("middle_name")
    credential = basic.get("credential")
    org_name = basic.get("organization_name")

    if is_org:
        display_name = org_name or f"Organization NPI {npi_num}"
    else:
        name_parts = [p for p in [first_name, middle_name, last_name] if p]
        display_name = " ".join(name_parts) if name_parts else f"Provider NPI {npi_num}"
        if credential:
            display_name = f"{display_name}, {credential}"

    taxonomies = item.get("taxonomies", [])
    primary_tax = next((t for t in taxonomies if t.get("primary")), None)
    if not primary_tax and taxonomies:
        primary_tax = taxonomies[0]

    primary_tax_code = primary_tax.get("code") if primary_tax else None
    primary_specialty = primary_tax.get("desc") if primary_tax else None

    auth_parts = [
        basic.get("authorized_official_first_name"),
        basic.get("authorized_official_last_name"),
    ]
    auth_name = " ".join(p.strip() for p in auth_parts if isinstance(p, str) and p.strip()) or None
    auth_title = basic.get("authorized_official_title_or_position")

    return NPIRecord(
        npi=npi_num,
        entity_type="Organization" if is_org else "Individual",
        is_organization=is_org,
        display_name=display_name,
        first_name=first_name,
        last_name=last_name,
        middle_name=middle_name,
        organization_name=org_name,
        credential=credential,
        authorized_official_name=auth_name,
        authorized_official_title=auth_title,
        gender=basic.get("gender"),
        status=basic.get("status"),
        enumeration_date=basic.get("enumeration_date"),
        last_updated=basic.get("last_updated"),
        primary_taxonomy_code=primary_tax_code,
        primary_specialty=primary_specialty,
        taxonomies=taxonomies,
        addresses=item.get("addresses", []),
        practice_locations=item.get("practice_locations", []),
    )


def cross_reference_record(session: Session, record: NPIRecord) -> NPIRecord:
    """Check whether this NPI record already matches an entity in the local database."""
    if not record.is_organization:
        # Check providers by exact NPI
        provider = provider_repo.get_provider_by_npi(session, record.npi)
        if provider:
            record.local_match_type = "provider"
            record.local_entity_id = provider.id
            record.local_match_confidence = 1.0
            return record

        # Check by normalized full name
        if record.first_name and record.last_name:
            full_name = f"{record.first_name} {record.last_name}"
            norm_name = normalize_name(full_name)
            statement = select(Person).where(Person.normalized_name == norm_name).limit(1)
            person = session.scalar(statement)
            if person and person.provider:
                record.local_match_type = "provider"
                record.local_entity_id = person.provider.id
                record.local_match_confidence = 0.85
                return record
    else:
        # Check practices by name or NPI
        if record.organization_name:
            norm_org = normalize_name(record.organization_name)
            statement = select(Practice).where(Practice.normalized_name == norm_org).limit(1)
            practice = session.scalar(statement)
            if practice:
                record.local_match_type = "practice"
                record.local_entity_id = practice.id
                record.local_match_confidence = 0.90
                return record

    return record


async def query_cms_registry(
    params: dict[str, str],
    *,
    client: httpx.AsyncClient | None = None,
    timeout: float = 10.0,
    base_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Execute raw HTTP GET request to CMS NPI Registry."""
    query_params = {"version": "2.1", **params}
    target_url = (base_url or CMS_API_URL).strip()
    try:
        target_url = validate_outbound_url_syntax(target_url, allow_http=False)
    except OutboundPolicyError as error:
        raise NPIRegistryAPIError(str(error)) from error
    headers: dict[str, str] = {}
    if api_key and api_key.strip():
        clean = api_key.strip()
        headers["Authorization"] = f"Bearer {clean}"
        headers["X-API-Key"] = clean

    should_close = False
    http_client = client
    if http_client is None:
        http_client = httpx.AsyncClient(timeout=timeout)
        should_close = True

    try:
        response = await outbound_guard.guarded_async_request(
            http_client,
            "GET",
            target_url,
            params=query_params,
            headers=headers,
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, outbound_guard.CircuitOpenError) as error:
        safe_err = sanitize_error_message(str(error), api_key)
        raise NPIRegistryAPIError(f"CMS NPI Registry API request failed: {safe_err}") from error
    finally:
        if should_close:
            await http_client.aclose()


async def verify_cms_registry(
    base_url: str | None = None,
    api_key: str | None = None,
    *,
    timeout: float = 8.0,
) -> tuple[bool, str]:
    """Test live connectivity against the configured CMS NPPES API endpoint."""
    target_url = (base_url or CMS_API_URL).strip()
    try:
        target_url = validate_outbound_url_syntax(target_url, allow_http=False)
    except OutboundPolicyError as exc:
        return False, f"CMS API URL rejected: {exc}"
    try:
        data = await query_cms_registry(
            {"limit": "1", "state": "IL", "city": "Chicago"},
            timeout=timeout,
            base_url=target_url,
            api_key=api_key,
        )
        results = data.get("results")
        if isinstance(results, list):
            return True, f"CMS NPPES API verified ({len(results)} sample record returned)."
        errors = data.get("Errors")
        if isinstance(errors, list) and errors:
            desc = errors[0].get("description") if isinstance(errors[0], dict) else str(errors[0])
            return False, f"CMS API rejected query: {desc}"
        return False, "Endpoint responded, but did not return CMS NPPES 'results' JSON."
    except Exception as exc:
        return False, f"CMS NPPES API error: {sanitize_error_message(str(exc), api_key)[:200]}"


async def search_npi(
    session: Session,
    request: NPISearchRequest,
    settings: Settings,
    *,
    client: httpx.AsyncClient | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> NPISearchResponse:
    """Search the CMS NPI Registry with cross-referencing and caching."""
    cms_source = ensure_cms_source(session)

    # Build query parameters
    query_dict: dict[str, str] = {"limit": str(request.limit)}
    if request.npi:
        query_dict["number"] = request.npi
    if request.first_name:
        query_dict["first_name"] = request.first_name
    if request.last_name:
        query_dict["last_name"] = request.last_name
    if request.organization_name:
        query_dict["organization_name"] = request.organization_name
    if request.city:
        query_dict["city"] = request.city
    if request.state:
        query_dict["state"] = request.state
    if request.postal_code:
        query_dict["postal_code"] = request.postal_code
    if request.specialty:
        query_dict["taxonomy_description"] = request.specialty

    cached = False
    raw_results: list[dict[str, Any]] = []

    # Check cache if not bypassed
    if not request.bypass_cache and request.npi:
        # Check if we have an existing cache entry for this NPI
        cache_stmt = (
            select(ResearchCacheEntry)
            .where(
                ResearchCacheEntry.source_id == cms_source.id,
                ResearchCacheEntry.source_record_id == request.npi,
                ResearchCacheEntry.expires_at > datetime.now(UTC),
            )
            .limit(1)
        )
        cache_entry = session.scalar(cache_stmt)
        if cache_entry and isinstance(cache_entry.payload, dict):
            cached = True
            raw_results = cache_entry.payload.get("results", [])

    if not raw_results:
        # Live query honoring custom CMS endpoint/key configured in private vault
        effective = secrets_vault.resolve_effective_secrets(settings)
        api_data = await query_cms_registry(
            query_dict,
            client=client,
            timeout=float(settings.research_request_timeout_seconds),
            base_url=effective.cms_npi_url,
            api_key=effective.cms_npi_api_key,
        )
        api_errors = api_data.get("Errors")
        if api_errors:
            raise NPIRegistryAPIError(f"CMS NPI Registry query error: {str(api_errors)[:200]}")
        raw_results = api_data.get("results", [])

    # Parse and cross-reference
    parsed_records: list[NPIRecord] = []
    for item in raw_results:
        rec = parse_cms_raw_record(item)
        rec = cross_reference_record(session, rec)
        parsed_records.append(rec)

    # Record search history
    now = datetime.now(UTC)
    history = ResearchHistory(
        query_text=f"NPI Search: {request.npi or request.last_name or request.organization_name}",
        normalized_query=normalize_name(
            f"{request.npi or ''} {request.last_name or ''} {request.organization_name or ''}"
        ),
        filters=query_dict,
        user_id=actor_user_id,
        searched_at=now,
        records_found=len(parsed_records),
        cache_hits=1 if cached else 0,
        source_requests=0 if cached else 1,
        research_status="completed",
    )
    session.add(history)
    session.flush()

    return NPISearchResponse(
        success=True,
        cached=cached,
        count=len(parsed_records),
        results=parsed_records,
    )


async def lookup_npi(
    session: Session,
    npi: str,
    settings: Settings,
    *,
    client: httpx.AsyncClient | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> NPIRecord:
    """Fetch single NPI record by 10-digit number."""
    req = NPISearchRequest(npi=npi.strip(), limit=1)
    search_resp = await search_npi(
        session, req, settings, client=client, actor_user_id=actor_user_id
    )
    if not search_resp.results:
        raise NPINotFoundError(f"NPI '{npi}' was not found in CMS registry.")
    return search_resp.results[0]


async def import_npi_record(
    session: Session,
    payload: NPIImportRequest,
    settings: Settings,
    *,
    client: httpx.AsyncClient | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> NPIImportResponse:
    """Import an NPI record directly into local database as a Provider or Practice."""
    record = await lookup_npi(session, payload.npi, settings, client=client)

    now = datetime.now(UTC)
    if not record.is_organization:
        # 1. Import as Provider
        existing = provider_repo.get_provider_by_npi(session, record.npi)
        if existing:
            # Already exists - if practice_id provided, affiliate
            if payload.practice_id:
                provider_repo.create_affiliation(
                    session,
                    provider_id=existing.id,
                    values={
                        "practice_id": payload.practice_id,
                        "role": record.credential or "Physician",
                        "specialty": record.primary_specialty,
                        "verification_status": "verified",
                        "evidence_summary": f"Imported via CMS NPI #{record.npi}",
                    },
                )
                session.flush()
            return NPIImportResponse(
                success=True,
                entity_type="provider",
                entity_id=existing.id,
                npi=record.npi,
                display_name=record.display_name,
                message=f"Provider '{record.display_name}' already exists in database.",
            )

        # Create new Provider + Person
        first_name = record.first_name or "Unknown"
        last_name = record.last_name or "Provider"
        person_values = {
            "first_name": first_name,
            "middle_name": record.middle_name,
            "last_name": last_name,
        }
        provider_values = {
            "npi": record.npi,
            "credentials": record.credential,
            "taxonomy_code": record.primary_taxonomy_code,
            "primary_specialty": record.primary_specialty,
            "professional_status": "active",
            "gender": record.gender,
        }
        new_provider = provider_repo.create_provider(
            session,
            person_values=person_values,
            provider_values=provider_values,
        )

        # If practice_id provided, affiliate
        if payload.practice_id:
            provider_repo.create_affiliation(
                session,
                provider_id=new_provider.id,
                values={
                    "practice_id": payload.practice_id,
                    "role": record.credential or "Physician",
                    "specialty": record.primary_specialty,
                    "verification_status": "verified",
                    "evidence_summary": f"Imported & verified via CMS NPI Registry #{record.npi}",
                },
            )

        provider_repo.add_provider_audit_event(
            session,
            action="provider.npi_import",
            provider_id=new_provider.id,
            actor_user_id=actor_user_id,
            details=f"Imported from CMS NPI Registry (NPI {record.npi}).",
        )
        session.flush()

        return NPIImportResponse(
            success=True,
            entity_type="provider",
            entity_id=new_provider.id,
            npi=record.npi,
            display_name=record.display_name,
            message=f"Successfully imported provider '{record.display_name}'.",
        )

    else:
        # 2. Import as Practice & Location
        org_name = record.organization_name or record.display_name
        norm_name = normalize_name(org_name)

        # Extract address and phone
        primary_addr = next(
            (a for a in record.addresses if a.get("address_purpose") == "LOCATION"), None
        )
        if not primary_addr and record.addresses:
            primary_addr = record.addresses[0]

        phone = primary_addr.get("telephone_number") if primary_addr else None
        norm_phone = normalize_phone(phone)

        # Create Practice
        practice = Practice(
            practice_name=org_name,
            normalized_name=norm_name,
            main_phone=phone,
            normalized_phone=norm_phone,
            verification_status="verified",
            status="active",
            first_discovered_at=now,
            last_verified_at=now,
        )
        session.add(practice)
        session.flush()

        # Create Location if address available
        if primary_addr:
            addr1 = primary_addr.get("address_1") or "Main Address"
            city = primary_addr.get("city") or "Unknown"
            state = primary_addr.get("state") or "US"
            postal = str(primary_addr.get("postal_code") or "00000")[:5]
            norm_addr = normalize_address(addr1, city, state, postal)

            loc = Location(
                practice_id=practice.id,
                facility_name=f"{org_name} - Primary Facility",
                normalized_name=normalize_name(f"{org_name} Primary Facility"),
                address_line_1=addr1,
                address_line_2=primary_addr.get("address_2"),
                normalized_address=norm_addr,
                city=city,
                state=state[:2].upper(),
                zip_code=postal,
                country="US",
                phone=phone,
                normalized_phone=norm_phone,
                status="active",
                first_discovered_at=now,
            )
            session.add(loc)
            session.flush()

        # Register practice as research subject
        subject = ResearchSubject(
            entity_type="practice",
            practice_id=practice.id,
        )
        session.add(subject)

        practice_repo.add_practice_audit_event(
            session,
            action="practice.npi_import",
            practice_id=practice.id,
            actor_user_id=actor_user_id,
        )
        session.flush()

        return NPIImportResponse(
            success=True,
            entity_type="practice",
            entity_id=practice.id,
            npi=record.npi,
            display_name=org_name,
            message=f"Successfully imported practice '{org_name}'.",
        )
