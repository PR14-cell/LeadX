import hashlib
import hmac
import os
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.models.security import User

# Standard PBKDF2 parameters recommended by OWASP
_HASH_ALGORITHM = "sha256"
_ITERATIONS = 600_000
_SALT_BYTES = 16

_bearer_scheme = HTTPBearer(auto_error=False)
_EPHEMERAL_PROD_JWT_SECRET = secrets.token_urlsafe(48)


def hash_password(password: str) -> str:
    """Hash password using PBKDF2-HMAC-SHA256 with random salt."""
    salt = os.urandom(_SALT_BYTES)
    key = hashlib.pbkdf2_hmac(_HASH_ALGORITHM, password.encode("utf-8"), salt, _ITERATIONS)
    return f"pbkdf2_{_HASH_ALGORITHM}${_ITERATIONS}${salt.hex()}${key.hex()}"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify password against hashed string using constant-time comparison."""
    try:
        parts = hashed_password.split("$")
        if len(parts) != 4 or parts[0] != f"pbkdf2_{_HASH_ALGORITHM}":
            return False
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected_key = bytes.fromhex(parts[3])
        actual_key = hashlib.pbkdf2_hmac(
            _HASH_ALGORITHM, plain_password.encode("utf-8"), salt, iterations
        )
        return hmac.compare_digest(expected_key, actual_key)
    except Exception:
        return False


def get_jwt_secret(settings: Settings) -> str:
    """Return configured JWT secret, or CSPRNG fallback in production if omitted."""
    if settings.jwt_secret:
        return settings.jwt_secret.get_secret_value()
    if settings.app_environment == "production":
        return _EPHEMERAL_PROD_JWT_SECRET
    return "development-secure-jwt-signing-secret-key-32-chars-minimum"


def create_access_token(
    user_id: uuid.UUID,
    email: str,
    token_id: str,
    roles: list[str],
    permissions: list[str],
    settings: Settings,
) -> tuple[str, datetime]:
    """Issue a signed JWT access token and return token string and expiry."""
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=settings.access_token_ttl_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "jti": token_id,
        "iss": settings.jwt_issuer,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "roles": roles,
        "permissions": permissions,
    }
    token = jwt.encode(payload, get_jwt_secret(settings), algorithm="HS256")
    return token, expires_at


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    try:
        return jwt.decode(
            token,
            get_jwt_secret(settings),
            algorithms=["HS256"],
            issuer=settings.jwt_issuer,
            options={"require": ["sub", "jti", "exp", "iat"]},
        )
    except jwt.ExpiredSignatureError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    except jwt.InvalidTokenError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    """FastAPI dependency to extract and validate the authenticated user from bearer token."""
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(credentials.credentials, settings)
    token_id = payload.get("jti")
    user_id_str = payload.get("sub")

    if not token_id or not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_uuid = uuid.UUID(user_id_str)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed user identifier",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error

    from app.repositories import auth as auth_repo

    # Check if session is revoked in database
    db_session = auth_repo.get_user_session_by_token_id(session, token_id)
    if not db_session or db_session.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been revoked or expired",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = auth_repo.get_user_by_id(session, user_uuid)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )

    return user


def get_current_user_optional(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User | None:
    """Optional authentication dependency that returns User or None without throwing 401."""
    if not credentials or not credentials.credentials:
        return None
    try:
        return get_current_user(credentials, session, settings)
    except HTTPException:
        return None


def require_permissions(*required_permissions: str):
    """FastAPI dependency factory enforcing required permissions via RBAC."""

    def dependency(
        current_user: Annotated[User, Depends(get_current_user)],
        session: Annotated[Session, Depends(get_db_session)],
    ) -> User:
        from app.services import auth as auth_service

        user_permissions = auth_service.get_user_permissions(session, current_user.id)
        is_admin = "admin" in [r.role.name for r in current_user.roles if r.role]
        if "*" in user_permissions or is_admin:
            return current_user

        missing = [p for p in required_permissions if p not in user_permissions]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied. Required: {', '.join(missing)}",
            )
        return current_user

    return dependency
