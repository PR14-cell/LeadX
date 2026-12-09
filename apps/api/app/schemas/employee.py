import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EmploymentStatus = Literal["current", "former", "unknown"]
VerificationStatus = Literal["unverified", "verified", "rejected"]


class PersonCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=120)
    middle_name: str | None = Field(default=None, max_length=120)
    last_name: str = Field(min_length=1, max_length=120)
    professional_profile_url: str | None = Field(default=None, max_length=2048)
    alternate_profile_urls: list[str] = Field(default_factory=list)


class PersonRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    first_name: str
    middle_name: str | None = None
    last_name: str
    full_name: str
    professional_profile_url: str | None = None
    alternate_profile_urls: list[str] = Field(default_factory=list)


class EmployeeCreate(BaseModel):
    person: PersonCreate
    practice_id: uuid.UUID
    location_id: uuid.UUID | None = None
    job_title: str = Field(min_length=1, max_length=180)
    department: str | None = Field(default=None, max_length=120)
    seniority: str | None = Field(default=None, max_length=80)
    employment_status: EmploymentStatus = "current"
    verification_status: VerificationStatus = "unverified"
    confidence_score: float | None = Field(default=None, ge=0.0, le=1.0)
    evidence_notes: str | None = None


class EmployeeUpdate(BaseModel):
    location_id: uuid.UUID | None = None
    job_title: str | None = Field(default=None, min_length=1, max_length=180)
    department: str | None = Field(default=None, max_length=120)
    seniority: str | None = Field(default=None, max_length=80)
    employment_status: EmploymentStatus | None = None
    verification_status: VerificationStatus | None = None
    confidence_score: float | None = Field(default=None, ge=0.0, le=1.0)
    evidence_notes: str | None = None


class EmployeeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    person_id: uuid.UUID
    person: PersonRead
    practice_id: uuid.UUID
    location_id: uuid.UUID | None = None
    job_title: str
    normalized_title: str
    department: str | None = None
    seniority: str | None = None
    employment_status: str
    verification_status: str
    confidence_score: float | None = None
    evidence_notes: str | None = None
    first_discovered_at: datetime
    last_researched_at: datetime | None = None
    last_verified_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class EmployeePage(BaseModel):
    items: list[EmployeeRead]
    total: int
    limit: int
    offset: int
