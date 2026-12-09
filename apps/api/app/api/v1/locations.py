import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.core.security import get_current_user_optional
from app.db.session import get_db_session
from app.models.security import User
from app.schemas.location import LocationCreate, LocationPage, LocationRead, LocationUpdate
from app.services import locations as location_service
from app.services.locations import LocationNotFoundError, PracticeNotFoundError

router = APIRouter(prefix="/entities/locations", tags=["Locations"])


def _raise_location_error(error: Exception) -> None:
    if isinstance(error, LocationNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    if isinstance(error, PracticeNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    raise error


@router.get(
    "",
    response_model=LocationPage,
    summary="List and search practice locations / clinical facilities",
)
def list_locations(
    session: Annotated[Session, Depends(get_db_session)],
    practice_id: uuid.UUID | None = None,
    city: str | None = None,
    state: str | None = None,
    zip_code: str | None = None,
    facility_type: str | None = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> LocationPage:
    return location_service.list_locations(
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


@router.post(
    "",
    response_model=LocationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a practice location / facility",
)
def create_location(
    payload: LocationCreate,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> LocationRead:
    actor_user_id = current_user.id if current_user else None
    try:
        return location_service.create_location(
            session, payload, actor_user_id=actor_user_id
        )
    except (LocationNotFoundError, PracticeNotFoundError) as error:
        _raise_location_error(error)


@router.get(
    "/{location_id}",
    response_model=LocationRead,
    summary="Fetch location by ID",
)
def get_location(
    location_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> LocationRead:
    try:
        return location_service.get_location(session, location_id)
    except (LocationNotFoundError, PracticeNotFoundError) as error:
        _raise_location_error(error)


@router.patch(
    "/{location_id}",
    response_model=LocationRead,
    summary="Update location details",
)
def update_location(
    location_id: uuid.UUID,
    payload: LocationUpdate,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> LocationRead:
    actor_user_id = current_user.id if current_user else None
    try:
        return location_service.update_location(
            session, location_id, payload, actor_user_id=actor_user_id
        )
    except (LocationNotFoundError, PracticeNotFoundError) as error:
        _raise_location_error(error)


@router.delete(
    "/{location_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Archive location",
)
def archive_location(
    location_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> Response:
    actor_user_id = current_user.id if current_user else None
    try:
        location_service.archive_location(
            session, location_id, actor_user_id=actor_user_id
        )
    except (LocationNotFoundError, PracticeNotFoundError) as error:
        _raise_location_error(error)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

