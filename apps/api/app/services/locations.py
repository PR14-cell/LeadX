import uuid

from sqlalchemy.orm import Session

from app.models.core import Location
from app.repositories import locations as location_repo
from app.repositories import practices as practice_repo
from app.schemas.location import LocationCreate, LocationPage, LocationRead, LocationUpdate


class LocationError(Exception):
    """Base exception for location operations."""


class LocationNotFoundError(LocationError):
    """Location record was not found."""


class PracticeNotFoundError(LocationError):
    """Linked practice was not found."""


def _location_to_read(location: Location) -> LocationRead:
    return LocationRead(
        id=location.id,
        practice_id=location.practice_id,
        facility_name=location.facility_name,
        normalized_name=location.normalized_name,
        address_line_1=location.address_line_1,
        address_line_2=location.address_line_2,
        normalized_address=location.normalized_address,
        city=location.city,
        state=location.state,
        zip_code=location.zip_code,
        county=location.county,
        country=location.country,
        latitude=location.latitude,
        longitude=location.longitude,
        phone=location.phone,
        normalized_phone=location.normalized_phone,
        fax=location.fax,
        email=location.email,
        website_url=location.website_url,
        facility_type=location.facility_type,
        status=location.status,
        first_discovered_at=location.first_discovered_at,
        last_researched_at=location.last_researched_at,
        last_verified_at=location.last_verified_at,
        created_at=location.created_at,
        updated_at=location.updated_at,
    )


def get_location(session: Session, location_id: uuid.UUID) -> LocationRead:
    loc = location_repo.get_location(session, location_id)
    if not loc:
        raise LocationNotFoundError(f"Location '{location_id}' was not found.")
    return _location_to_read(loc)


def list_locations(
    session: Session,
    *,
    practice_id: uuid.UUID | None = None,
    city: str | None = None,
    state: str | None = None,
    zip_code: str | None = None,
    facility_type: str | None = None,
    search: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> LocationPage:
    locations, total = location_repo.list_locations(
        session,
        practice_id=practice_id,
        city=city,
        state=state,
        zip_code=zip_code,
        facility_type=facility_type,
        search=search,
        limit=limit,
        offset=offset,
    )
    return LocationPage(
        items=[_location_to_read(loc) for loc in locations],
        total=total,
        limit=limit,
        offset=offset,
    )


def create_location(
    session: Session,
    payload: LocationCreate,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> LocationRead:
    practice = practice_repo.get_practice(session, payload.practice_id)
    if not practice:
        raise PracticeNotFoundError(f"Practice '{payload.practice_id}' was not found.")

    values = payload.model_dump()
    location = location_repo.create_location(
        session,
        practice_id=payload.practice_id,
        values=values,
    )

    location_repo.add_location_audit_event(
        session,
        action="location.create",
        location_id=location.id,
        actor_user_id=actor_user_id,
        details=(
            f"Created facility '{location.facility_name}' for practice '{practice.practice_name}'."
        ),
    )
    session.flush()

    return _location_to_read(location)


def update_location(
    session: Session,
    location_id: uuid.UUID,
    payload: LocationUpdate,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> LocationRead:
    loc = location_repo.get_location(session, location_id)
    if not loc:
        raise LocationNotFoundError(f"Location '{location_id}' was not found.")

    update_dict = payload.model_dump(exclude_unset=True)
    updated = location_repo.update_location(session, loc, update_dict)

    location_repo.add_location_audit_event(
        session,
        action="location.update",
        location_id=loc.id,
        actor_user_id=actor_user_id,
        details="Updated facility details.",
    )
    session.flush()

    return _location_to_read(updated)


def archive_location(
    session: Session,
    location_id: uuid.UUID,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> None:
    loc = location_repo.get_location(session, location_id)
    if not loc:
        raise LocationNotFoundError(f"Location '{location_id}' was not found.")

    location_repo.archive_location(session, loc)
    location_repo.add_location_audit_event(
        session,
        action="location.archive",
        location_id=loc.id,
        actor_user_id=actor_user_id,
        details="Archived facility location.",
    )
    session.flush()
