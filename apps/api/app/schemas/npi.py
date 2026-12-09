import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class NPISearchRequest(BaseModel):
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    organization_name: str | None = Field(default=None, max_length=200)
    npi: str | None = Field(default=None, max_length=10)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, min_length=2, max_length=2)
    postal_code: str | None = Field(default=None, max_length=15)
    specialty: str | None = Field(default=None, max_length=160)
    limit: int = Field(default=10, ge=1, le=50)
    bypass_cache: bool = False

    @field_validator("npi")
    @classmethod
    def check_npi(cls, v: str | None) -> str | None:
        if v is not None:
            clean = v.strip()
            if not clean.isdigit() or len(clean) != 10:
                raise ValueError("NPI must be exactly 10 digits")
            return clean
        return None

    @field_validator("state")
    @classmethod
    def check_state(cls, v: str | None) -> str | None:
        if v is not None:
            return v.strip().upper()
        return None


class NPIRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    npi: str
    entity_type: Literal["Individual", "Organization"]
    is_organization: bool
    display_name: str
    first_name: str | None = None
    last_name: str | None = None
    middle_name: str | None = None
    organization_name: str | None = None
    credential: str | None = None
    authorized_official_name: str | None = None
    authorized_official_title: str | None = None
    gender: str | None = None
    status: str | None = None
    enumeration_date: str | None = None
    last_updated: str | None = None
    primary_taxonomy_code: str | None = None
    primary_specialty: str | None = None
    taxonomies: list[dict[str, Any]] = Field(default_factory=list)
    addresses: list[dict[str, Any]] = Field(default_factory=list)
    practice_locations: list[dict[str, Any]] = Field(default_factory=list)
    local_match_type: str | None = None
    local_entity_id: uuid.UUID | None = None
    local_match_confidence: float | None = None


class NPISearchResponse(BaseModel):
    success: bool
    cached: bool
    count: int
    results: list[NPIRecord]


class NPIImportRequest(BaseModel):
    npi: str = Field(min_length=10, max_length=10)
    practice_id: uuid.UUID | None = None
    auto_affiliate: bool = True

    @field_validator("npi")
    @classmethod
    def check_npi(cls, v: str) -> str:
        clean = v.strip()
        if not clean.isdigit() or len(clean) != 10:
            raise ValueError("NPI must be exactly 10 digits")
        return clean


class NPIImportResponse(BaseModel):
    success: bool
    entity_type: Literal["provider", "practice"]
    entity_id: uuid.UUID
    npi: str
    display_name: str
    message: str

