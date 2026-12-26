import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from app.models.security import PasswordRecoveryCode, Role, User, UserRole, UserSession


def get_user_by_id(session: Session, user_id: uuid.UUID) -> User | None:
    statement = (
        select(User)
        .options(selectinload(User.roles).selectinload(UserRole.role))
        .where(User.id == user_id)
    )
    return session.scalar(statement)


def get_user_by_email(session: Session, email: str) -> User | None:
    normalized = email.strip().lower()
    statement = (
        select(User)
        .options(selectinload(User.roles).selectinload(UserRole.role))
        .where(User.normalized_email == normalized)
    )
    return session.scalar(statement)


def count_users(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(User)) or 0)


def list_users(session: Session, limit: int = 50, offset: int = 0) -> tuple[Sequence[User], int]:
    statement = select(User).options(selectinload(User.roles).selectinload(UserRole.role))
    total = session.scalar(select(func.count()).select_from(User)) or 0
    statement = statement.order_by(User.created_at.desc()).offset(offset).limit(limit)
    return session.scalars(statement).all(), total


def get_role_by_name(session: Session, name: str) -> Role | None:
    statement = select(Role).where(Role.name == name)
    return session.scalar(statement)


def list_roles(session: Session) -> Sequence[Role]:
    statement = select(Role).order_by(Role.name.asc())
    return session.scalars(statement).all()


def create_role(
    session: Session,
    name: str,
    description: str,
    permissions: list[str],
    is_system_role: bool = False,
) -> Role:
    role = Role(
        name=name,
        description=description,
        permissions=permissions,
        is_system_role=is_system_role,
    )
    session.add(role)
    session.flush()
    return role


def create_user(
    session: Session,
    *,
    email: str,
    password_hash: str,
    is_active: bool = True,
    role_names: list[str] | None = None,
    assigned_by_user_id: uuid.UUID | None = None,
) -> User:
    normalized = email.strip().lower()
    now = datetime.now(UTC)
    user = User(
        email=email.strip(),
        normalized_email=normalized,
        password_hash=password_hash,
        is_active=is_active,
    )
    session.add(user)
    session.flush()

    if role_names:
        for r_name in role_names:
            role = get_role_by_name(session, r_name)
            if role:
                user_role = UserRole(
                    user_id=user.id,
                    role_id=role.id,
                    assigned_at=now,
                    assigned_by_user_id=assigned_by_user_id,
                )
                session.add(user_role)
        session.flush()

    return get_user_by_id(session, user.id) or user


def update_user(
    session: Session,
    user: User,
    *,
    is_active: bool | None = None,
    role_names: list[str] | None = None,
    assigned_by_user_id: uuid.UUID | None = None,
) -> User:
    if is_active is not None:
        user.is_active = is_active

    if role_names is not None:
        # Clear existing roles
        for r in list(user.roles):
            session.delete(r)
        session.flush()

        now = datetime.now(UTC)
        for r_name in role_names:
            role = get_role_by_name(session, r_name)
            if role:
                session.add(
                    UserRole(
                        user_id=user.id,
                        role_id=role.id,
                        assigned_at=now,
                        assigned_by_user_id=assigned_by_user_id,
                    )
                )
        session.flush()

    return get_user_by_id(session, user.id) or user


def create_user_session(
    session: Session,
    *,
    user_id: uuid.UUID,
    token_id: str,
    expires_at: datetime,
    user_agent: str | None = None,
) -> UserSession:
    user_session = UserSession(
        user_id=user_id,
        token_id=token_id,
        created_at=datetime.now(UTC),
        expires_at=expires_at,
        user_agent=user_agent,
    )
    session.add(user_session)
    session.flush()
    return user_session


def get_user_session_by_token_id(session: Session, token_id: str) -> UserSession | None:
    statement = select(UserSession).where(UserSession.token_id == token_id)
    return session.scalar(statement)


def revoke_user_session(session: Session, token_id: str) -> bool:
    user_session = get_user_session_by_token_id(session, token_id)
    if user_session and user_session.revoked_at is None:
        user_session.revoked_at = datetime.now(UTC)
        session.flush()
        return True
    return False


def revoke_all_user_sessions(session: Session, user_id: uuid.UUID) -> int:
    now = datetime.now(UTC)
    active = session.scalars(
        select(UserSession).where(
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
    ).all()
    for row in active:
        row.revoked_at = now
    if active:
        session.flush()
    return len(active)


def replace_recovery_codes(
    session: Session,
    user_id: uuid.UUID,
    hashed_pairs: list[tuple[str, str]],
) -> None:
    session.execute(
        delete(PasswordRecoveryCode).where(PasswordRecoveryCode.user_id == user_id)
    )
    now = datetime.now(UTC)
    for salt, code_hash in hashed_pairs:
        session.add(
            PasswordRecoveryCode(
                user_id=user_id,
                code_salt=salt,
                code_hash=code_hash,
                created_at=now,
                used_at=None,
            )
        )
    session.flush()


def list_unused_recovery_codes(
    session: Session, user_id: uuid.UUID
) -> Sequence[PasswordRecoveryCode]:
    return session.scalars(
        select(PasswordRecoveryCode).where(
            PasswordRecoveryCode.user_id == user_id,
            PasswordRecoveryCode.used_at.is_(None),
        )
    ).all()


def count_recovery_codes(session: Session, user_id: uuid.UUID) -> tuple[int, int]:
    total = int(
        session.scalar(
            select(func.count())
            .select_from(PasswordRecoveryCode)
            .where(PasswordRecoveryCode.user_id == user_id)
        )
        or 0
    )
    remaining = int(
        session.scalar(
            select(func.count())
            .select_from(PasswordRecoveryCode)
            .where(
                PasswordRecoveryCode.user_id == user_id,
                PasswordRecoveryCode.used_at.is_(None),
            )
        )
        or 0
    )
    return remaining, total
