import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Employee, Location, Person, Practice, Provider
from app.services.normalization import normalize_name, normalize_profile_url


@dataclass(frozen=True)
class DuplicateMatch:
    entity_id: uuid.UUID
    confidence: float
    reasons: tuple[str, ...]


def find_provider_candidates(
    session: Session, *, npi: str | None, profile_url: str | None
) -> list[DuplicateMatch]:
    matches: dict[uuid.UUID, DuplicateMatch] = {}
    normalized_profile = normalize_profile_url(profile_url)
    if npi:
        provider = session.scalar(select(Provider).where(Provider.npi == npi))
        if provider:
            matches[provider.id] = DuplicateMatch(provider.id, 1.0, ("npi_exact",))
    if normalized_profile:
        provider = session.scalar(
            select(Provider)
            .join(Person, Provider.person_id == Person.id)
            .where(Person.professional_profile_url == normalized_profile)
        )
        if provider:
            matches[provider.id] = DuplicateMatch(provider.id, 0.99, ("profile_url_exact",))
    return sorted(matches.values(), key=lambda item: (-item.confidence, str(item.entity_id)))


def find_practice_candidates(
    session: Session,
    *,
    normalized_name: str | None = None,
    normalized_domain: str | None = None,
    normalized_phone: str | None = None,
    normalized_address: str | None = None,
) -> list[DuplicateMatch]:
    reasons_by_id: dict[uuid.UUID, list[str]] = {}
    scores: dict[str, float] = {
        "domain_exact": 0.97,
        "phone_exact": 0.94,
        "address_exact": 0.91,
        "name_exact": 0.78,
    }
    queries = (
        (normalized_domain, Practice.normalized_domain, "domain_exact"),
        (normalized_phone, Practice.normalized_phone, "phone_exact"),
        (normalized_name, Practice.normalized_name, "name_exact"),
    )
    for value, column, reason in queries:
        if value:
            for practice_id in session.scalars(select(Practice.id).where(column == value)):
                reasons_by_id.setdefault(practice_id, []).append(reason)
    if normalized_address:
        address_query = select(Location.practice_id).where(
            Location.normalized_address == normalized_address
        )
        for practice_id in session.scalars(address_query.distinct()):
            reasons_by_id.setdefault(practice_id, []).append("address_exact")
    return sorted(
        (
            DuplicateMatch(
                entity_id=entity_id,
                confidence=max(scores[reason] for reason in reasons),
                reasons=tuple(sorted(reasons)),
            )
            for entity_id, reasons in reasons_by_id.items()
        ),
        key=lambda item: (-item.confidence, str(item.entity_id)),
    )


def find_employee_candidates(
    session: Session,
    *,
    practice_id: uuid.UUID,
    full_name: str,
    job_title: str,
    profile_url: str | None = None,
) -> list[DuplicateMatch]:
    normalized_profile = normalize_profile_url(profile_url)
    normalized_person = normalize_name(full_name)
    normalized_title = normalize_name(job_title)
    query = (
        select(Employee)
        .join(Person, Employee.person_id == Person.id)
        .where(
            Employee.practice_id == practice_id,
            Person.normalized_name == normalized_person,
            Employee.normalized_title == normalized_title,
        )
    )
    matches: list[DuplicateMatch] = []
    for employee in session.scalars(query):
        if normalized_profile and employee.person.professional_profile_url == normalized_profile:
            matches.append(
                DuplicateMatch(employee.id, 0.99, ("name_practice_title", "profile_url_exact"))
            )
        else:
            matches.append(DuplicateMatch(employee.id, 0.9, ("name_practice_title",)))
    return sorted(matches, key=lambda item: (-item.confidence, str(item.entity_id)))
