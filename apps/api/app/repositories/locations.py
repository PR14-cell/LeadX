import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models.core import Location
from app.models.research import ResearchSubject
from app.models.security import AuditEvent
from app.services.normalization import normalize_address, normalize_name, normalize_phone


def get_location(session: Session, location_id: uuid.UUID) -> Location | None:
    statement = (
        select(Location)
        .options(selectinload(Location.practice))
        .where(Location.id == location_id)
    )
    return session.scalar(statement)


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
) -> tuple[Sequence[Location], int]:
    statement = select(Location).options(selectinload(Location.practice))

    if practice_id is not None:
        statement = statement.where(Location.practice_id == practice_id)
    if city is not None:
        statement = statement.where(Location.city.ilike(f"%{city}%"))
    if state is not None:
        statement = statement.where(Location.state == state.upper())
    if zip_code is not None:
        statement = statement.where(Location.zip_code.startswith(zip_code))
    if facility_type is not None:
        statement = statement.where(Location.facility_type == facility_type)
    if search:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        statement = statement.where(
            or_(
                Location.facility_name.ilike(pattern, escape="\\"),
                Location.address_line_1.ilike(pattern, escape="\\"),
                Location.city.ilike(pattern, escape="\\"),
            )
        )

    total = (
        session.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    )
    statement = statement.order_by(Location.created_at.desc()).offset(offset).limit(limit)
    return session.scalars(statement).all(), total


def create_location(
    session: Session,
    *,
    practice_id: uuid.UUID,
    values: dict[str, Any],
) -> Location:
    facility_name = str(values["facility_name"]).strip()
    normalized_name = normalize_name(facility_name)
    addr1 = str(values["address_line_1"]).strip()
    addr2 = str(values["address_line_2"]).strip() if values.get("address_line_2") else None
    city = str(values["city"]).strip()
    state = str(values["state"]).strip().upper()
    zip_code = str(values["zip_code"]).strip()

    normalized_addr = normalize_address(addr1, addr2, city, state, zip_code)
    normalized_p = normalize_phone(values.get("phone"))

    now = datetime.now(UTC)
    location = Location(
        practice_id=practice_id,
        facility_name=facility_name,
        normalized_name=normalized_name,
        address_line_1=addr1,
        address_line_2=addr2,
        normalized_address=normalized_addr,
        city=city,
        state=state,
        zip_code=zip_code,
        county=values.get("county"),
        country=values.get("country", "US"),
        latitude=values.get("latitude"),
        longitude=values.get("longitude"),
        phone=values.get("phone"),
        normalized_phone=normalized_p,
        fax=values.get("fax"),
        email=values.get("email"),
        website_url=values.get("website_url"),
        facility_type=values.get("facility_type"),
        status="active",
        first_discovered_at=now,
    )
    session.add(location)
    session.flush()

    # Automatically register as research subject
    subject = ResearchSubject(
        entity_type="location",
        location_id=location.id,
    )
    session.add(subject)
    session.flush()

    return get_location(session, location.id) or location


def update_location(
    session: Session,
    location: Location,
    values: dict[str, Any],
) -> Location:
    for key, value in values.items():
        if value is not None:
            if key == "facility_name":
                location.facility_name = value.strip()
                location.normalized_name = normalize_name(value.strip())
            elif key == "phone":
                location.phone = value
                location.normalized_phone = normalize_phone(value)
            elif key == "state":
                location.state = value.strip().upper()
            else:
                setattr(location, key, value)

    # Recalculate normalized address if address parts changed
    if any(k in values for k in ["address_line_1", "address_line_2", "city", "state", "zip_code"]):
        location.normalized_address = normalize_address(
            location.address_line_1,
            location.address_line_2,
            location.city,
            location.state,
            location.zip_code,
        )

    session.flush()
    return get_location(session, location.id) or location


def archive_location(session: Session, location: Location) -> None:
    location.status = "archived"
    session.flush()


def add_location_audit_event(
    session: Session,
    *,
    action: str,
    location_id: uuid.UUID,
    actor_user_id: uuid.UUID | None = None,
    details: str = "Location record changed.",
) -> None:
    session.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action=action,
            target_type="location",
            target_id=str(location_id),
            occurred_at=datetime.now(UTC),
            outcome="success",
            details=details,
        )
    )
