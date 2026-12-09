import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models.core import (
    Person,
    Provider,
    ProviderAffiliation,
    ProviderSpecialty,
)
from app.models.research import ResearchSubject
from app.models.security import AuditEvent
from app.services.normalization import normalize_name


def get_provider(session: Session, provider_id: uuid.UUID) -> Provider | None:
    statement = (
        select(Provider)
        .options(
            selectinload(Provider.person),
            selectinload(Provider.affiliations).selectinload(ProviderAffiliation.practice),
            selectinload(Provider.affiliations).selectinload(ProviderAffiliation.location),
            selectinload(Provider.specialties).selectinload(ProviderSpecialty.specialty),
        )
        .where(Provider.id == provider_id)
    )
    return session.scalar(statement)


def get_provider_by_npi(session: Session, npi: str) -> Provider | None:
    statement = (
        select(Provider)
        .options(
            selectinload(Provider.person),
            selectinload(Provider.affiliations).selectinload(ProviderAffiliation.practice),
            selectinload(Provider.affiliations).selectinload(ProviderAffiliation.location),
            selectinload(Provider.specialties).selectinload(ProviderSpecialty.specialty),
        )
        .where(Provider.npi == npi)
    )
    return session.scalar(statement)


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
) -> tuple[Sequence[Provider], int]:
    statement = select(Provider).options(
        selectinload(Provider.person),
        selectinload(Provider.affiliations),
        selectinload(Provider.specialties).selectinload(ProviderSpecialty.specialty),
    )

    if npi is not None:
        statement = statement.where(Provider.npi == npi.strip())
    if specialty is not None:
        statement = statement.where(Provider.primary_specialty.ilike(f"%{specialty}%"))
    if taxonomy_code is not None:
        statement = statement.where(Provider.taxonomy_code == taxonomy_code.strip())
    if status is not None:
        statement = statement.where(Provider.status == status)
    if practice_id is not None:
        matching_providers = select(ProviderAffiliation.provider_id).where(
            ProviderAffiliation.practice_id == practice_id
        )
        statement = statement.where(Provider.id.in_(matching_providers))
    if search:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        statement = statement.join(Provider.person).where(
            or_(
                Person.full_name.ilike(pattern, escape="\\"),
                Provider.npi.ilike(pattern, escape="\\"),
                Provider.primary_specialty.ilike(pattern, escape="\\"),
                Provider.credentials.ilike(pattern, escape="\\"),
            )
        )

    total = (
        session.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    )
    statement = statement.order_by(Provider.created_at.desc()).offset(offset).limit(limit)
    return session.scalars(statement).all(), total


def create_provider(
    session: Session,
    *,
    person_values: dict[str, Any],
    provider_values: dict[str, Any],
    specialty_ids: Sequence[uuid.UUID] | None = None,
) -> Provider:
    first_name = str(person_values["first_name"]).strip()
    raw_middle = person_values.get("middle_name")
    middle_name = str(raw_middle).strip() if raw_middle else None
    last_name = str(person_values["last_name"]).strip()
    if middle_name:
        full_name = f"{first_name} {middle_name} {last_name}"
    else:
        full_name = f"{first_name} {last_name}"
    normalized_name = normalize_name(full_name)

    person = Person(
        first_name=first_name,
        middle_name=middle_name,
        last_name=last_name,
        full_name=full_name,
        normalized_name=normalized_name,
        professional_profile_url=person_values.get("professional_profile_url"),
        alternate_profile_urls=person_values.get("alternate_profile_urls", []),
    )
    session.add(person)
    session.flush()

    now = datetime.now(UTC)
    provider = Provider(
        person_id=person.id,
        npi=str(provider_values["npi"]).strip(),
        credentials=provider_values.get("credentials"),
        taxonomy_code=provider_values.get("taxonomy_code"),
        primary_specialty=provider_values.get("primary_specialty"),
        professional_status=provider_values.get("professional_status", "active"),
        gender=provider_values.get("gender"),
        education_training=provider_values.get("education_training", []),
        public_contact_details=provider_values.get("public_contact_details", {}),
        status="active",
        first_discovered_at=now,
    )

    if specialty_ids:
        provider.specialties = [
            ProviderSpecialty(specialty_id=s_id, is_primary=index == 0)
            for index, s_id in enumerate(specialty_ids)
        ]

    session.add(provider)
    session.flush()

    # Automatically register as research subject
    subject = ResearchSubject(
        entity_type="provider",
        provider_id=provider.id,
    )
    session.add(subject)
    session.flush()

    return get_provider(session, provider.id) or provider


def update_provider(
    session: Session,
    provider: Provider,
    values: dict[str, Any],
    specialty_ids: Sequence[uuid.UUID] | None = None,
) -> Provider:
    for key, value in values.items():
        if value is not None:
            setattr(provider, key, value)

    if specialty_ids is not None:
        session.execute(
            delete(ProviderSpecialty).where(ProviderSpecialty.provider_id == provider.id)
        )
        session.flush()
        session.add_all(
            ProviderSpecialty(
                provider_id=provider.id,
                specialty_id=s_id,
                is_primary=index == 0,
            )
            for index, s_id in enumerate(specialty_ids)
        )
        session.expire(provider, ["specialties"])

    session.flush()
    return get_provider(session, provider.id) or provider


def create_affiliation(
    session: Session,
    *,
    provider_id: uuid.UUID,
    values: dict[str, Any],
) -> ProviderAffiliation:
    affiliation = ProviderAffiliation(
        provider_id=provider_id,
        practice_id=values["practice_id"],
        location_id=values.get("location_id"),
        role=values.get("role"),
        specialty=values.get("specialty"),
        start_date=values.get("start_date"),
        end_date=values.get("end_date"),
        is_primary=values.get("is_primary", False),
        verification_status=values.get("verification_status", "unverified"),
        evidence_summary=values.get("evidence_summary"),
    )
    session.add(affiliation)
    session.flush()
    statement = (
        select(ProviderAffiliation)
        .options(
            selectinload(ProviderAffiliation.practice),
            selectinload(ProviderAffiliation.location),
        )
        .where(ProviderAffiliation.id == affiliation.id)
    )
    return session.scalar(statement) or affiliation


def list_affiliations(
    session: Session,
    *,
    provider_id: uuid.UUID | None = None,
    practice_id: uuid.UUID | None = None,
) -> Sequence[ProviderAffiliation]:
    statement = select(ProviderAffiliation).options(
        selectinload(ProviderAffiliation.practice),
        selectinload(ProviderAffiliation.location),
    )
    if provider_id is not None:
        statement = statement.where(ProviderAffiliation.provider_id == provider_id)
    if practice_id is not None:
        statement = statement.where(ProviderAffiliation.practice_id == practice_id)
    return session.scalars(statement).all()


def add_provider_audit_event(
    session: Session,
    *,
    action: str,
    provider_id: uuid.UUID,
    actor_user_id: uuid.UUID | None = None,
    details: str = "Provider record changed.",
) -> None:
    session.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action=action,
            target_type="provider",
            target_id=str(provider_id),
            occurred_at=datetime.now(UTC),
            outcome="success",
            details=details,
        )
    )
