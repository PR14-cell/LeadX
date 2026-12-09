import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Practice
from app.repositories import practices as practice_repository
from app.repositories.practices import PracticeSort
from app.schemas.practice import PracticeCreate, PracticePage, PracticeRead, PracticeUpdate
from app.services.normalization import normalize_domain, normalize_name, normalize_phone


class PracticeServiceError(Exception):
    pass


class PracticeNotFoundError(PracticeServiceError):
    pass


class DuplicatePracticeError(PracticeServiceError):
    pass


class InvalidPracticeError(PracticeServiceError):
    pass


def _to_read(practice: Practice) -> PracticeRead:
    values = {column.name: getattr(practice, column.name) for column in Practice.__table__.columns}
    values["specialty_ids"] = [link.specialty_id for link in practice.specialties]
    return PracticeRead.model_validate(values)


def _ensure_specialties(session: Session, specialty_ids: Sequence[uuid.UUID]) -> None:
    if len(set(specialty_ids)) != len(specialty_ids):
        raise InvalidPracticeError("specialty_ids must not contain duplicates")
    if not practice_repository.specialty_ids_exist(session, specialty_ids):
        raise InvalidPracticeError("One or more specialty IDs do not exist")


def _normalized_values(
    *, practice_name: str, website_url: str | None, main_phone: str | None
) -> dict[str, str | None]:
    normalized_name = normalize_name(practice_name)
    if not normalized_name:
        raise InvalidPracticeError("practice_name must contain letters or numbers")
    return {
        "normalized_name": normalized_name,
        "normalized_domain": normalize_domain(website_url),
        "normalized_phone": normalize_phone(main_phone),
    }


def _raise_if_duplicate(
    session: Session,
    *,
    values: dict[str, object],
    exclude_id: uuid.UUID | None = None,
) -> None:
    duplicate = practice_repository.find_duplicate_practice(
        session,
        normalized_name=str(values["normalized_name"]),
        normalized_domain=values.get("normalized_domain") or None,
        normalized_phone=values.get("normalized_phone") or None,
        exclude_id=exclude_id,
    )
    if duplicate is not None:
        raise DuplicatePracticeError("A matching practice already exists")


def get_practice(session: Session, practice_id: uuid.UUID) -> PracticeRead:
    practice = practice_repository.get_practice(session, practice_id)
    if practice is None:
        raise PracticeNotFoundError("Practice not found")
    return _to_read(practice)


def list_practices(
    session: Session,
    *,
    search: str | None = None,
    specialty_id: uuid.UUID | None = None,
    location_id: uuid.UUID | None = None,
    verification_status: str | None = None,
    status: str | None = "active",
    limit: int = 20,
    offset: int = 0,
    sort_by: PracticeSort = "updated_at",
    sort_order: Literal["asc", "desc"] = "desc",
) -> PracticePage:
    practices, total = practice_repository.list_practices(
        session,
        search=search,
        specialty_id=specialty_id,
        location_id=location_id,
        verification_status=verification_status,
        status=status,
        limit=limit,
        offset=offset,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    return PracticePage(
        items=[_to_read(practice) for practice in practices],
        total=total,
        limit=limit,
        offset=offset,
    )


def create_practice(
    session: Session,
    payload: PracticeCreate,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> PracticeRead:
    supplied = payload.model_dump(
        exclude={"specialty_ids", "normalized_name", "normalized_domain", "normalized_phone"}
    )
    normalized = _normalized_values(
        practice_name=str(supplied["practice_name"]),
        website_url=supplied.get("website_url"),
        main_phone=supplied.get("main_phone"),
    )
    values = {**supplied, **normalized}
    specialty_ids = payload.specialty_ids
    _ensure_specialties(session, specialty_ids)
    _raise_if_duplicate(session, values=values)
    try:
        practice = practice_repository.create_practice(session, values, specialty_ids)
        practice_repository.add_practice_audit_event(
            session,
            action="practice.created",
            practice_id=practice.id,
            actor_user_id=actor_user_id,
        )
        session.flush()
    except IntegrityError as error:
        session.rollback()
        raise DuplicatePracticeError("A matching practice already exists") from error
    return _to_read(practice)


def update_practice(
    session: Session,
    practice_id: uuid.UUID,
    payload: PracticeUpdate,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> PracticeRead:
    practice = practice_repository.get_practice(session, practice_id)
    if practice is None:
        raise PracticeNotFoundError("Practice not found")
    changes = payload.model_dump(exclude_unset=True)
    specialty_ids = changes.pop("specialty_ids", None)
    _ensure_specialties(session, specialty_ids or [])
    merged = {
        "practice_name": changes.get("practice_name", practice.practice_name),
        "website_url": changes.get("website_url", practice.website_url),
        "main_phone": changes.get("main_phone", practice.main_phone),
    }
    normalized = _normalized_values(**merged)
    values = {**changes, **normalized}
    _raise_if_duplicate(session, values=values, exclude_id=practice.id)
    try:
        updated = practice_repository.update_practice(session, practice, values, specialty_ids)
        practice_repository.add_practice_audit_event(
            session,
            action="practice.updated",
            practice_id=practice.id,
            actor_user_id=actor_user_id,
        )
        session.flush()
    except IntegrityError as error:
        session.rollback()
        raise DuplicatePracticeError("A matching practice already exists") from error
    return _to_read(updated)


def archive_practice(
    session: Session,
    practice_id: uuid.UUID,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> None:
    practice = practice_repository.get_practice(session, practice_id)
    if practice is None:
        raise PracticeNotFoundError("Practice not found")
    if practice.status != "archived":
        practice.status = "archived"
        practice.updated_at = datetime.now(UTC)
        practice_repository.add_practice_audit_event(
            session,
            action="practice.archived",
            practice_id=practice.id,
            actor_user_id=actor_user_id,
        )
        session.flush()
