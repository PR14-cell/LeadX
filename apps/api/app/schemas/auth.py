import re
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not _EMAIL_PATTERN.match(cleaned):
        raise ValueError("Invalid email address format")
    return cleaned


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email(v)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    is_active: bool
    mfa_enabled: bool
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    last_login_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)
    roles: list[str] = Field(default_factory=lambda: ["viewer"])

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email(v)


class UserUpdate(BaseModel):
    is_active: bool | None = None
    roles: list[str] | None = None


class RoleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    permissions: list[str]
    is_system_role: bool


class RoleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    description: str = Field(min_length=2, max_length=300)
    permissions: list[str] = Field(default_factory=list)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    user: UserRead
    recovery_codes: list[str] | None = None


class AuthStatusResponse(BaseModel):
    initialized: bool
    standalone_mode: bool = False


class RecoveryCodesStatusResponse(BaseModel):
    remaining_count: int
    total_count: int


class RegenerateRecoveryCodesRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)


class RegenerateRecoveryCodesResponse(BaseModel):
    recovery_codes: list[str]
    remaining_count: int


class ForgotPasswordResetRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    recovery_code: str = Field(min_length=6, max_length=64)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email(v)


class ForgotPasswordResetResponse(BaseModel):
    ok: bool
    message: str
    remaining_codes: int
