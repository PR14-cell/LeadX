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
    verification_reliability_score: float = Field(default=0.0, ge=0.0, le=100.0)
    rcm_opportunity_score: float = Field(default=0.0, ge=0.0, le=100.0)
    ownership_type: str = "unknown"
    service_recommendations: list[str] = Field(default_factory=list)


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
    enrichment_status: Literal[
        "verified", "not_found", "lookup_failed", "partially_enriched"
    ] = "verified"
    error_detail: str | None = None
    name: str | None = None
    specialty: str | None = None
    state: str | None = None
    city: str | None = None
    enumeration_date: str | None = None
    entity_type: str | None = None
    lead_score: float | None = None
    verification_score: float | None = None
    rcm_opportunity_score: float | None = None
    tier: str | None = None
    ehr_detected: list[str] = Field(default_factory=list)
    service_recommendations: list[str] = Field(default_factory=list)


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
    task_complexity: Literal["routine", "complex"] = "routine"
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
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: int = 0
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
    category: str = Field(default="Cardiology", min_length=1, max_length=160)
    categories: list[str] = Field(default_factory=list)
    country: str = Field(default="US", max_length=10)
    state: str = Field(default="IL", max_length=120)
    states: list[str] = Field(default_factory=list)
    city: str | None = Field(default=None, max_length=160)
    postal_code: str | None = Field(default=None, max_length=80)
    office_size: Literal["any", "solo", "small", "medium", "enterprise"] = "any"
    priority_mode: Literal["new_direct", "balanced", "enterprise"] = "new_direct"
    limit: int = Field(default=25, ge=1, le=500)
    all_available: bool = False
    max_reviews: int | None = Field(default=None, ge=0, le=10000)
    line_filter: Literal[
        "any", "direct_local", "verified_direct", "likely_direct", "new_small_direct"
    ] = "any"
    exclude_chains: bool = False
    excluded_brands: list[str] = Field(default_factory=list)
    dedupe_shared_directors: bool = False
    force_refresh: bool = False
    allow_demo_fallback: bool = False
    sources: DiscoverySourcesConfig = Field(default_factory=DiscoverySourcesConfig)
    api_overrides: RuntimeApiOverrides | None = None


class RecordsExcelExportRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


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
    npi_status: Literal[
        "verified", "not_found", "lookup_failed", "partially_enriched", "unchecked"
    ] = "unchecked"
    enumeration_date: str | None = None
    provider_npi_enumeration_date: str | None = None
    organization_npi_enumeration_date: str | None = None
    confirmed_opening_date: str | None = None
    estimated_opening_period: str | None = None
    recency_confidence: Literal["confirmed", "estimated", "unknown"] = "unknown"
    domain_registered_date: str | None = None
    domain_age_days: int | None = None
    is_newly_opened: bool = False
    phone: str | None = None
    primary_phone: str | None = None
    phone_type: Literal[
        "verified_direct",
        "likely_direct",
        "main_reception",
        "shared_reception",
        "centralized_scheduling",
        "likely_ivr",
        "toll_free",
        "fax",
        "unknown",
        "direct_local",
    ] = "unknown"
    phone_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    phone_type_note: str | None = None
    ownership_type: Literal[
        "solo_independent",
        "small_group_independent",
        "corporate_chain",
        "hospital_health_system",
        "pe_backed_mso",
        "unknown",
    ] = "unknown"
    ownership_note: str | None = None
    priority_reasons: list[str] = Field(default_factory=list)
    email: str | None = None
    emails: list[str] = Field(default_factory=list)
    email_mx_valid: bool | None = None
    website_url: str | None = None
    website_footprint: Literal["none", "minimal_booking", "full_site"] = "none"
    website_match_score: int | None = None
    website_match_status: str | None = None
    website_match_reasons: list[str] = Field(default_factory=list)
    site_status: str = "no_site"
    page_title: str | None = None
    booking_cta_found: bool = False
    users_count: int = Field(default=1, ge=1)
    address_provider_density: int = Field(default=1, ge=1)
    shared_director_count: int = Field(default=1, ge=1)
    chain_matched: str | None = None
    office_size_label: str = "Solo (1 user)"
    rating: float | None = None
    reviews_count: int | None = None
    review_status: Literal["unknown", "zero_verified", "low", "established"] = "unknown"
    business_status: str | None = None
    lead_score: float = Field(ge=0.0, le=100.0)
    verification_score: float | None = Field(default=None, ge=0.0, le=100.0)
    rcm_opportunity_score: float | None = Field(default=None, ge=0.0, le=100.0)
    identity_confidence: float | None = Field(default=None, ge=0.0, le=100.0)
    business_existence_confidence: float | None = Field(default=None, ge=0.0, le=100.0)
    contact_accuracy_confidence: float | None = Field(default=None, ge=0.0, le=100.0)
    practice_independence_confidence: float | None = Field(default=None, ge=0.0, le=100.0)
    scoring_version: str | None = None
    score_explanations: dict[str, list[str]] = Field(default_factory=dict)
    source_reliability_score: float = Field(default=0.0, ge=0.0, le=1.0)
    service_recommendations: list[str] = Field(default_factory=list)
    rcm_signals: dict[str, Any] = Field(default_factory=dict)
    activity_signals: list[str] = Field(default_factory=list)
    field_evidence: dict[str, dict[str, Any]] = Field(default_factory=dict)
    data_quality_issues: list[dict[str, Any]] = Field(default_factory=list)
    is_demo_data: bool = False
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
    strategy_version_tag: str | None = None
    token_usage: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    items: list[DiscoveredLeadItem] = Field(default_factory=list)


class DeduplicateRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class DeduplicateResponse(BaseModel):
    before_count: int
    after_count: int
    duplicates_removed: int
    matched_rules: list[str] = Field(default_factory=list)
    items: list[dict[str, Any]] = Field(default_factory=list)


class DuplicatePairPreview(BaseModel):
    pair_id: str
    primary: dict[str, Any]
    duplicate: dict[str, Any]
    matched_signals: list[str] = Field(default_factory=list)


class DeduplicatePreviewResponse(BaseModel):
    total_checked: int
    duplicate_count: int
    pairs: list[DuplicatePairPreview] = Field(default_factory=list)


class WebhookExportRequest(BaseModel):
    webhook_url: str = Field(min_length=8, max_length=2048)
    leads: list[dict[str, Any]] = Field(min_length=1, max_length=500)


class WebhookExportResponse(BaseModel):
    ok: bool
    status_code: int | None = None
    sent_count: int = 0
    message: str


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
    cms_npi_health: Literal["healthy", "degraded", "paused", "unconfigured"] = "unconfigured"
    cms_npi_cooldown_sec: float = 0.0
    cms_npi_health_message: str | None = None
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


class OutboundSafetySettings(BaseModel):
    api_max_concurrency: int = Field(default=2, ge=1, le=10)
    web_max_concurrency: int = Field(default=1, ge=1, le=6)
    min_delay_ms: int = Field(default=350, ge=0, le=10000)
    jitter_ms: int = Field(default=250, ge=0, le=10000)
    max_retries: int = Field(default=2, ge=0, le=5)
    circuit_failures: int = Field(default=3, ge=1, le=20)
    circuit_cooldown_sec: int = Field(default=120, ge=10, le=3600)
    enable_browser_enrichment: bool = False
    browser_ws_configured: bool = False
    google_places_daily_quota: int = Field(default=500, ge=0, le=100000)
    places_requests_today: int = 0
    rdap_lookup_enabled: bool = True


class HostHealthItem(BaseModel):
    host: str
    state: Literal["healthy", "degraded", "open"]
    cooldown_remaining_sec: float = 0.0
    consecutive_failures: int = 0
    total_requests: int = 0
    total_retries: int = 0
    total_blocked: int = 0
    last_status: int | None = None
    last_reason: str | None = None


class VaultEncryptionMeta(BaseModel):
    exists: bool = False
    version: int = 2
    scheme: str = "aes-256-gcm"
    key_id: str | None = None


class SecretsStatusResponse(BaseModel):
    npi_registry_status: Literal["live", "unconfigured"] = "unconfigured"
    npi_registry_url: str
    ai_provider: Literal["auto", "gemini", "openai", "heuristic"] = "auto"
    active_ai_model: str
    cms_nppes: KeySlotStatus
    google_maps: KeySlotStatus
    gemini: KeySlotStatus
    openai: KeySlotStatus
    outbound_safety: OutboundSafetySettings = Field(default_factory=OutboundSafetySettings)
    host_health: list[HostHealthItem] = Field(default_factory=list)
    vault_encryption: VaultEncryptionMeta = Field(default_factory=VaultEncryptionMeta)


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
    outbound_api_max_concurrency: int | None = Field(default=None, ge=1, le=10)
    outbound_web_max_concurrency: int | None = Field(default=None, ge=1, le=6)
    outbound_min_delay_ms: int | None = Field(default=None, ge=0, le=10000)
    outbound_jitter_ms: int | None = Field(default=None, ge=0, le=10000)
    outbound_max_retries: int | None = Field(default=None, ge=0, le=5)
    outbound_circuit_failures: int | None = Field(default=None, ge=1, le=20)
    outbound_circuit_cooldown_sec: int | None = Field(default=None, ge=10, le=3600)
    google_places_daily_quota: int | None = Field(default=None, ge=0, le=100000)
    rdap_lookup_enabled: bool | None = None


class DeepInspectRequest(BaseModel):
    website_url: str = Field(min_length=3, max_length=2048)


class DeepInspectResponse(BaseModel):
    website_url: str
    mode: str
    reachable: bool
    site_status: str
    page_title: str | None = None
    booking_cta_found: bool = False
    email: str | None = None
    emails: list[str] = Field(default_factory=list)
    email_mx_valid: bool | None = None
    linkedin_url: str | None = None
    facebook_url: str | None = None
    instagram_url: str | None = None
    detected_ehr: list[str] = Field(default_factory=list)
    detected_portal: str | None = None
    estimated_providers_onsite: int = 0
    note: str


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
    outreach_status: Literal["new", "contacted", "qualified", "archived"] | None = None
    crm_notes: str | None = Field(default=None, max_length=2000)
    crm_tags: list[str] | None = None
    follow_up_date: str | None = Field(default=None, max_length=32)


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


class WarmCacheRequest(BaseModel):
    limit: int = Field(default=3, ge=1, le=10)


class WarmCacheResponse(BaseModel):
    warmed_count: int
    skipped_count: int = 0
    stopped_early: bool = False
    warnings: list[str] = Field(default_factory=list)
    warmed_queries: list[str] = Field(default_factory=list)


class VaultRecoveryExportRequest(BaseModel):
    recovery_passphrase: str = Field(min_length=12, max_length=256, repr=False)


class VaultRecoveryExportResponse(BaseModel):
    bundle: dict[str, Any]
    key_id: str


class VaultRecoveryRestoreRequest(BaseModel):
    bundle: dict[str, Any]
    recovery_passphrase: str = Field(min_length=1, max_length=256, repr=False)


class VaultRecoveryRestoreResponse(BaseModel):
    restored: bool
    key_id: str


FeedbackType = Literal[
    "correct_practice",
    "wrong_practice",
    "correct_provider_affiliation",
    "incorrect_provider_affiliation",
    "correct_phone",
    "disconnected_phone",
    "shared_reception",
    "direct_office_line_confirmed",
    "independent_practice",
    "corporate_owned_practice",
    "decision_maker_identified",
    "interested",
    "not_interested",
    "follow_up_required",
    "converted_customer",
]


class DiscoveryRunRead(BaseModel):
    id: uuid.UUID
    query_summary: str
    status: str
    strategy_version_tag: str
    cursor_state: dict[str, Any] | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    source_calls: int = 0
    cache_hits: int = 0
    leads_found: int = 0
    verified_independent_count: int = 0
    high_priority_rcm_count: int = 0
    duplicates_removed: int = 0
    duration_ms: int | None = None
    error_message: str | None = None
    result_summary: dict[str, Any] | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime | None = None


class VerificationQueueItemRead(BaseModel):
    id: uuid.UUID
    subject_id: uuid.UUID
    practice_id: uuid.UUID | None = None
    practice_name: str | None = None
    field_name: str
    issue_category: str
    priority_score: float
    expected_value: float = 0.5
    recommended_action: str | None = None
    status: str
    attempts: int = 0
    last_error: str | None = None
    resolution_note: str | None = None
    resolved_at: datetime | None = None
    created_at: datetime | None = None


class VerificationResolveRequest(BaseModel):
    mark_unresolved_reason: str | None = Field(default=None, max_length=1000)


class LeadFeedbackCreateRequest(BaseModel):
    subject_id: uuid.UUID | None = None
    practice_id: uuid.UUID | None = None
    practice_name: str | None = Field(default=None, max_length=255)
    npi: str | None = Field(default=None, max_length=20)
    website_url: str | None = Field(default=None, max_length=512)
    phone: str | None = Field(default=None, max_length=64)
    feedback_type: FeedbackType
    outcome_value: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=1000)
    source_name: str | None = Field(default=None, max_length=120)


class LeadFeedbackRead(BaseModel):
    id: uuid.UUID
    subject_id: uuid.UUID
    feedback_type: str
    outcome_value: str | None = None
    notes: str | None = None
    source_name: str | None = None
    strategy_version_tag: str | None = None
    scoring_version: str | None = None
    created_at: datetime | None = None


class VersionRollbackRequest(BaseModel):
    version_tag: str = Field(min_length=2, max_length=64)


class StrategyConfigRead(BaseModel):
    id: uuid.UUID
    version_tag: str
    description: str | None = None
    source_priors: dict[str, Any] | None = None
    decision_thresholds: dict[str, Any] | None = None
    metrics_snapshot: dict[str, Any] | None = None
    is_active: bool
    is_baseline: bool
    parent_version_tag: str | None = None
    created_at: datetime | None = None


class ScoringVersionRead(BaseModel):
    id: uuid.UUID
    version_tag: str
    weights: dict[str, Any] | None = None
    identity_gate_threshold: float
    calibration_notes: str | None = None
    evaluation_metrics: dict[str, Any] | None = None
    is_active: bool
    created_at: datetime | None = None





