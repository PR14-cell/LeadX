from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import decode_access_token, get_current_user
from app.db.session import get_db_session
from app.models.security import User
from app.schemas.auth import LoginRequest, TokenResponse, UserRead
from app.services import auth as auth_service
from app.services.auth import InactiveUserError, InvalidCredentialsError

router = APIRouter(prefix="/auth", tags=["Authentication"])
_bearer = HTTPBearer(auto_error=False)


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate user and issue JWT access token",
)
def login(
    payload: LoginRequest,
    request: Request,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    user_agent = request.headers.get("user-agent")
    try:
        return auth_service.authenticate_user(
            session,
            email=payload.email,
            password=payload.password,
            settings=settings,
            user_agent=user_agent,
        )
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    except InactiveUserError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        ) from error


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke active access token session",
)
def logout(
    current_user: Annotated[User, Depends(get_current_user)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    if credentials and credentials.credentials:
        try:
            payload = decode_access_token(credentials.credentials, settings)
            token_id = payload.get("jti")
            if token_id:
                auth_service.logout_user(session, token_id=token_id, user_id=current_user.id)
        except Exception:
            pass
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/me",
    response_model=UserRead,
    summary="Get current user profile and active permissions",
)
def get_me(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db_session)],
) -> UserRead:
    return auth_service.user_to_user_read(session, current_user)
