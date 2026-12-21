import hashlib
import hmac
import logging
import os
import secrets
import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.models.security import User

logger = logging.getLogger(__name__)

# Standard PBKDF2 parameters recommended by OWASP
_HASH_ALGORITHM = "sha256"
_ITERATIONS = 600_000
_SALT_BYTES = 16

_bearer_scheme = HTTPBearer(auto_error=False)
_EPHEMERAL_PROD_JWT_SECRET = secrets.token_urlsafe(48)
_PROD_JWT_WARNED = False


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


_JWT_LOCK = threading.Lock()
_JWT_SECRET_CACHE: dict[str, tuple[int, int, str]] = {}


def _load_or_create_standalone_jwt_secret(settings: Settings) -> str:
    secret_path = Path(settings.discovery_cache_path).parent / ".jwt.secret"
    cache_key = str(secret_path)
    try:
        if secret_path.exists():
            st = secret_path.stat()
            with _JWT_LOCK:
                cached = _JWT_SECRET_CACHE.get(cache_key)
                if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                    return cached[2]
            existing = secret_path.read_text(encoding="utf-8").strip()
            if len(existing) >= 32:
                with _JWT_LOCK:
                    _JWT_SECRET_CACHE[cache_key] = (st.st_mtime_ns, st.st_size, existing)
                return existing
    except OSError:
        pass
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    with _JWT_LOCK:
        if secret_path.exists():
            existing = secret_path.read_text(encoding="utf-8").strip()
            if len(existing) >= 32:
                st = secret_path.stat()
                _JWT_SECRET_CACHE[cache_key] = (st.st_mtime_ns, st.st_size, existing)
                return existing
        generated = secrets.token_urlsafe(48)
        tmp_path = secret_path.with_name(f".jwt.{secrets.token_hex(6)}.tmp")
        fd = os.open(str(tmp_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(generated)
                handle.flush()
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            os.replace(str(tmp_path), str(secret_path))
            try:
                os.chmod(secret_path, 0o600)
            except OSError:
                pass
        except BaseException:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        st_new = secret_path.stat()
        _JWT_SECRET_CACHE[cache_key] = (st_new.st_mtime_ns, st_new.st_size, generated)
        return generated


def get_jwt_secret(settings: Settings) -> str:
    """Return configured JWT secret, durable standalone key, or CSPRNG production fallback."""
    global _PROD_JWT_WARNED
    if settings.jwt_secret:
        return settings.jwt_secret.get_secret_value()
    if settings.standalone_mode:
        return _load_or_create_standalone_jwt_secret(settings)
    if settings.app_environment == "production":
        if not _PROD_JWT_WARNED:
            logger.warning(
                "JWT_SECRET not configured in production; using ephemeral process secret."
            )
            _PROD_JWT_WARNED = True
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


def extract_bearer_or_cookie_token(
    request: Request | None,
    credentials: HTTPAuthorizationCredentials | None,
    settings: Settings,
) -> str | None:
    if credentials and credentials.credentials:
        return credentials.credentials.strip()
    if request is not None:
        cookie_val = (request.cookies.get(settings.auth_cookie_name) or "").strip()
        if cookie_val:
            return cookie_val
    return None


def _authenticate_token(
    token: str,
    session: Session,
    settings: Settings,
) -> User:
    payload = decode_access_token(token, settings)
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

    db_session = auth_repo.get_user_session_by_token_id(session, token_id)
    now = datetime.now(UTC)
    if (
        not db_session
        or db_session.revoked_at is not None
        or (db_session.expires_at is not None and db_session.expires_at <= now)
    ):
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


def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    """Extract and strictly validate authenticated user from Bearer header or HttpOnly cookie."""
    raw_token = extract_bearer_or_cookie_token(request, credentials, settings)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _authenticate_token(raw_token, session, settings)


def get_current_user_optional(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User | None:
    """Return User when valid auth is sent, None when anonymous, and NEVER ignore bad tokens."""
    raw_token = extract_bearer_or_cookie_token(request, credentials, settings)
    if not raw_token:
        return None
    return _authenticate_token(raw_token, session, settings)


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
