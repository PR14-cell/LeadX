import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rate_limit import enforce_rate_limit, rate_limit_auth
from app.core.security import (
    decode_access_token,
    extract_bearer_or_cookie_token,
    get_current_user,
)
from app.db.session import get_db_session
from app.models.security import User
from app.schemas.auth import (
    AuthStatusResponse,
    ForgotPasswordResetRequest,
    ForgotPasswordResetResponse,
    LoginRequest,
    RecoveryCodesStatusResponse,
    RegenerateRecoveryCodesRequest,
    RegenerateRecoveryCodesResponse,
    TokenResponse,
    UserRead,
)
from app.services import auth as auth_service
from app.services.auth import BootstrapClosedError, InactiveUserError, InvalidCredentialsError

router = APIRouter(prefix="/auth", tags=["Authentication"])
_bearer = HTTPBearer(auto_error=False)


def _should_use_secure_cookie(request: Request, settings: Settings) -> bool:
    if settings.auth_cookie_secure is not None:
        return settings.auth_cookie_secure
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or proto == "https"


def _set_auth_cookie(
    response: Response, request: Request, token_resp: TokenResponse, settings: Settings
) -> None:
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token_resp.access_token,
        max_age=max(60, token_resp.expires_in_seconds),
        httponly=True,
        samesite="lax",
        secure=_should_use_secure_cookie(request, settings),
        path="/api",
    )


@router.get(
    "/status",
    response_model=AuthStatusResponse,
    summary="Check whether initial admin setup has been completed",
)
def auth_status(
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthStatusResponse:
    auth_service.ensure_system_roles(session)
    return AuthStatusResponse(
        initialized=auth_service.is_auth_initialized(session),
        standalone_mode=settings.standalone_mode,
    )


@router.post(
    "/bootstrap",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_auth)],
    summary="One-time initial admin setup when zero user accounts exist",
)
def bootstrap_admin(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    user_agent = request.headers.get("user-agent")
    try:
        token_resp = auth_service.bootstrap_first_admin(
            session,
            payload,
            settings=settings,
            user_agent=user_agent,
        )
        _set_auth_cookie(response, request, token_resp, settings)
        return token_resp
    except BootstrapClosedError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(rate_limit_auth)],
    summary="Authenticate user and issue JWT access token",
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    enforce_rate_limit(
        request,
        scope="auth_account",
        limit_per_minute=settings.rate_limit_auth_per_minute,
        key_hint=payload.email.strip().lower(),
        ignore_client_ip=True,
    )
    user_agent = request.headers.get("user-agent")
    try:
        token_resp = auth_service.authenticate_user(
            session,
            email=payload.email,
            password=payload.password,
            settings=settings,
            user_agent=user_agent,
        )
        _set_auth_cookie(response, request, token_resp, settings)
        return token_resp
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
    request: Request,
    current_user: Annotated[User, Depends(get_current_user)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    raw_token = extract_bearer_or_cookie_token(request, credentials, settings)
    if raw_token:
        try:
            payload = decode_access_token(raw_token, settings)
            token_id = payload.get("jti")
            if token_id:
                auth_service.logout_user(session, token_id=token_id, user_id=current_user.id)
        except Exception as exc:
            logging.getLogger(__name__).debug(
                "Token revocation skipped during logout (%s).", type(exc).__name__
            )
    out = Response(status_code=status.HTTP_204_NO_CONTENT)
    out.delete_cookie(key=settings.auth_cookie_name, path="/api")
    return out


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


@router.get(
    "/recovery-codes/status",
    response_model=RecoveryCodesStatusResponse,
    summary="Check how many unused password recovery codes remain for the signed-in user",
)
def recovery_codes_status(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db_session)],
) -> RecoveryCodesStatusResponse:
    return auth_service.get_recovery_codes_status(session, current_user.id)


@router.post(
    "/recovery-codes/regenerate",
    response_model=RegenerateRecoveryCodesResponse,
    dependencies=[Depends(rate_limit_auth)],
    summary="Invalidate old codes and generate 8 new single-use password recovery codes",
)
def regenerate_recovery_codes(
    payload: RegenerateRecoveryCodesRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db_session)],
) -> RegenerateRecoveryCodesResponse:
    try:
        codes, remaining = auth_service.regenerate_recovery_codes(
            session,
            current_user,
            current_password=payload.current_password,
        )
        return RegenerateRecoveryCodesResponse(
            recovery_codes=codes,
            remaining_count=remaining,
        )
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
        ) from error


@router.post(
    "/forgot-password/reset",
    response_model=ForgotPasswordResetResponse,
    dependencies=[Depends(rate_limit_auth)],
    summary="Reset a forgotten password using a single-use recovery code",
)
def forgot_password_reset(
    payload: ForgotPasswordResetRequest,
    request: Request,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ForgotPasswordResetResponse:
    enforce_rate_limit(
        request,
        scope="auth_account",
        limit_per_minute=settings.rate_limit_auth_per_minute,
        key_hint=payload.email.strip().lower(),
        ignore_client_ip=True,
    )
    try:
        remaining = auth_service.reset_password_with_recovery_code(
            session,
            email=payload.email,
            recovery_code=payload.recovery_code,
            new_password=payload.new_password,
        )
        return ForgotPasswordResetResponse(
            ok=True,
            message=(
                f"Password updated. All previous sessions signed out. "
                f"{remaining} unused recovery code(s) remain."
            ),
            remaining_codes=remaining,
        )
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
        ) from error
