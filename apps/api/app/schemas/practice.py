from datetime import UTC, date, datetime
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

PracticeStatus = Literal["active", "inactive", "archived"]
VerificationStatus = Literal["unverified", "verified", "partially_verified", "conflicted"]


def _validate_website(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    try:
        parsed = urlsplit(value)
        valid_port = parsed.port is None or 1 <= parsed.port <= 65535
    except ValueError:
        valid_port = False
        parsed = urlsplit("")
    if (
        not valid_port
        or parsed.scheme.casefold() not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("Website URL must be an HTTP(S) URL without embedded credentials")
    return value


class PracticeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    practice_name: str = Field(min_length=1, max_length=300)
    legal_business_name: str | None = Field(default=None, max_length=300)
    dba_name: str | None = Field(default=None, max_length=300)
    organization_type: str | None = Field(default=None, max_length=80)
    website_url: str | None = Field(default=None, max_length=2048)
    main_phone: str | None = Field(default=None, max_length=40)
    fax: str | None = Field(default=None, max_length=40)
    business_email: str | None = Field(default=None, max_length=320)
    description: str | None = None
    provider_count: int | None = Field(default=None, ge=0)
    employee_count: int | None = Field(default=None, ge=0)
    location_count: int | None = Field(default=None, ge=0)
    ownership_information: dict[str, object] | None = None
    status: PracticeStatus = "active"
    verification_status: VerificationStatus = "unverified"
    first_discovered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    last_researched_at: datetime | None = None
    last_verified_at: datetime | None = None
    specialty_ids: list[UUID] = Field(default_factory=list)
    normalized_name: str | None = None
    normalized_domain: str | None = None
    normalized_phone: str | None = None

    @model_validator(mode="before")
    @classmethod
    def trim_practice_name(cls, values: object) -> object:
        if isinstance(values, dict) and isinstance(values.get("practice_name"), str):
            values = {**values, "practice_name": values["practice_name"].strip()}
        return values

    @model_validator(mode="after")
    def validate_website_url(self) -> "PracticeCreate":
        self.website_url = _validate_website(self.website_url)
        return self


class PracticeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    practice_name: str | None = Field(default=None, min_length=1, max_length=300)
    legal_business_name: str | None = Field(default=None, max_length=300)
    dba_name: str | None = Field(default=None, max_length=300)
    organization_type: str | None = Field(default=None, max_length=80)
    website_url: str | None = Field(default=None, max_length=2048)
    main_phone: str | None = Field(default=None, max_length=40)
    fax: str | None = Field(default=None, max_length=40)
    business_email: str | None = Field(default=None, max_length=320)
    description: str | None = None
    provider_count: int | None = Field(default=None, ge=0)
    employee_count: int | None = Field(default=None, ge=0)
    location_count: int | None = Field(default=None, ge=0)
    ownership_information: dict[str, object] | None = None
    status: PracticeStatus | None = None
    verification_status: VerificationStatus | None = None
    last_researched_at: datetime | None = None
    last_verified_at: datetime | None = None
    specialty_ids: list[UUID] | None = None

    @model_validator(mode="before")
    @classmethod
    def trim_practice_name(cls, values: object) -> object:
        if isinstance(values, dict) and isinstance(values.get("practice_name"), str):
            values = {**values, "practice_name": values["practice_name"].strip()}
        return values

    @model_validator(mode="after")
    def validate_update(self) -> "PracticeUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        if "practice_name" in self.model_fields_set and self.practice_name is None:
            raise ValueError("practice_name cannot be null")
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status cannot be null")
        if "verification_status" in self.model_fields_set and self.verification_status is None:
            raise ValueError("verification_status cannot be null")
        if "specialty_ids" in self.model_fields_set and self.specialty_ids is None:
            raise ValueError("specialty_ids cannot be null")
        self.website_url = _validate_website(self.website_url)
        return self


class PracticeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: UUID
    practice_name: str
    normalized_name: str
    legal_business_name: str | None
    dba_name: str | None
    organization_type: str | None
    website_url: str | None
    normalized_domain: str | None
    main_phone: str | None
    normalized_phone: str | None
    fax: str | None
    business_email: str | None
    description: str | None
    provider_count: int | None
    employee_count: int | None
    location_count: int | None
    ownership_information: dict[str, object] | None
    ownership_type: str | None = None
    confirmed_opening_date: date | None = None
    estimated_opening_period: str | None = None
    rcm_opportunity_score: float | None = None
    verification_reliability_score: float | None = None
    identity_confidence: float | None = None
    business_existence_confidence: float | None = None
    contact_accuracy_confidence: float | None = None
    practice_independence_confidence: float | None = None
    scoring_version: str | None = None
    service_recommendations: list[str] | None = None
    status: str
    verification_status: str
    first_discovered_at: datetime
    last_researched_at: datetime | None
    last_verified_at: datetime | None
    created_at: datetime
    updated_at: datetime
    specialty_ids: list[UUID]


class PracticePage(BaseModel):
    items: list[PracticeRead]
    total: int
    limit: int
    offset: int
