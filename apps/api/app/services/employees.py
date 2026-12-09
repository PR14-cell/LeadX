import uuid

from sqlalchemy.orm import Session

from app.models.core import Employee
from app.repositories import employees as employee_repo
from app.repositories import practices as practice_repo
from app.schemas.employee import (
    EmployeeCreate,
    EmployeePage,
    EmployeeRead,
    EmployeeUpdate,
    EmploymentStatus,
    PersonRead,
    VerificationStatus,
)


class EmployeeError(Exception):
    """Base error for employee operations."""


class EmployeeNotFoundError(EmployeeError):
    """Employee record not found."""


class PracticeNotFoundError(EmployeeError):
    """Linked practice not found."""


def _employee_to_read(employee: Employee) -> EmployeeRead:
    person_read = PersonRead(
        id=employee.person.id,
        first_name=employee.person.first_name,
        middle_name=employee.person.middle_name,
        last_name=employee.person.last_name,
        full_name=employee.person.full_name,
        professional_profile_url=employee.person.professional_profile_url,
        alternate_profile_urls=employee.person.alternate_profile_urls or [],
    )
    return EmployeeRead(
        id=employee.id,
        person_id=employee.person_id,
        person=person_read,
        practice_id=employee.practice_id,
        location_id=employee.location_id,
        job_title=employee.job_title,
        normalized_title=employee.normalized_title,
        department=employee.department,
        seniority=employee.seniority,
        employment_status=employee.employment_status,
        verification_status=employee.verification_status,
        confidence_score=employee.confidence_score,
        evidence_notes=employee.evidence_notes,
        first_discovered_at=employee.first_discovered_at,
        last_researched_at=employee.last_researched_at,
        last_verified_at=employee.last_verified_at,
        created_at=employee.created_at,
        updated_at=employee.updated_at,
    )


def list_employees(
    session: Session,
    *,
    practice_id: uuid.UUID | None = None,
    location_id: uuid.UUID | None = None,
    department: str | None = None,
    verification_status: VerificationStatus | None = None,
    employment_status: EmploymentStatus | None = None,
    search: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> EmployeePage:
    employees, total = employee_repo.list_employees(
        session,
        practice_id=practice_id,
        location_id=location_id,
        department=department,
        verification_status=verification_status,
        employment_status=employment_status,
        search=search,
        limit=limit,
        offset=offset,
    )
    return EmployeePage(
        items=[_employee_to_read(e) for e in employees],
        total=total,
        limit=limit,
        offset=offset,
    )


def get_employee(session: Session, employee_id: uuid.UUID) -> EmployeeRead:
    employee = employee_repo.get_employee(session, employee_id)
    if not employee:
        raise EmployeeNotFoundError(f"Employee '{employee_id}' was not found.")
    return _employee_to_read(employee)


def create_employee(
    session: Session,
    payload: EmployeeCreate,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> EmployeeRead:
    practice = practice_repo.get_practice(session, payload.practice_id)
    if not practice:
        raise PracticeNotFoundError(f"Practice '{payload.practice_id}' was not found.")

    person_dict = payload.person.model_dump()
    employee_dict = payload.model_dump(exclude={"person", "practice_id", "location_id"})

    employee = employee_repo.create_employee(
        session,
        practice_id=payload.practice_id,
        location_id=payload.location_id,
        person_values=person_dict,
        employee_values=employee_dict,
    )

    employee_repo.add_employee_audit_event(
        session,
        action="employee.create",
        employee_id=employee.id,
        actor_user_id=actor_user_id,
        details=f"Created employee '{employee.job_title}' for practice '{practice.practice_name}'.",
    )
    session.flush()

    return _employee_to_read(employee)


def update_employee(
    session: Session,
    employee_id: uuid.UUID,
    payload: EmployeeUpdate,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> EmployeeRead:
    employee = employee_repo.get_employee(session, employee_id)
    if not employee:
        raise EmployeeNotFoundError(f"Employee '{employee_id}' was not found.")

    update_dict = payload.model_dump(exclude_unset=True)
    updated = employee_repo.update_employee(session, employee, update_dict)

    employee_repo.add_employee_audit_event(
        session,
        action="employee.update",
        employee_id=employee.id,
        actor_user_id=actor_user_id,
        details="Updated employee attributes.",
    )
    session.flush()

    return _employee_to_read(updated)


def archive_employee(
    session: Session,
    employee_id: uuid.UUID,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> None:
    employee = employee_repo.get_employee(session, employee_id)
    if not employee:
        raise EmployeeNotFoundError(f"Employee '{employee_id}' was not found.")

    employee_repo.update_employee(session, employee, {"employment_status": "former"})
    employee_repo.add_employee_audit_event(
        session,
        action="employee.archive",
        employee_id=employee.id,
        actor_user_id=actor_user_id,
        details="Archived employee (marked status as former).",
    )
    session.flush()
