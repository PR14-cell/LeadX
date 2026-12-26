import hashlib
import hmac
import re
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import create_access_token, hash_password, verify_password
from app.models.security import AuditEvent, User
from app.repositories import auth as auth_repo
from app.schemas.auth import (
    RecoveryCodesStatusResponse,
    TokenResponse,
    UserCreate,
    UserRead,
    UserUpdate,
)

_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_RECOVERY_CODE_COUNT = 8


def _generate_recovery_code() -> str:
    raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(12))
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:12]}"


def _normalize_recovery_code(raw: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (raw or "").strip().upper())


def _hash_recovery_code(salt: str, normalized_code: str) -> str:
    return hashlib.sha256(f"{salt}:{normalized_code}".encode()).hexdigest()


def issue_recovery_codes(
    session: Session, user_id: uuid.UUID, *, count: int = _RECOVERY_CODE_COUNT
) -> list[str]:
    """Generate fresh single-use recovery codes, store only salted SHA-256 hashes, return plain."""
    plain_codes = [_generate_recovery_code() for _ in range(count)]
    hashed_pairs: list[tuple[str, str]] = []
    for code in plain_codes:
        salt = secrets.token_hex(16)
        hashed_pairs.append((salt, _hash_recovery_code(salt, _normalize_recovery_code(code))))
    auth_repo.replace_recovery_codes(session, user_id, hashed_pairs)
    return plain_codes


def get_recovery_codes_status(session: Session, user_id: uuid.UUID) -> RecoveryCodesStatusResponse:
    remaining, total = auth_repo.count_recovery_codes(session, user_id)
    return RecoveryCodesStatusResponse(remaining_count=remaining, total_count=total)


def regenerate_recovery_codes(
    session: Session,
    user: User,
    *,
    current_password: str,
) -> tuple[list[str], int]:
    """Verify current password, replace unused recovery codes, and return new plaintext set."""
    if not verify_password(current_password, user.password_hash):
        raise InvalidCredentialsError("Current password is incorrect.")
    codes = issue_recovery_codes(session, user.id)
    session.add(
        AuditEvent(
            actor_user_id=user.id,
            action="auth.recovery_codes_regenerated",
            target_type="user",
            target_id=str(user.id),
            occurred_at=datetime.now(UTC),
            outcome="success",
            details=f"Generated {len(codes)} new single-use recovery codes.",
        )
    )
    session.flush()
    return codes, len(codes)


def reset_password_with_recovery_code(
    session: Session,
    *,
    email: str,
    recovery_code: str,
    new_password: str,
) -> int:
    """Reset forgotten password using a single-use recovery code and revoke all sessions."""
    user = auth_repo.get_user_by_email(session, email)
    normalized_code = _normalize_recovery_code(recovery_code)
    matched_row = None

    if user and user.is_active and len(normalized_code) >= 6:
        for candidate in auth_repo.list_unused_recovery_codes(session, user.id):
            expected_hash = _hash_recovery_code(candidate.code_salt, normalized_code)
            if hmac.compare_digest(expected_hash, candidate.code_hash):
                matched_row = candidate
                break

    if not user or not user.is_active or matched_row is None:
        # Constant-ish timing equalization on invalid lookup
        _hash_recovery_code("0" * 32, normalized_code or "INVALID")
        session.add(
            AuditEvent(
                actor_user_id=user.id if user else None,
                action="auth.password_reset_failed",
                target_type="user",
                target_id=str(user.id) if user else None,
                occurred_at=datetime.now(UTC),
                outcome="failure",
                details="Password reset rejected (invalid email or recovery code).",
            )
        )
        session.flush()
        raise InvalidCredentialsError("Invalid email or recovery code.")

    now = datetime.now(UTC)
    matched_row.used_at = now
    user.password_hash = hash_password(new_password)
    auth_repo.revoke_all_user_sessions(session, user.id)
    remaining, _ = auth_repo.count_recovery_codes(session, user.id)
    session.add(
        AuditEvent(
            actor_user_id=user.id,
            action="auth.password_reset_recovery_code",
            target_type="user",
            target_id=str(user.id),
            occurred_at=now,
            outcome="success",
            details=f"Password reset via recovery code; {remaining} unused code(s) remain.",
        )
    )
    session.flush()
    return remaining

# Default system roles with permission sets
DEFAULT_SYSTEM_ROLES = {
    "admin": {
        "description": "System administrator with unrestricted access",
        "permissions": ["*"],
    },
    "researcher": {
        "description": "Healthcare data researcher and enrichment specialist",
        "permissions": [
            "practices:read",
            "practices:write",
            "employees:read",
            "employees:write",
            "research:read",
            "research:execute",
            "npi:search",
            "npi:import",
            "leads:write",
            "history:read",
            "history:write",
            "export:generate",
        ],
    },
    "analyst": {
        "description": "Lead intelligence analyst with read and export access",
        "permissions": [
            "practices:read",
            "employees:read",
            "research:read",
            "history:read",
            "export:generate",
        ],
    },
    "viewer": {
        "description": "Read-only access to healthcare directory and intelligence",
        "permissions": [
            "practices:read",
            "employees:read",
            "history:read",
        ],
    },
}


class AuthError(Exception):
    """Base authentication error."""


class InvalidCredentialsError(AuthError):
    """User credentials failed verification."""


class InactiveUserError(AuthError):
    """User account is deactivated."""


class UserAlreadyExistsError(AuthError):
    """User with email already exists."""


class UserNotFoundError(AuthError):
    """User record was not found."""


class BootstrapClosedError(AuthError):
    """Initial administrator setup has already been completed."""


def ensure_system_roles(session: Session) -> None:
    """Ensure standard system roles exist and stay aligned with current RBAC permissions."""
    for role_name, data in DEFAULT_SYSTEM_ROLES.items():
        existing = auth_repo.get_role_by_name(session, role_name)
        if not existing:
            auth_repo.create_role(
                session,
                name=role_name,
                description=data["description"],
                permissions=list(data["permissions"]),
                is_system_role=True,
            )
        elif existing.is_system_role and set(existing.permissions or []) != set(
            data["permissions"]
        ):
            existing.permissions = list(data["permissions"])
            existing.description = data["description"]
            session.flush()


def is_auth_initialized(session: Session) -> bool:
    """Return True once at least one user account has been created."""
    return auth_repo.count_users(session) > 0


def bootstrap_first_admin(
    session: Session,
    payload: UserCreate | Any,
    settings: Settings,
    *,
    user_agent: str | None = None,
) -> TokenResponse:
    """Create the very first local admin account when no users exist yet."""
    ensure_system_roles(session)
    if is_auth_initialized(session):
        raise BootstrapClosedError(
            "Initial setup is already complete. Sign in with an existing account."
        )

    admin_create = UserCreate(
        email=payload.email,
        password=payload.password,
        roles=["admin"],
    )
    created = create_user(session, admin_create, actor_user_id=None)
    codes = issue_recovery_codes(session, created.id)
    session.add(
        AuditEvent(
            actor_user_id=created.id,
            action="auth.bootstrap",
            target_type="user",
            target_id=str(created.id),
            occurred_at=datetime.now(UTC),
            outcome="success",
            details="Initial administrator bootstrapped cleanly.",
        )
    )
    session.flush()
    token_resp = authenticate_user(
        session,
        email=payload.email,
        password=payload.password,
        settings=settings,
        user_agent=user_agent,
    )
    token_resp.recovery_codes = codes
    return token_resp


def get_user_permissions(session: Session, user_id: uuid.UUID) -> list[str]:
    """Retrieve deduplicated list of active permissions for a user."""
    user = auth_repo.get_user_by_id(session, user_id)
    if not user:
        return []

    permissions: set[str] = set()
    for user_role in user.roles:
        if user_role.role and user_role.role.permissions:
            for perm in user_role.role.permissions:
                permissions.add(perm)
    return sorted(permissions)


def user_to_user_read(session: Session, user: User) -> UserRead:
    """Convert User model to UserRead schema with roles and permissions."""
    role_names = [ur.role.name for ur in user.roles if ur.role]
    permissions = get_user_permissions(session, user.id)
    return UserRead(
        id=user.id,
        email=user.email,
        is_active=user.is_active,
        mfa_enabled=user.mfa_enabled,
        roles=role_names,
        permissions=permissions,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


_DUMMY_PASSWORD_HASH = hash_password("leadx-dummy-timing-equalization-only")


def authenticate_user(
    session: Session,
    *,
    email: str,
    password: str,
    settings: Settings,
    user_agent: str | None = None,
) -> TokenResponse:
    """Verify credentials, create session, and issue JWT access token."""
    ensure_system_roles(session)

    user = auth_repo.get_user_by_email(session, email)
    pw_valid = verify_password(password, user.password_hash if user else _DUMMY_PASSWORD_HASH)
    if not user or not pw_valid:
        session.add(
            AuditEvent(
                actor_user_id=user.id if user else None,
                action="auth.login_failed",
                target_type="user",
                target_id=str(user.id) if user else None,
                occurred_at=datetime.now(UTC),
                outcome="failure",
                details="Invalid login attempt rejected.",
            )
        )
        session.flush()
        raise InvalidCredentialsError("Invalid email or password.")

    if not user.is_active:
        raise InactiveUserError("User account is deactivated.")

    # Record login
    now = datetime.now(UTC)
    user.last_login_at = now

    token_id = str(uuid.uuid4())
    role_names = [ur.role.name for ur in user.roles if ur.role]
    permissions = get_user_permissions(session, user.id)

    token_str, expires_at = create_access_token(
        user_id=user.id,
        email=user.email,
        token_id=token_id,
        roles=role_names,
        permissions=permissions,
        settings=settings,
    )

    auth_repo.create_user_session(
        session,
        user_id=user.id,
        token_id=token_id,
        expires_at=expires_at,
        user_agent=user_agent,
    )

    session.add(
        AuditEvent(
            actor_user_id=user.id,
            action="auth.login",
            target_type="user",
            target_id=str(user.id),
            occurred_at=now,
            outcome="success",
            details="User logged in successfully.",
        )
    )
    session.flush()

    expires_in = int((expires_at - now).total_seconds())
    user_read = user_to_user_read(session, user)

    return TokenResponse(
        access_token=token_str,
        token_type="bearer",
        expires_in_seconds=expires_in,
        user=user_read,
    )


def logout_user(session: Session, *, token_id: str, user_id: uuid.UUID) -> None:
    """Revoke user session and write audit event."""
    revoked = auth_repo.revoke_user_session(session, token_id)
    if revoked:
        session.add(
            AuditEvent(
                actor_user_id=user_id,
                action="auth.logout",
                target_type="session",
                target_id=token_id,
                occurred_at=datetime.now(UTC),
                outcome="success",
                details="User session revoked.",
            )
        )
        session.flush()


def create_user(
    session: Session,
    payload: UserCreate,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> UserRead:
    """Create a new user with hashed password and role assignment."""
    ensure_system_roles(session)

    existing = auth_repo.get_user_by_email(session, payload.email)
    if existing:
        raise UserAlreadyExistsError(f"User with email '{payload.email}' already exists.")

    password_hashed = hash_password(payload.password)
    user = auth_repo.create_user(
        session,
        email=payload.email,
        password_hash=password_hashed,
        is_active=True,
        role_names=payload.roles,
        assigned_by_user_id=actor_user_id,
    )

    session.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action="user.create",
            target_type="user",
            target_id=str(user.id),
            occurred_at=datetime.now(UTC),
            outcome="success",
            details=f"Created user with roles: {', '.join(payload.roles)}",
        )
    )
    session.flush()

    return user_to_user_read(session, user)


def list_users(session: Session, *, limit: int = 50, offset: int = 0) -> tuple[list[UserRead], int]:
    """List users with roles and permissions."""
    users, total = auth_repo.list_users(session, limit=limit, offset=offset)
    return [user_to_user_read(session, u) for u in users], total


def get_user(session: Session, user_id: uuid.UUID) -> UserRead:
    """Fetch user by id."""
    user = auth_repo.get_user_by_id(session, user_id)
    if not user:
        raise UserNotFoundError(f"User with ID '{user_id}' not found.")
    return user_to_user_read(session, user)


def update_user(
    session: Session,
    user_id: uuid.UUID,
    payload: UserUpdate,
    *,
    actor_user_id: uuid.UUID | None = None,
) -> UserRead:
    """Update user status or roles."""
    ensure_system_roles(session)

    user = auth_repo.get_user_by_id(session, user_id)
    if not user:
        raise UserNotFoundError(f"User with ID '{user_id}' not found.")

    user = auth_repo.update_user(
        session,
        user,
        is_active=payload.is_active,
        role_names=payload.roles,
        assigned_by_user_id=actor_user_id,
    )

    session.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action="user.update",
            target_type="user",
            target_id=str(user.id),
            occurred_at=datetime.now(UTC),
            outcome="success",
            details="User status or roles updated.",
        )
    )
    session.flush()

    return user_to_user_read(session, user)
