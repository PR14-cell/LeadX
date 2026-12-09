import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.security import require_permissions
from app.db.session import get_db_session
from app.models.security import User
from app.schemas.auth import UserCreate, UserRead, UserUpdate
from app.services import auth as auth_service
from app.services.auth import UserAlreadyExistsError, UserNotFoundError

router = APIRouter(prefix="/users", tags=["Users"])


@router.get(
    "",
    response_model=list[UserRead],
    summary="List all users (Admin only)",
)
def list_users(
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("users:manage"))],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[UserRead]:
    users, _ = auth_service.list_users(session, limit=limit, offset=offset)
    return users


@router.post(
    "",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new user (Admin only)",
)
def create_user(
    payload: UserCreate,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("users:manage"))],
) -> UserRead:
    try:
        return auth_service.create_user(session, payload, actor_user_id=current_user.id)
    except UserAlreadyExistsError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.get(
    "/{user_id}",
    response_model=UserRead,
    summary="Fetch user by ID (Admin only)",
)
def get_user(
    user_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("users:manage"))],
) -> UserRead:
    try:
        return auth_service.get_user(session, user_id)
    except UserNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error


@router.patch(
    "/{user_id}",
    response_model=UserRead,
    summary="Update user status or roles (Admin only)",
)
def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("users:manage"))],
) -> UserRead:
    try:
        return auth_service.update_user(
            session, user_id, payload, actor_user_id=current_user.id
        )
    except UserNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

