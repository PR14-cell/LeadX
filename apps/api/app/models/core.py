import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin


class Practice(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "practices"
    __table_args__ = (
        CheckConstraint("provider_count IS NULL OR provider_count >= 0"),
        CheckConstraint("employee_count IS NULL OR employee_count >= 0"),
        CheckConstraint("location_count IS NULL OR location_count >= 0"),
        Index("ix_practices_normalized_name", "normalized_name"),
        Index("ix_practices_phone", "normalized_phone"),
        Index(
            "uq_practices_normalized_domain",
            "normalized_domain",
            unique=True,
            postgresql_where=text("normalized_domain IS NOT NULL"),
            sqlite_where=text("normalized_domain IS NOT NULL"),
        ),
        Index(
            "uq_practices_name_phone",
            "normalized_name",
            "normalized_phone",
            unique=True,
            postgresql_where=text("normalized_phone IS NOT NULL"),
            sqlite_where=text("normalized_phone IS NOT NULL"),
        ),
        Index(
            "uq_practices_name_without_contact",
            "normalized_name",
            unique=True,
            postgresql_where=text("normalized_domain IS NULL AND normalized_phone IS NULL"),
            sqlite_where=text("normalized_domain IS NULL AND normalized_phone IS NULL"),
        ),
        Index("ix_practices_verification_status", "verification_status"),
    )

    practice_name: Mapped[str] = mapped_column(String(300), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(300), nullable=False)
    legal_business_name: Mapped[str | None] = mapped_column(String(300))
    dba_name: Mapped[str | None] = mapped_column(String(300))
    organization_type: Mapped[str | None] = mapped_column(String(80))
    website_url: Mapped[str | None] = mapped_column(String(2048))
    normalized_domain: Mapped[str | None] = mapped_column(String(253))
    main_phone: Mapped[str | None] = mapped_column(String(40))
    normalized_phone: Mapped[str | None] = mapped_column(String(20))
    fax: Mapped[str | None] = mapped_column(String(40))
    business_email: Mapped[str | None] = mapped_column(String(320))
    description: Mapped[str | None] = mapped_column(Text)
    provider_count: Mapped[int | None]
    employee_count: Mapped[int | None]
    location_count: Mapped[int | None]
    ownership_information: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    ownership_type: Mapped[str | None] = mapped_column(String(50))
    confirmed_opening_date: Mapped[date | None] = mapped_column(Date)
    estimated_opening_period: Mapped[str | None] = mapped_column(String(80))
    rcm_opportunity_score: Mapped[float | None] = mapped_column(Float)
    verification_reliability_score: Mapped[float | None] = mapped_column(Float)
    identity_confidence: Mapped[float | None] = mapped_column(Float)
    business_existence_confidence: Mapped[float | None] = mapped_column(Float)
    contact_accuracy_confidence: Mapped[float | None] = mapped_column(Float)
    practice_independence_confidence: Mapped[float | None] = mapped_column(Float)
    scoring_version: Mapped[str | None] = mapped_column(String(40))
    service_recommendations: Mapped[list[str] | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="active")
    verification_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="unverified"
    )
    first_discovered_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_researched_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    locations: Mapped[list["Location"]] = relationship(back_populates="practice")
    employees: Mapped[list["Employee"]] = relationship(back_populates="practice")
    contacts: Mapped[list["BusinessContact"]] = relationship(back_populates="practice")
    specialties: Mapped[list["PracticeSpecialty"]] = relationship(back_populates="practice")


class Location(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "practice_locations"
    __table_args__ = (
        CheckConstraint("latitude IS NULL OR (latitude >= -90 AND latitude <= 90)"),
        CheckConstraint("longitude IS NULL OR (longitude >= -180 AND longitude <= 180)"),
        Index("ix_practice_locations_practice", "practice_id"),
        Index("ix_practice_locations_address", "normalized_address"),
        Index("ix_practice_locations_postal", "state", "zip_code"),
    )

    practice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("practices.id", ondelete="RESTRICT"), nullable=False
    )
    facility_name: Mapped[str] = mapped_column(String(300), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(300), nullable=False)
    address_line_1: Mapped[str] = mapped_column(String(300), nullable=False)
    address_line_2: Mapped[str | None] = mapped_column(String(300))
    normalized_address: Mapped[str] = mapped_column(String(700), nullable=False)
    city: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str] = mapped_column(String(2), nullable=False)
    zip_code: Mapped[str] = mapped_column(String(15), nullable=False)
    county: Mapped[str | None] = mapped_column(String(120))
    country: Mapped[str] = mapped_column(String(2), nullable=False, default="US")
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    phone: Mapped[str | None] = mapped_column(String(40))
    normalized_phone: Mapped[str | None] = mapped_column(String(20))
    phone_type: Mapped[str | None] = mapped_column(String(40))
    phone_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    fax: Mapped[str | None] = mapped_column(String(40))
    email: Mapped[str | None] = mapped_column(String(320))
    website_url: Mapped[str | None] = mapped_column(String(2048))
    facility_type: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="active")
    first_discovered_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_researched_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    practice: Mapped[Practice] = relationship(back_populates="locations")
    employees: Mapped[list["Employee"]] = relationship(back_populates="location")
    contacts: Mapped[list["BusinessContact"]] = relationship(back_populates="location")


class Person(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "people"
    __table_args__ = (Index("ix_people_normalized_name", "normalized_name"),)

    first_name: Mapped[str] = mapped_column(String(120), nullable=False)
    middle_name: Mapped[str | None] = mapped_column(String(120))
    last_name: Mapped[str] = mapped_column(String(120), nullable=False)
    full_name: Mapped[str] = mapped_column(String(300), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(300), nullable=False)
    professional_profile_url: Mapped[str | None] = mapped_column(String(2048), unique=True)
    alternate_profile_urls: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    provider: Mapped["Provider | None"] = relationship(back_populates="person", uselist=False)
    employee: Mapped["Employee | None"] = relationship(back_populates="person", uselist=False)
    contacts: Mapped[list["BusinessContact"]] = relationship(back_populates="person")


class Provider(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "providers"
    __table_args__ = (
        CheckConstraint("length(npi) = 10", name="ck_providers_npi_length"),
        Index("ix_providers_specialty", "primary_specialty"),
    )

    person_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("people.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    npi: Mapped[str] = mapped_column(String(10), nullable=False, unique=True)
    credentials: Mapped[str | None] = mapped_column(String(80))
    taxonomy_code: Mapped[str | None] = mapped_column(String(20), index=True)
    primary_specialty: Mapped[str | None] = mapped_column(String(160))
    npi_enumeration_date: Mapped[date | None] = mapped_column(Date)
    professional_status: Mapped[str | None] = mapped_column(String(60))
    gender: Mapped[str | None] = mapped_column(String(40))
    education_training: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    public_contact_details: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    first_discovered_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_researched_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="active")

    person: Mapped[Person] = relationship(back_populates="provider")
    affiliations: Mapped[list["ProviderAffiliation"]] = relationship(back_populates="provider")
    specialties: Mapped[list["ProviderSpecialty"]] = relationship(back_populates="provider")
    contacts: Mapped[list["BusinessContact"]] = relationship(back_populates="provider")


class Employee(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "practice_employees"
    __table_args__ = (
        CheckConstraint(
            "confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)"
        ),
        Index("ix_employees_practice_title", "practice_id", "normalized_title"),
        Index("ix_employees_location", "location_id"),
        Index("ix_employees_verification", "verification_status"),
    )

    person_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("people.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    practice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("practices.id", ondelete="RESTRICT"), nullable=False
    )
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("practice_locations.id", ondelete="RESTRICT")
    )
    job_title: Mapped[str] = mapped_column(String(180), nullable=False)
    normalized_title: Mapped[str] = mapped_column(String(180), nullable=False)
    department: Mapped[str | None] = mapped_column(String(120))
    seniority: Mapped[str | None] = mapped_column(String(80))
    employment_status: Mapped[str] = mapped_column(String(30), nullable=False, default="current")
    verification_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="unverified"
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("research_sources.id"))
    evidence_notes: Mapped[str | None] = mapped_column(Text)
    confidence_score: Mapped[float | None] = mapped_column(Float)
    first_discovered_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_researched_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    person: Mapped[Person] = relationship(back_populates="employee")
    practice: Mapped[Practice] = relationship(back_populates="employees")
    location: Mapped[Location | None] = relationship(back_populates="employees")
    contacts: Mapped[list["BusinessContact"]] = relationship(back_populates="employee")


class BusinessContact(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "business_contacts"
    __table_args__ = (
        CheckConstraint(
            "confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)"
        ),
        CheckConstraint("provider_id IS NULL OR employee_id IS NULL"),
        Index("ix_business_contacts_practice", "practice_id"),
        Index("ix_business_contacts_person", "person_id"),
        Index("ix_business_contacts_normalized_value", "contact_type", "normalized_value"),
    )

    practice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("practices.id", ondelete="RESTRICT"), nullable=False
    )
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("practice_locations.id", ondelete="RESTRICT")
    )
    person_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("people.id", ondelete="RESTRICT")
    )
    provider_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("providers.id", ondelete="RESTRICT")
    )
    employee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("practice_employees.id", ondelete="RESTRICT")
    )
    contact_type: Mapped[str] = mapped_column(String(30), nullable=False)
    value: Mapped[str] = mapped_column(String(500), nullable=False)
    normalized_value: Mapped[str] = mapped_column(String(500), nullable=False)
    primary_contact: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verification_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="unverified"
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("research_sources.id"))
    confidence_score: Mapped[float | None] = mapped_column(Float)
    last_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    practice: Mapped[Practice] = relationship(back_populates="contacts")
    location: Mapped[Location | None] = relationship(back_populates="contacts")
    person: Mapped[Person | None] = relationship(back_populates="contacts")
    provider: Mapped[Provider | None] = relationship(back_populates="contacts")
    employee: Mapped[Employee | None] = relationship(back_populates="contacts")


class ProviderAffiliation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "provider_affiliations"
    __table_args__ = (
        CheckConstraint("end_date IS NULL OR start_date IS NULL OR end_date >= start_date"),
        Index("ix_affiliations_provider", "provider_id"),
        Index("ix_affiliations_practice", "practice_id"),
        Index("ix_affiliations_location", "location_id"),
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("providers.id", ondelete="RESTRICT"), nullable=False
    )
    practice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("practices.id", ondelete="RESTRICT"), nullable=False
    )
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("practice_locations.id", ondelete="RESTRICT")
    )
    role: Mapped[str | None] = mapped_column(String(120))
    specialty: Mapped[str | None] = mapped_column(String(160))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verification_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="unverified"
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("research_sources.id"))
    evidence_summary: Mapped[str | None] = mapped_column(Text)

    provider: Mapped[Provider] = relationship(back_populates="affiliations")
    practice: Mapped[Practice] = relationship()
    location: Mapped[Location | None] = relationship()


class Specialty(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "specialties"

    canonical_name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    normalized_name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    category: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ProviderSpecialty(Base):
    __tablename__ = "provider_specialties"
    __table_args__ = (UniqueConstraint("provider_id", "specialty_id"),)

    provider_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("providers.id", ondelete="RESTRICT"), primary_key=True
    )
    specialty_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("specialties.id", ondelete="RESTRICT"), primary_key=True
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    provider: Mapped[Provider] = relationship(back_populates="specialties")
    specialty: Mapped[Specialty] = relationship()


class PracticeSpecialty(Base):
    __tablename__ = "practice_specialties"
    __table_args__ = (UniqueConstraint("practice_id", "specialty_id"),)

    practice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("practices.id", ondelete="RESTRICT"), primary_key=True
    )
    specialty_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("specialties.id", ondelete="RESTRICT"), primary_key=True
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    practice: Mapped[Practice] = relationship(back_populates="specialties")
    specialty: Mapped[Specialty] = relationship()


class TaxonomyMapping(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "taxonomy_mappings"

    taxonomy_code: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    taxonomy_description: Mapped[str | None] = mapped_column(String(300))
    specialty_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("specialties.id", ondelete="RESTRICT"), nullable=False
    )
    specialty: Mapped[Specialty] = relationship()


class WebsiteIntelligence(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "website_intelligence"
    __table_args__ = (
        UniqueConstraint("practice_id", "domain"),
        Index("ix_website_intelligence_domain", "domain"),
    )

    practice_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("practices.id", ondelete="RESTRICT"), nullable=False
    )
    website_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    domain: Mapped[str] = mapped_column(String(253), nullable=False)
    availability_status: Mapped[str] = mapped_column(String(30), nullable=False, default="unknown")
    technology_signals: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    patient_portal_signal: Mapped[str | None] = mapped_column(String(120))
    scheduling_software_signal: Mapped[str | None] = mapped_column(String(120))
    ehr_signal: Mapped[str | None] = mapped_column(String(120))
    billing_platform_signal: Mapped[str | None] = mapped_column(String(120))
    source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("research_sources.id"))
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
