import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LocationCreate(BaseModel):
    practice_id: uuid.UUID
    facility_name: str = Field(min_length=1, max_length=300)
    address_line_1: str = Field(min_length=1, max_length=300)
    address_line_2: str | None = Field(default=None, max_length=300)
    city: str = Field(min_length=1, max_length=120)
    state: str = Field(min_length=2, max_length=2)
    zip_code: str = Field(min_length=3, max_length=15)
    county: str | None = Field(default=None, max_length=120)
    country: str = Field(default="US", min_length=2, max_length=2)
    phone: str | None = Field(default=None, max_length=40)
    fax: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=320)
    website_url: str | None = Field(default=None, max_length=2048)
    facility_type: str | None = Field(default=None, max_length=100)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)


class LocationUpdate(BaseModel):
    facility_name: str | None = Field(default=None, min_length=1, max_length=300)
    address_line_1: str | None = Field(default=None, min_length=1, max_length=300)
    address_line_2: str | None = Field(default=None, max_length=300)
    city: str | None = Field(default=None, min_length=1, max_length=120)
    state: str | None = Field(default=None, min_length=2, max_length=2)
    zip_code: str | None = Field(default=None, min_length=3, max_length=15)
    county: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    phone: str | None = Field(default=None, max_length=40)
    fax: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=320)
    website_url: str | None = Field(default=None, max_length=2048)
    facility_type: str | None = Field(default=None, max_length=100)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    status: Literal["active", "inactive", "archived"] | None = None


class LocationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    practice_id: uuid.UUID
    facility_name: str
    normalized_name: str
    address_line_1: str
    address_line_2: str | None = None
    normalized_address: str
    city: str
    state: str
    zip_code: str
    county: str | None = None
    country: str
    latitude: float | None = None
    longitude: float | None = None
    phone: str | None = None
    normalized_phone: str | None = None
    fax: str | None = None
    email: str | None = None
    website_url: str | None = None
    facility_type: str | None = None
    status: str
    first_discovered_at: datetime
    last_researched_at: datetime | None = None
    last_verified_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class LocationPage(BaseModel):
    items: list[LocationRead]
    total: int
    limit: int
    offset: int

