import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import AuditEvent, Location, Practice, PracticeSpecialty, Specialty

PracticeSort = Literal["practice_name", "created_at", "updated_at", "first_discovered_at"]


def get_practice(session: Session, practice_id: uuid.UUID) -> Practice | None:
    statement = (
        select(Practice)
        .options(selectinload(Practice.specialties))
        .where(Practice.id == practice_id)
    )
    return session.scalar(statement)


def list_practices(
    session: Session,
    *,
    search: str | None,
    specialty_id: uuid.UUID | None,
    location_id: uuid.UUID | None,
    verification_status: str | None,
    status: str | None,
    limit: int,
    offset: int,
    sort_by: PracticeSort,
    sort_order: Literal["asc", "desc"],
) -> tuple[Sequence[Practice], int]:
    statement = select(Practice)
    if search:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        statement = statement.where(
            or_(
                Practice.practice_name.ilike(pattern, escape="\\"),
                Practice.legal_business_name.ilike(pattern, escape="\\"),
                Practice.dba_name.ilike(pattern, escape="\\"),
            )
        )
    if specialty_id is not None:
        matching_practices = select(PracticeSpecialty.practice_id).where(
            PracticeSpecialty.specialty_id == specialty_id
        )
        statement = statement.where(Practice.id.in_(matching_practices))
    if location_id is not None:
        matching_practices = select(Location.practice_id).where(Location.id == location_id)
        statement = statement.where(Practice.id.in_(matching_practices))
    if verification_status is not None:
        statement = statement.where(Practice.verification_status == verification_status)
    if status is not None:
        statement = statement.where(Practice.status == status)

    total = (
        session.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    )
    sort_column = getattr(Practice, sort_by)
    order_expression = sort_column.asc() if sort_order == "asc" else sort_column.desc()
    statement = (
        statement.options(selectinload(Practice.specialties))
        .order_by(order_expression, Practice.id.asc())
        .offset(offset)
        .limit(limit)
    )
    return session.scalars(statement).unique().all(), total


def specialty_ids_exist(session: Session, specialty_ids: Sequence[uuid.UUID]) -> bool:
    if not specialty_ids:
        return True
    found = set(session.scalars(select(Specialty.id).where(Specialty.id.in_(set(specialty_ids)))))
    return found == set(specialty_ids)


def create_practice(
    session: Session, values: dict[str, object], specialty_ids: Sequence[uuid.UUID]
) -> Practice:
    practice = Practice(**values)
    practice.specialties = [
        PracticeSpecialty(specialty_id=specialty_id, is_primary=index == 0)
        for index, specialty_id in enumerate(specialty_ids)
    ]
    session.add(practice)
    session.flush()
    return get_practice(session, practice.id) or practice


def find_duplicate_practice(
    session: Session,
    *,
    normalized_name: str,
    normalized_domain: str | None,
    normalized_phone: str | None,
    exclude_id: uuid.UUID | None = None,
) -> Practice | None:
    statement = select(Practice)
    if exclude_id is not None:
        statement = statement.where(Practice.id != exclude_id)
    duplicate_conditions = []
    if normalized_domain:
        duplicate_conditions.append(Practice.normalized_domain == normalized_domain)
    if normalized_phone:
        duplicate_conditions.append(
            (Practice.normalized_name == normalized_name)
            & (Practice.normalized_phone == normalized_phone)
        )
    elif not normalized_domain:
        duplicate_conditions.append(
            (Practice.normalized_name == normalized_name)
            & Practice.normalized_domain.is_(None)
            & Practice.normalized_phone.is_(None)
        )
    if not duplicate_conditions:
        return None
    return session.scalar(statement.where(or_(*duplicate_conditions)).limit(1))


def update_practice(
    session: Session,
    practice: Practice,
    values: dict[str, object],
    specialty_ids: Sequence[uuid.UUID] | None,
) -> Practice:
    for field, value in values.items():
        setattr(practice, field, value)
    if specialty_ids is not None:
        session.execute(
            delete(PracticeSpecialty).where(PracticeSpecialty.practice_id == practice.id)
        )
        session.flush()
        session.add_all(
            PracticeSpecialty(
                practice_id=practice.id,
                specialty_id=specialty_id,
                is_primary=index == 0,
            )
            for index, specialty_id in enumerate(specialty_ids)
        )
        session.expire(practice, ["specialties"])
    session.flush()
    return get_practice(session, practice.id) or practice


def add_practice_audit_event(
    session: Session,
    *,
    action: str,
    practice_id: uuid.UUID,
    actor_user_id: uuid.UUID | None = None,
) -> None:
    session.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action=action,
            target_type="practice",
            target_id=str(practice_id),
            occurred_at=datetime.now(UTC),
            outcome="success",
            details="Practice record changed.",
        )
    )
