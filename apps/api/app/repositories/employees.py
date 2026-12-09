import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models.core import Employee, Person
from app.models.security import AuditEvent
from app.services.normalization import normalize_name


def get_employee(session: Session, employee_id: uuid.UUID) -> Employee | None:
    statement = (
        select(Employee)
        .options(
            selectinload(Employee.person),
            selectinload(Employee.practice),
            selectinload(Employee.location),
        )
        .where(Employee.id == employee_id)
    )
    return session.scalar(statement)


def list_employees(
    session: Session,
    *,
    practice_id: uuid.UUID | None = None,
    location_id: uuid.UUID | None = None,
    department: str | None = None,
    verification_status: str | None = None,
    employment_status: str | None = None,
    search: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[Sequence[Employee], int]:
    statement = select(Employee).options(
        selectinload(Employee.person),
        selectinload(Employee.practice),
        selectinload(Employee.location),
    )

    if practice_id is not None:
        statement = statement.where(Employee.practice_id == practice_id)
    if location_id is not None:
        statement = statement.where(Employee.location_id == location_id)
    if department is not None:
        statement = statement.where(Employee.department == department)
    if verification_status is not None:
        statement = statement.where(Employee.verification_status == verification_status)
    if employment_status is not None:
        statement = statement.where(Employee.employment_status == employment_status)
    if search:
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        statement = statement.join(Employee.person).where(
            or_(
                Person.full_name.ilike(pattern, escape="\\"),
                Employee.job_title.ilike(pattern, escape="\\"),
                Employee.department.ilike(pattern, escape="\\"),
            )
        )

    total = (
        session.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    )
    statement = statement.order_by(Employee.created_at.desc()).offset(offset).limit(limit)
    return session.scalars(statement).all(), total


def create_employee(
    session: Session,
    *,
    practice_id: uuid.UUID,
    location_id: uuid.UUID | None,
    person_values: dict[str, Any],
    employee_values: dict[str, Any],
) -> Employee:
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

    job_title = str(employee_values["job_title"]).strip()
    normalized_title = normalize_name(job_title)
    now = datetime.now(UTC)

    employee = Employee(
        person_id=person.id,
        practice_id=practice_id,
        location_id=location_id,
        job_title=job_title,
        normalized_title=normalized_title,
        department=employee_values.get("department"),
        seniority=employee_values.get("seniority"),
        employment_status=employee_values.get("employment_status", "current"),
        verification_status=employee_values.get("verification_status", "unverified"),
        confidence_score=employee_values.get("confidence_score"),
        evidence_notes=employee_values.get("evidence_notes"),
        first_discovered_at=now,
    )
    session.add(employee)
    session.flush()
    return get_employee(session, employee.id) or employee


def update_employee(
    session: Session,
    employee: Employee,
    values: dict[str, Any],
) -> Employee:
    for key, value in values.items():
        if value is not None:
            if key == "job_title":
                employee.job_title = value.strip()
                employee.normalized_title = normalize_name(value.strip())
            else:
                setattr(employee, key, value)
    session.flush()
    return get_employee(session, employee.id) or employee


def add_employee_audit_event(
    session: Session,
    *,
    action: str,
    employee_id: uuid.UUID,
    actor_user_id: uuid.UUID | None = None,
    details: str = "Employee record changed.",
) -> None:
    session.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action=action,
            target_type="employee",
            target_id=str(employee_id),
            occurred_at=datetime.now(UTC),
            outcome="success",
            details=details,
        )
    )
