import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.employee import PersonCreate, PersonRead


class SpecialtyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    canonical_name: str
    normalized_name: str
    category: str | None = None
    is_active: bool


class ProviderAffiliationCreate(BaseModel):
    practice_id: uuid.UUID
    location_id: uuid.UUID | None = None
    role: str | None = Field(default=None, max_length=120)
    specialty: str | None = Field(default=None, max_length=160)
    start_date: date | None = None
    end_date: date | None = None
    is_primary: bool = False
    verification_status: Literal["unverified", "verified", "rejected"] = "unverified"
    evidence_summary: str | None = None


class ProviderAffiliationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    provider_id: uuid.UUID
    practice_id: uuid.UUID
    practice_name: str | None = None
    location_id: uuid.UUID | None = None
    facility_name: str | None = None
    role: str | None = None
    specialty: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    is_primary: bool
    verification_status: str
    evidence_summary: str | None = None


class ProviderCreate(BaseModel):
    person: PersonCreate
    npi: str = Field(min_length=10, max_length=10)
    credentials: str | None = Field(default=None, max_length=80)
    taxonomy_code: str | None = Field(default=None, max_length=20)
    primary_specialty: str | None = Field(default=None, max_length=160)
    professional_status: str | None = Field(default="active", max_length=60)
    gender: str | None = Field(default=None, max_length=40)
    education_training: list[dict[str, Any]] = Field(default_factory=list)
    public_contact_details: dict[str, Any] = Field(default_factory=dict)
    specialty_ids: list[uuid.UUID] = Field(default_factory=list)

    @field_validator("npi")
    @classmethod
    def validate_npi(cls, v: str) -> str:
        clean = v.strip()
        if len(clean) != 10 or not clean.isdigit():
            raise ValueError("NPI must be exactly 10 digits")
        return clean


class ProviderUpdate(BaseModel):
    credentials: str | None = Field(default=None, max_length=80)
    taxonomy_code: str | None = Field(default=None, max_length=20)
    primary_specialty: str | None = Field(default=None, max_length=160)
    professional_status: str | None = Field(default=None, max_length=60)
    gender: str | None = Field(default=None, max_length=40)
    education_training: list[dict[str, Any]] | None = None
    public_contact_details: dict[str, Any] | None = None
    status: Literal["active", "inactive", "archived"] | None = None
    specialty_ids: list[uuid.UUID] | None = None


class ProviderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    person_id: uuid.UUID
    person: PersonRead
    npi: str
    credentials: str | None = None
    taxonomy_code: str | None = None
    primary_specialty: str | None = None
    professional_status: str | None = None
    gender: str | None = None
    education_training: list[dict[str, Any]] = Field(default_factory=list)
    public_contact_details: dict[str, Any] = Field(default_factory=dict)
    status: str
    affiliations: list[ProviderAffiliationRead] = Field(default_factory=list)
    specialties: list[SpecialtyRead] = Field(default_factory=list)
    first_discovered_at: datetime
    last_researched_at: datetime | None = None
    last_verified_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ProviderPage(BaseModel):
    items: list[ProviderRead]
    total: int
    limit: int
    offset: int

