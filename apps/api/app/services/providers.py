import uuid

from sqlalchemy.orm import Session

from app.models.core import Provider, ProviderAffiliation
from app.repositories import practices as practice_repo
from app.repositories import providers as provider_repo
from app.schemas.employee import PersonRead
from app.schemas.provider import (
    ProviderAffiliationCreate,
    ProviderAffiliationRead,
    ProviderCreate,
    ProviderPage,
    ProviderRead,
    ProviderUpdate,
    SpecialtyRead,
)


class ProviderError(Exception):
    """Base exception for provider operations."""


class ProviderNotFoundError(ProviderError):
    """Provider record not found."""


class DuplicateNPIError(ProviderError):
    """A provider with this NPI already exists."""


class AffiliationTargetNotFoundError(ProviderError):
    """Practice or location for affiliation was not found."""


def _affiliation_to_read(aff: ProviderAffiliation) -> ProviderAffiliationRead:
    return ProviderAffiliationRead(
        id=aff.id,
        provider_id=aff.provider_id,
        practice_id=aff.practice_id,
        practice_name=aff.practice.practice_name if aff.practice else None,
        location_id=aff.location_id,
        facility_name=aff.location.facility_name if aff.location else None,
        role=aff.role,
        specialty=aff.specialty,
        start_date=aff.start_date,
        end_date=aff.end_date,
        is_primary=aff.is_primary,
        verification_status=aff.verification_status,
        evidence_summary=aff.evidence_summary,
    )


def _provider_to_read(provider: Provider) -> ProviderRead:
    person_read = PersonRead(
        id=provider.person.id,
        first_name=provider.person.first_name,
        middle_name=provider.person.middle_name,
        last_name=provider.person.last_name,
        full_name=provider.person.full_name,
        professional_profile_url=provider.person.professional_profile_url,
        alternate_profile_urls=provider.person.alternate_profile_urls or [],
    )

    affiliations_read = [_affiliation_to_read(a) for a in provider.affiliations]

    specialties_read = [
        SpecialtyRead(
            id=ps.specialty.id,
            canonical_name=ps.specialty.canonical_name,
            normalized_name=ps.specialty.normalized_name,
            category=ps.specialty.category,
            is_active=ps.specialty.is_active,
        )
        for ps in provider.specialties
        if ps.specialty
    ]

    return ProviderRead(
        id=provider.id,
        person_id=provider.person_id,
        person=person_read,
        npi=provider.npi,
        credentials=provider.credentials,
        taxonomy_code=provider.taxonomy_code,
        primary_specialty=provider.primary_specialty,
        professional_status=provider.professional_status,
        gender=provider.gender,
        education_training=provider.education_training or [],
        public_contact_details=provider.public_contact_details or {},
        status=provider.status,
        affiliations=affiliations_read,
        specialties=specialties_read,
        first_discovered_at=provider.first_discovered_at,
        last_researched_at=provider.last_researched_at,
        last_verified_at=provider.last_verified_at,
        created_at=provider.created_at,
        updated_at=provider.updated_at,
    )


def get_provider(session: Session, provider_id: uuid.UUID) -> ProviderRead:
    provider = provider_repo.get_provider(session, provider_id)
    if not provider:
        raise ProviderNotFoundError(f"Provider '{provider_id}' was not found.")
    return _provider_to_read(provider)


def get_provider_by_npi(session: Session, npi: str) -> ProviderRead:
    provider = provider_repo.get_provider_by_npi(session, npi.strip())
    if not provider:
        raise ProviderNotFoundError(f"Provider with NPI '{npi}' was not found.")
    return _provider_to_read(provider)


def list_providers(
    session: Session,
    *,
    search: str | None = None,
    npi: str | None = None,
    specialty: str | None = None,
    taxonomy_code: str | None = None,
    status: str | None = "active",
    practice_id: uuid.UUID | None = None,
    limit: int = 20,
    offset: int = 0,
) -> ProviderPage:
    providers, total = provider_repo.list_providers(
        session,
        search=search,
        npi=npi,
        specialty=specialty,
        taxonomy_code=taxonomy_code,
        status=status,
        practice_id=practice_id,
        limit=limit,
        offset=offset,
    )
    return ProviderPage(
        items=[_provider_to_read(p) for p in providers],
        total=total,
        limit=limit,
        offset=offset,
    )


def create_provider(
    session: Session,
    payload: ProviderCreate,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> ProviderRead:
    existing = provider_repo.get_provider_by_npi(session, payload.npi)
    if existing:
        raise DuplicateNPIError(f"Provider with NPI '{payload.npi}' already exists.")

    person_dict = payload.person.model_dump()
    provider_dict = payload.model_dump(exclude={"person", "specialty_ids"})

    provider = provider_repo.create_provider(
        session,
        person_values=person_dict,
        provider_values=provider_dict,
        specialty_ids=payload.specialty_ids,
    )

    provider_repo.add_provider_audit_event(
        session,
        action="provider.create",
        provider_id=provider.id,
        actor_user_id=actor_user_id,
        details=f"Created provider '{provider.person.full_name}' (NPI: {provider.npi}).",
    )
    session.flush()

    return _provider_to_read(provider)


def update_provider(
    session: Session,
    provider_id: uuid.UUID,
    payload: ProviderUpdate,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> ProviderRead:
    provider = provider_repo.get_provider(session, provider_id)
    if not provider:
        raise ProviderNotFoundError(f"Provider '{provider_id}' was not found.")

    update_dict = payload.model_dump(exclude_unset=True, exclude={"specialty_ids"})
    updated = provider_repo.update_provider(
        session,
        provider,
        update_dict,
        specialty_ids=payload.specialty_ids,
    )

    provider_repo.add_provider_audit_event(
        session,
        action="provider.update",
        provider_id=provider.id,
        actor_user_id=actor_user_id,
        details="Updated provider details.",
    )
    session.flush()

    return _provider_to_read(updated)


def add_affiliation(
    session: Session,
    provider_id: uuid.UUID,
    payload: ProviderAffiliationCreate,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> ProviderAffiliationRead:
    provider = provider_repo.get_provider(session, provider_id)
    if not provider:
        raise ProviderNotFoundError(f"Provider '{provider_id}' was not found.")

    practice = practice_repo.get_practice(session, payload.practice_id)
    if not practice:
        raise AffiliationTargetNotFoundError(f"Practice '{payload.practice_id}' was not found.")

    aff = provider_repo.create_affiliation(
        session,
        provider_id=provider_id,
        values=payload.model_dump(),
    )

    provider_repo.add_provider_audit_event(
        session,
        action="provider.affiliation_added",
        provider_id=provider_id,
        actor_user_id=actor_user_id,
        details=f"Affiliated with practice '{practice.practice_name}'.",
    )
    session.flush()

    return _affiliation_to_read(aff)


def list_affiliations(
    session: Session,
    provider_id: uuid.UUID,
) -> list[ProviderAffiliationRead]:
    provider = provider_repo.get_provider(session, provider_id)
    if not provider:
        raise ProviderNotFoundError(f"Provider '{provider_id}' was not found.")
    affs = provider_repo.list_affiliations(session, provider_id=provider_id)
    return [_affiliation_to_read(a) for a in affs]

