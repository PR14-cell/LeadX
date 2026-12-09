import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class TechnologySignal(BaseModel):
    category: str
    name: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_snippet: str | None = None


class WebsiteResearchRequest(BaseModel):
    practice_id: uuid.UUID
    url: str | None = Field(default=None, max_length=2048)
    force_refresh: bool = False


class WebsiteIntelligenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    practice_id: uuid.UUID
    website_url: str
    domain: str
    availability_status: str
    technology_signals: list[TechnologySignal] = Field(default_factory=list)
    patient_portal_signal: str | None = None
    scheduling_software_signal: str | None = None
    ehr_signal: str | None = None
    billing_platform_signal: str | None = None
    last_checked_at: datetime | None = None
    last_verified_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class LeadScoreBreakdown(BaseModel):
    scale_score: float = Field(ge=0.0, le=30.0)
    technology_score: float = Field(ge=0.0, le=25.0)
    reachability_score: float = Field(ge=0.0, le=25.0)
    verification_score: float = Field(ge=0.0, le=20.0)
    total_score: float = Field(ge=0.0, le=100.0)
    tier: Literal["TIER_1_ENTERPRISE", "TIER_2_EXPANSION", "TIER_3_EMERGING", "TIER_4_UNVERIFIED"]
    summary: str
    recommended_angle: str
    signals_detected: list[str] = Field(default_factory=list)


class PracticeEnrichmentResponse(BaseModel):
    practice_id: uuid.UUID
    practice_name: str
    lead_score: LeadScoreBreakdown
    website_intelligence: WebsiteIntelligenceRead | None = None
    provider_count: int
    location_count: int
    employee_count: int


class BatchNPIEnrichmentRequest(BaseModel):
    npis: list[str] = Field(min_length=1, max_length=50)
    enrich_ehr: bool = True
    enrich_ai_score: bool = True


class BatchNPIItem(BaseModel):
    npi: str
    name: str
    specialty: str | None = None
    state: str | None = None
    city: str | None = None
    lead_score: float = 75.0
    tier: str = "TIER_2_HIGH_VALUE"
    ehr_detected: list[str] = Field(default_factory=list)


class BatchNPIEnrichmentResponse(BaseModel):
    enriched_count: int
    items: list[BatchNPIItem] = Field(default_factory=list)


class CRMSyncRequest(BaseModel):
    practice_id: uuid.UUID
    destination: Literal["hubspot", "salesforce", "webhook"] = "hubspot"
    deal_name: str | None = None
    deal_notes: str | None = None
    webhook_url: str | None = None


class CRMSyncResponse(BaseModel):
    status: Literal["success", "queued"]
    destination: str
    crm_record_id: str
    practice_id: uuid.UUID
    synced_at: datetime


class DiscrepancyItem(BaseModel):
    field: str
    cms_value: str | None = None
    scraped_value: str | None = None
    explanation: str


class RuntimeApiOverrides(BaseModel):
    google_maps_api_key: str | None = Field(default=None, repr=False)
    ai_provider: Literal["auto", "gemini", "openai", "heuristic"] | None = None
    ai_api_key: str | None = Field(default=None, repr=False)
    ai_model: str | None = None


class AICrossReferenceRequest(BaseModel):
    practice_id: uuid.UUID | None = None
    npi: str | None = None
    practice_name: str
    city: str | None = None
    state: str | None = None
    phone: str | None = None
    website_url: str | None = None
    website_text_sample: str | None = None
    npi_official_name: str | None = None
    npi_official_address: str | None = None
    npi_taxonomy: str | None = None
    api_overrides: RuntimeApiOverrides | None = None


class AICrossReferenceResponse(BaseModel):
    verification_confidence: float = Field(ge=0.0, le=100.0)
    match_status: Literal[
        "VERIFIED_EXACT", "VERIFIED_HIGH_CONFIDENCE", "PARTIAL_DISCREPANCY", "MISMATCH_ALERT"
    ]
    ai_reasoning: str
    discrepancies: list[DiscrepancyItem] = Field(default_factory=list)
    detected_ehr_tech: list[str] = Field(default_factory=list)
    detected_patient_portal: str | None = None
    b2b_sales_angle: str
    llm_model_used: str
    computed_at: datetime


class DiscoverySourcesConfig(BaseModel):
    npi: bool = True
    google_maps: bool = True
    websites: bool = True
    search_engines: bool = True
    social_media: bool = True
    doximity: bool = True
    ai_cross_reference: bool = True


class AllSourceDiscoveryRequest(BaseModel):
    category: str = Field(min_length=1, max_length=160)
    country: str = Field(default="US", max_length=10)
    state: str = Field(default="IL", max_length=20)
    city: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=15)
    office_size: Literal["any", "solo", "small", "medium", "enterprise"] = "any"
    priority_mode: Literal["new_direct", "balanced", "enterprise"] = "new_direct"
    limit: int = Field(default=10, ge=1, le=50)
    force_refresh: bool = False
    sources: DiscoverySourcesConfig = Field(default_factory=DiscoverySourcesConfig)
    api_overrides: RuntimeApiOverrides | None = None


class DiscoveredLeadItem(BaseModel):
    id: str
    provider_name: str | None = None
    facility_name: str
    name: str
    legal_name: str | None = None
    specialty: str
    address: str | None = None
    country: str = "US"
    state: str
    city: str
    postal_code: str | None = None
    npi: str
    enumeration_date: str | None = None
    is_newly_opened: bool = False
    phone: str | None = None
    primary_phone: str | None = None
    phone_type: Literal["direct_local", "toll_free", "likely_ivr", "unknown"] = "unknown"
    phone_type_note: str | None = None
    priority_reasons: list[str] = Field(default_factory=list)
    email: str | None = None
    emails: list[str] = Field(default_factory=list)
    email_mx_valid: bool | None = None
    website_url: str | None = None
    users_count: int = Field(default=1, ge=1)
    office_size_label: str = "Solo (1 user)"
    rating: float | None = None
    reviews_count: int | None = None
    business_status: str | None = None
    lead_score: float = Field(ge=0.0, le=100.0)
    tier: str
    google_maps_url: str | None = None
    yelp_url: str | None = None
    doximity_url: str | None = None
    healthgrades_url: str | None = None
    linkedin_url: str | None = None
    facebook_url: str | None = None
    instagram_url: str | None = None
    external_verified_sources: list[str] = Field(default_factory=list)
    detected_ehr: list[str] = Field(default_factory=list)
    detected_portal: str | None = None
    accepting_new_patients: bool | None = None
    telehealth_available: bool = False
    verification_confidence: float = Field(ge=0.0, le=100.0)
    match_status: str
    discrepancies_count: int = 0
    ai_reasoning: str
    b2b_sales_angle: str | None = None
    sources_scraped: list[str] = Field(default_factory=list)


class AllSourceDiscoveryResponse(BaseModel):
    query_summary: str
    source_mode: Literal[
        "live_google_maps_npi_ai", "live_google_maps_ai", "live_cms_and_ai", "offline_fallback"
    ]
    google_maps_connected: bool = False
    ai_model_used: str = "Rule-based check"
    from_cache: bool = False
    cached_at: str | None = None
    history_id: str | None = None
    duplicates_removed: int = 0
    emails_found: int = 0
    total_count: int
    items: list[DiscoveredLeadItem] = Field(default_factory=list)


class DeduplicateRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class DeduplicateResponse(BaseModel):
    before_count: int
    after_count: int
    duplicates_removed: int
    matched_rules: list[str] = Field(default_factory=list)
    items: list[dict[str, Any]] = Field(default_factory=list)


class SearchHistoryItem(BaseModel):
    id: str
    cache_key: str
    query_summary: str
    country: str
    state: str
    city: str | None = None
    postal_code: str | None = None
    category: str
    office_size: str
    total_count: int
    duplicates_removed: int
    emails_found: int
    source_mode: str
    from_cache: bool
    revalidated: bool
    created_at: str


class IntegrationsStatusResponse(BaseModel):
    npi_registry_status: Literal["live", "unconfigured"] = "unconfigured"
    npi_registry_url: str
    cms_npi_configured: bool = False
    google_maps_configured: bool
    gemini_configured: bool
    openai_configured: bool
    active_ai_model: str


class KeySlotStatus(BaseModel):
    configured: bool
    source: Literal["vault", "env", "none"]
    masked_hint: str | None = None
    model: str | None = None
    base_url: str | None = None


class SecretsStatusResponse(BaseModel):
    npi_registry_status: Literal["live", "unconfigured"] = "unconfigured"
    npi_registry_url: str
    ai_provider: Literal["auto", "gemini", "openai", "heuristic"] = "auto"
    active_ai_model: str
    cms_nppes: KeySlotStatus
    google_maps: KeySlotStatus
    gemini: KeySlotStatus
    openai: KeySlotStatus


class SaveSecretsRequest(BaseModel):
    cms_npi_url: str | None = None
    cms_npi_api_key: str | None = Field(default=None, repr=False)
    cms_npi_enabled: bool | None = None
    clear_cms_npi: bool = False
    google_maps_api_key: str | None = Field(default=None, repr=False)
    gemini_api_key: str | None = Field(default=None, repr=False)
    gemini_model: str | None = None
    openai_api_key: str | None = Field(default=None, repr=False)
    openai_model: str | None = None
    openai_base_url: str | None = None
    ai_provider: Literal["auto", "gemini", "openai", "heuristic"] | None = None
    clear_google_maps: bool = False
    clear_gemini: bool = False
    clear_openai: bool = False


class VerifySecretRequest(BaseModel):
    provider: Literal["cms_nppes", "google_maps", "gemini", "openai"]
    api_key: str | None = Field(default=None, repr=False)
    model: str | None = None
    base_url: str | None = None


class VerifySecretResponse(BaseModel):
    ok: bool
    provider: str
    message: str
    tested_model: str | None = None


class SavedLeadsUpsertRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class SavedLeadStatusPatch(BaseModel):
    outreach_status: Literal["new", "contacted", "qualified", "archived"]


class CsvEnrichRow(BaseModel):
    name: str
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str = "US"
    phone: str | None = None
    website_url: str | None = None
    npi: str | None = None
    specialty: str | None = None


class CsvEnrichRequest(BaseModel):
    rows: list[CsvEnrichRow] = Field(min_length=1, max_length=100)
    scrape_websites: bool = True
    ai_cross_reference: bool = True



