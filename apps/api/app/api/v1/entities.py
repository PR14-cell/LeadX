import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.core.security import require_permissions
from app.db.session import get_db_session
from app.models.security import User
from app.repositories.practices import PracticeSort
from app.schemas.practice import (
    PracticeCreate,
    PracticePage,
    PracticeRead,
    PracticeStatus,
    PracticeUpdate,
    VerificationStatus,
)
from app.services import practices as practice_service
from app.services.practices import (
    DuplicatePracticeError,
    InvalidPracticeError,
    PracticeNotFoundError,
)

router = APIRouter(prefix="/entities", tags=["Entities"])


def _raise_service_error(error: Exception) -> None:
    if isinstance(error, PracticeNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    if isinstance(error, DuplicatePracticeError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    if isinstance(error, InvalidPracticeError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    raise error


@router.get("/practices", response_model=PracticePage, summary="Search and list practices")
def list_practices(
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:read"))],
    search: Annotated[str | None, Query(max_length=200)] = None,
    specialty_id: uuid.UUID | None = None,
    location_id: uuid.UUID | None = None,
    verification_status: VerificationStatus | None = None,
    practice_status: Annotated[PracticeStatus | None, Query(alias="status")] = "active",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    sort_by: PracticeSort = "updated_at",
    sort_order: Literal["asc", "desc"] = "desc",
) -> PracticePage:
    return practice_service.list_practices(
        session,
        search=search,
        specialty_id=specialty_id,
        location_id=location_id,
        verification_status=verification_status,
        status=practice_status,
        limit=limit,
        offset=offset,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@router.post(
    "/practices",
    response_model=PracticeRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a practice",
)
def create_practice(
    payload: PracticeCreate,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:write"))],
) -> PracticeRead:
    actor_user_id = current_user.id if current_user else None
    try:
        return practice_service.create_practice(session, payload, actor_user_id=actor_user_id)
    except (PracticeNotFoundError, DuplicatePracticeError, InvalidPracticeError) as error:
        _raise_service_error(error)


@router.get("/practices/{practice_id}", response_model=PracticeRead, summary="Fetch a practice")
def get_practice(
    practice_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:read"))],
) -> PracticeRead:
    try:
        return practice_service.get_practice(session, practice_id)
    except (PracticeNotFoundError, DuplicatePracticeError, InvalidPracticeError) as error:
        _raise_service_error(error)


@router.patch("/practices/{practice_id}", response_model=PracticeRead, summary="Update a practice")
def update_practice(
    practice_id: uuid.UUID,
    payload: PracticeUpdate,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:write"))],
) -> PracticeRead:
    actor_user_id = current_user.id if current_user else None
    try:
        return practice_service.update_practice(
            session, practice_id, payload, actor_user_id=actor_user_id
        )
    except (PracticeNotFoundError, DuplicatePracticeError, InvalidPracticeError) as error:
        _raise_service_error(error)


@router.delete(
    "/practices/{practice_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Archive a practice",
)
def archive_practice(
    practice_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:write"))],
) -> Response:
    actor_user_id = current_user.id if current_user else None
    try:
        practice_service.archive_practice(session, practice_id, actor_user_id=actor_user_id)
    except (PracticeNotFoundError, DuplicatePracticeError, InvalidPracticeError) as error:
        _raise_service_error(error)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
