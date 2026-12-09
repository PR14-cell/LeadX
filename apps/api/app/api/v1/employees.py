import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.core.security import get_current_user_optional
from app.db.session import get_db_session
from app.models.security import User
from app.schemas.employee import (
    EmployeeCreate,
    EmployeePage,
    EmployeeRead,
    EmployeeUpdate,
    EmploymentStatus,
    VerificationStatus,
)
from app.services import employees as employee_service
from app.services.employees import EmployeeNotFoundError, PracticeNotFoundError

router = APIRouter(prefix="/entities/employees", tags=["Employees"])


def _raise_employee_error(error: Exception) -> None:
    if isinstance(error, EmployeeNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    if isinstance(error, PracticeNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    raise error


@router.get(
    "",
    response_model=EmployeePage,
    summary="List and filter practice employees",
)
def list_employees(
    session: Annotated[Session, Depends(get_db_session)],
    practice_id: uuid.UUID | None = None,
    location_id: uuid.UUID | None = None,
    department: str | None = None,
    verification_status: VerificationStatus | None = None,
    employment_status: EmploymentStatus | None = "current",
    search: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> EmployeePage:
    return employee_service.list_employees(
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


@router.post(
    "",
    response_model=EmployeeRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a practice employee",
)
def create_employee(
    payload: EmployeeCreate,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> EmployeeRead:
    actor_user_id = current_user.id if current_user else None
    try:
        return employee_service.create_employee(
            session, payload, actor_user_id=actor_user_id
        )
    except (EmployeeNotFoundError, PracticeNotFoundError) as error:
        _raise_employee_error(error)


@router.get(
    "/{employee_id}",
    response_model=EmployeeRead,
    summary="Fetch employee by ID",
)
def get_employee(
    employee_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> EmployeeRead:
    try:
        return employee_service.get_employee(session, employee_id)
    except (EmployeeNotFoundError, PracticeNotFoundError) as error:
        _raise_employee_error(error)


@router.patch(
    "/{employee_id}",
    response_model=EmployeeRead,
    summary="Update employee details",
)
def update_employee(
    employee_id: uuid.UUID,
    payload: EmployeeUpdate,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> EmployeeRead:
    actor_user_id = current_user.id if current_user else None
    try:
        return employee_service.update_employee(
            session, employee_id, payload, actor_user_id=actor_user_id
        )
    except (EmployeeNotFoundError, PracticeNotFoundError) as error:
        _raise_employee_error(error)


@router.delete(
    "/{employee_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Archive employee (mark status as former)",
)
def archive_employee(
    employee_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> Response:
    actor_user_id = current_user.id if current_user else None
    try:
        employee_service.archive_employee(
            session, employee_id, actor_user_id=actor_user_id
        )
    except (EmployeeNotFoundError, PracticeNotFoundError) as error:
        _raise_employee_error(error)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
