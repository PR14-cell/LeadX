export type PhoneType =
  | "verified_direct"
  | "likely_direct"
  | "main_reception"
  | "shared_reception"
  | "centralized_scheduling"
  | "likely_ivr"
  | "toll_free"
  | "fax"
  | "unknown"
  | "direct_local";

export interface Practice {
  id: string;
  name: string;
  facility_name?: string | null;
  provider_name?: string | null;
  legal_name?: string | null;
  website_url?: string | null;
  primary_phone?: string | null;
  phone_type?: PhoneType;
  phone_confidence?: number | null;
  phone_type_note?: string | null;
  npi_status?: "verified" | "not_found" | "lookup_failed" | "partially_enriched" | null;
  enumeration_date?: string | null;
  provider_npi_enumeration_date?: string | null;
  organization_npi_enumeration_date?: string | null;
  confirmed_opening_date?: string | null;
  estimated_opening_period?: string | null;
  recency_confidence?: "confirmed" | "estimated" | "unknown" | null;
  domain_registered_date?: string | null;
  domain_age_days?: number | null;
  is_newly_opened?: boolean;
  ownership_type?: string | null;
  ownership_note?: string | null;
  priority_reasons?: string[];
  primary_email?: string | null;
  emails?: string[];
  email_mx_valid?: boolean | null;
  address?: string | null;
  postal_code?: string | null;
  country?: string;
  status: "active" | "inactive" | "archived";
  verification_status: "unverified" | "in_review" | "verified" | "flagged";
  outreach_status?: "new" | "contacted" | "qualified" | "archived";
  specialty?: string;
  state?: string;
  city?: string;
  npi?: string | null;
  enrichment_status?: "verified" | "not_found" | "lookup_failed" | "partially_enriched";
  enrichment_error?: string | null;
  created_at?: string;
  updated_at?: string;
  provider_count?: number;
  users_count?: number;
  office_size_label?: string;
  address_provider_density?: number;
  shared_director_count?: number;
  website_footprint?: "none" | "minimal_booking" | "full_site";
  website_match_score?: number | null;
  website_match_status?: string | null;
  website_match_reasons?: string[];
  crm_notes?: string | null;
  crm_tags?: string[];
  follow_up_date?: string | null;
  site_status?: string;
  page_title?: string | null;
  booking_cta_found?: boolean;
  chain_matched?: string | null;
  location_count?: number;
  employee_count?: number;
  lead_score?: number;
  verification_score?: number | null;
  rcm_opportunity_score?: number | null;
  identity_confidence?: number | null;
  business_existence_confidence?: number | null;
  contact_accuracy_confidence?: number | null;
  practice_independence_confidence?: number | null;
  scoring_version?: string | null;
  score_explanations?: Record<string, string[]>;
  rcm_signals?: {
    billing_coding_hiring?: boolean;
    front_desk_hiring?: boolean;
    prior_auth_mentions?: boolean;
    accepted_insurances?: string[];
    hiring_evidence?: string[];
    new_provider_announcements?: string[];
    expansion_signals?: string[];
  };
  activity_signals?: string[];
  source_reliability_score?: number | null;
  service_recommendations?: string[];
  field_evidence?: Record<string, any>;
  data_quality_issues?: Array<Record<string, any>>;
  is_demo_data?: boolean;
  tier?: "TIER_1_ENTERPRISE" | "TIER_2_HIGH_VALUE" | "TIER_3_QUALIFIED" | "TIER_4_UNVERIFIED";
  google_rating?: number | null;
  google_reviews_count?: number | null;
  review_status?: "known" | "verified_zero" | "unknown" | string | null;
  google_maps_url?: string;
  business_status?: string | null;
  accepting_new_patients?: boolean | null;
  telehealth_available?: boolean;
  social_profiles?: {
    linkedin?: string;
    facebook?: string;
    twitter?: string;
    instagram?: string;
  };
  clinical_directories?: {
    doximity_url?: string;
    healthgrades_url?: string;
    yelp_url?: string;
  };
  external_verified_sources?: string[];
  ai_verification?: {
    confidence: number;
    match_status: string;
    discrepancies_count: number;
    reasoning?: string;
  };
  sources_scraped?: string[];
  detected_technologies?: {
    ehr?: string[];
    patient_portal?: string[];
    online_scheduling?: string[];
    telehealth?: string[];
    billing?: string[];
  };
}

export interface ExtractionTask {
  id: string;
  name: string;
  category: string;
  location: string;
  limit: number;
  status: "completed" | "running" | "failed";
  records_extracted: number;
  created_at: string;
  duration_sec: number;
  enrichments: string[];
}

export interface ScheduledScraper {
  id: string;
  name: string;
  category: string;
  state: string;
  frequency: "daily" | "weekly" | "monthly";
  destination: "webhook" | "email" | "database";
  webhook_url?: string;
  is_active: boolean;
  next_run: string;
  last_run?: string;
  leads_collected: number;
}

export interface LeadScoreBreakdown {
  practice_id: string;
  total_score: number;
  tier: "TIER_1_ENTERPRISE" | "TIER_2_HIGH_VALUE" | "TIER_3_QUALIFIED" | "TIER_4_UNVERIFIED";
  scale_score: number;
  tech_score: number;
  reachability_score: number;
  verification_score: number;
  rcm_opportunity_score?: number;
  ownership_type?: string | null;
  service_recommendations?: string[];
  breakdown: {
    scale: { score: number; max: number; details: string };
    tech: { score: number; max: number; details: string };
    reachability: { score: number; max: number; details: string };
    verification: { score: number; max: number; details: string };
  };
  rationale: string[];
  calculated_at: string;
}

export interface SalesBrief {
  angle: string;
  pitch: string;
  target_persona: string;
  urgency: "HIGH" | "MEDIUM" | "STANDARD";
}

export interface PracticeEnrichment {
  practice_id: string;
  practice_name: string;
  score: number;
  tier: "TIER_1_ENTERPRISE" | "TIER_2_HIGH_VALUE" | "TIER_3_QUALIFIED" | "TIER_4_UNVERIFIED";
  scale_score: number;
  tech_score: number;
  reachability_score: number;
  verification_score: number;
  rcm_opportunity_score?: number;
  ownership_type?: string | null;
  service_recommendations?: string[];
  rationale: string[];
  sales_brief: SalesBrief;
  website_intelligence?: {
    website_url?: string;
    has_patient_portal: boolean;
    has_online_scheduling: boolean;
    has_telehealth: boolean;
    has_bill_pay: boolean;
    ehr_system?: string | null;
    scheduling_vendor?: string | null;
    patient_portal_vendor?: string | null;
    detected_technologies?: Record<string, string[]>;
  } | null;
  detected_technologies: Record<string, string[]>;
  evidence_count: number;
  location_count: number;
  provider_count: number;
  employee_count: number;
}

export interface NPIRecord {
  npi: string;
  entity_type: "individual" | "organization";
  name: string;
  first_name?: string | null;
  last_name?: string | null;
  credential?: string | null;
  primary_specialty?: string | null;
  taxonomy_code?: string | null;
  address_line1?: string | null;
  city?: string | null;
  state?: string | null;
  postal_code?: string | null;
  phone?: string | null;
  is_sole_proprietor?: boolean;
  status: string;
  match_confidence?: number;
}

export interface NPISearchResponse {
  results: NPIRecord[];
  total_count: number;
  cached: boolean;
  source: string;
}

export function safeExternalHref(rawUrl?: string | null): string | undefined {
  const cleaned = (rawUrl || "").trim();
  if (!cleaned) return undefined;
  try {
    const parsed = new URL(cleaned);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      return parsed.toString();
    }
  } catch {
    // Reject non-HTTP(S) schemes such as javascript:, data:, vbscript:
  }
  return undefined;
}

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

export interface AuthUser {
  id: string;
  email: string;
  is_active: boolean;
  mfa_enabled: boolean;
  roles: string[];
  permissions: string[];
  last_login_at?: string | null;
}

export interface AuthStatus {
  initialized: boolean;
  standalone_mode: boolean;
}

let _unauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(cb: (() => void) | null): void {
  _unauthorizedHandler = cb;
}

const _AUTH_EXEMPT_PATHS = new Set([
  "/auth/me",
  "/auth/status",
  "/auth/login",
  "/auth/bootstrap",
  "/auth/logout",
  "/auth/forgot-password/reset",
]);

async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const url = path.startsWith("http") ? path : `${API_BASE}${path}`;
  const res = await fetch(url, {
    ...init,
    credentials: "include",
    headers: {
      Accept: "application/json",
      ...(init.headers || {}),
    },
  });
  const basePath = path.split("?")[0];
  if (res.status === 401 && _unauthorizedHandler && !_AUTH_EXEMPT_PATHS.has(basePath)) {
    _unauthorizedHandler();
  }
  return res;
}

export async function fetchAuthStatus(): Promise<AuthStatus> {
  const res = await apiFetch("/auth/status", { cache: "no-store" });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to read auth status"));
  }
  return res.json();
}

export async function fetchCurrentUser(): Promise<AuthUser | null> {
  const res = await apiFetch("/auth/me", { cache: "no-store" });
  if (res.status === 401 || res.status === 403) {
    return null;
  }
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to verify session"));
  }
  return res.json();
}

export async function loginUser(email: string, password: string): Promise<AuthUser> {
  const res = await apiFetch("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Sign in failed"));
  }
  const data = await res.json();
  return data.user;
}

export async function bootstrapAdmin(
  email: string,
  password: string
): Promise<{ user: AuthUser; recovery_codes: string[] }> {
  const res = await apiFetch("/auth/bootstrap", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Administrator setup failed"));
  }
  const data = await res.json();
  return {
    user: data.user,
    recovery_codes: Array.isArray(data.recovery_codes) ? data.recovery_codes : [],
  };
}

export async function fetchRecoveryCodesStatus(): Promise<{
  remaining_count: number;
  total_count: number;
}> {
  const res = await apiFetch("/auth/recovery-codes/status", { cache: "no-store" });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to load recovery code status"));
  }
  return res.json();
}

export async function regenerateRecoveryCodes(
  currentPassword: string
): Promise<{ recovery_codes: string[]; remaining_count: number }> {
  const res = await apiFetch("/auth/recovery-codes/regenerate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ current_password: currentPassword }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Could not generate recovery codes"));
  }
  return res.json();
}

export async function resetPasswordWithRecoveryCode(payload: {
  email: string;
  recovery_code: string;
  new_password: string;
}): Promise<{ ok: boolean; message: string; remaining_codes: number }> {
  const res = await apiFetch("/auth/forgot-password/reset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Password reset failed"));
  }
  return res.json();
}

export async function logoutUser(): Promise<void> {
  await apiFetch("/auth/logout", { method: "POST" });
}

export function normalizePractice(p: any): Practice {
  return {
    id: p.id || `p_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
    name: p.name || p.practice_name || p.facility_name || "Unnamed Practice",
    facility_name: p.facility_name ?? null,
    provider_name: p.provider_name ?? null,
    legal_name: p.legal_name || p.legal_business_name || null,
    website_url: p.website_url || null,
    primary_phone: p.primary_phone ?? p.main_phone ?? p.phone ?? null,
    phone_type: p.phone_type || "unknown",
    phone_confidence: p.phone_confidence ?? null,
    phone_type_note: p.phone_type_note ?? null,
    npi_status: p.npi_status ?? null,
    enumeration_date: p.enumeration_date ?? null,
    provider_npi_enumeration_date: p.provider_npi_enumeration_date ?? null,
    organization_npi_enumeration_date: p.organization_npi_enumeration_date ?? null,
    confirmed_opening_date: p.confirmed_opening_date ?? null,
    estimated_opening_period: p.estimated_opening_period ?? null,
    recency_confidence: p.recency_confidence ?? null,
    domain_registered_date: p.domain_registered_date ?? null,
    domain_age_days: p.domain_age_days ?? null,
    is_newly_opened: p.is_newly_opened ?? false,
    ownership_type: p.ownership_type ?? null,
    ownership_note: p.ownership_note ?? null,
    priority_reasons: Array.isArray(p.priority_reasons) ? p.priority_reasons : undefined,
    primary_email: p.primary_email ?? p.business_email ?? p.email ?? null,
    emails: Array.isArray(p.emails) ? p.emails : undefined,
    status: p.status || "active",
    verification_status: p.verification_status || "unverified",
    outreach_status: p.outreach_status || "new",
    specialty: p.specialty || p.organization_type || undefined,
    state: p.state || undefined,
    city: p.city || undefined,
    npi: p.npi ?? null,
    created_at: p.created_at ?? undefined,
    updated_at: p.updated_at ?? undefined,
    provider_count: p.provider_count ?? p.users_count ?? undefined,
    users_count: p.users_count ?? p.provider_count ?? undefined,
    location_count: p.location_count ?? undefined,
    employee_count: p.employee_count ?? undefined,
    lead_score: p.lead_score ?? undefined,
    verification_score: p.verification_score ?? null,
    rcm_opportunity_score: p.rcm_opportunity_score ?? null,
    source_reliability_score: p.source_reliability_score ?? null,
    service_recommendations: Array.isArray(p.service_recommendations) ? p.service_recommendations : undefined,
    field_evidence: p.field_evidence ?? undefined,
    data_quality_issues: Array.isArray(p.data_quality_issues) ? p.data_quality_issues : undefined,
    is_demo_data: Boolean(p.is_demo_data),
    tier: p.tier ?? undefined,
    google_rating: p.google_rating ?? p.rating ?? null,
    google_reviews_count: p.google_reviews_count ?? p.reviews_count ?? null,
    review_status: p.review_status ?? null,
    google_maps_url: p.google_maps_url ?? undefined,
    social_profiles: p.social_profiles ?? undefined,
    clinical_directories: p.clinical_directories ?? undefined,
    ai_verification: p.ai_verification ?? undefined,
    sources_scraped: Array.isArray(p.sources_scraped) ? p.sources_scraped : undefined,
    detected_technologies: p.detected_technologies ?? undefined,
  };
}

export const FALLBACK_PRACTICES: Practice[] = [];

export const INITIAL_TASKS: ExtractionTask[] = [];

export const INITIAL_AUTOMATIONS: ScheduledScraper[] = [];

export async function fetchPractices(params?: {
  search?: string;
  specialty?: string;
  state?: string;
  status?: string;
  verification_status?: string;
  limit?: number;
  offset?: number;
}): Promise<{ items: Practice[]; total: number }> {
  const query = new URLSearchParams();
  if (params?.search) query.set("search", params.search);
  if (params?.status) query.set("status", params.status);
  if (params?.verification_status) query.set("verification_status", params.verification_status);
  if (params?.limit) query.set("limit", params.limit.toString());
  if (params?.offset) query.set("offset", params.offset.toString());

  const res = await apiFetch(`/entities/practices?${query.toString()}`, {
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to load practices"));
  }
  const data = await res.json();
  const rawList = data.items || data.results || (Array.isArray(data) ? data : []);
  return {
    items: rawList.map(normalizePractice),
    total: data.total ?? rawList.length,
  };
}

const _UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export async function fetchPracticeEnrichment(
  practiceId: string,
  fallbackPractice?: Practice
): Promise<PracticeEnrichment> {
  if (_UUID_RE.test(practiceId)) {
    const res = await apiFetch(`/research/scoring/${practiceId}`, {
      cache: "no-store",
    });
    if (res.ok) {
      const data = await res.json();
      const leadScore = data.lead_score || {};
      const scoreVal = data.score ?? leadScore.total_score ?? 0;
      return {
        practice_id: data.practice_id || practiceId,
        practice_name: data.practice_name || fallbackPractice?.name || "Practice",
        score: scoreVal,
        tier: data.tier ?? leadScore.tier ?? "TIER_4_UNVERIFIED",
        scale_score: data.scale_score ?? leadScore.scale_score ?? 0,
        tech_score: data.tech_score ?? leadScore.technology_score ?? 0,
        reachability_score: data.reachability_score ?? leadScore.reachability_score ?? 0,
        verification_score:
          data.verification_score ??
          leadScore.verification_reliability_score ??
          leadScore.verification_score ??
          0,
        rcm_opportunity_score:
          data.rcm_opportunity_score ??
          leadScore.rcm_opportunity_score ??
          fallbackPractice?.rcm_opportunity_score ??
          undefined,
        ownership_type:
          data.ownership_type ??
          leadScore.ownership_type ??
          fallbackPractice?.ownership_type ??
          null,
        service_recommendations:
          data.service_recommendations ??
          leadScore.service_recommendations ??
          fallbackPractice?.service_recommendations ??
          [],
        rationale:
          data.rationale ??
          (leadScore.summary ? [leadScore.summary] : []),
        sales_brief: data.sales_brief ?? {
          angle: leadScore.recommended_angle || "Direct outreach",
          pitch: leadScore.summary || "",
          target_persona: "Practice Administrator",
          urgency: scoreVal >= 80 ? "HIGH" : scoreVal >= 60 ? "MEDIUM" : "STANDARD",
        },
        website_intelligence: data.website_intelligence ?? null,
        detected_technologies:
          data.detected_technologies || fallbackPractice?.detected_technologies || {},
        evidence_count: data.evidence_count ?? 0,
        location_count: data.location_count ?? fallbackPractice?.location_count ?? 1,
        provider_count: data.provider_count ?? fallbackPractice?.provider_count ?? 0,
        employee_count: data.employee_count ?? fallbackPractice?.employee_count ?? 0,
      };
    }
    if (!fallbackPractice) {
      throw new Error(await extractApiError(res, "Failed to load practice scoring"));
    }
  }

  if (!fallbackPractice) {
    throw new Error("Practice enrichment requires an active backend record.");
  }

  const score = fallbackPractice.lead_score ?? 0;
  return {
    practice_id: fallbackPractice.id,
    practice_name: fallbackPractice.name,
    score,
    tier: fallbackPractice.tier || "TIER_4_UNVERIFIED",
    scale_score: 0,
    tech_score: 0,
    reachability_score: 0,
    verification_score: fallbackPractice.verification_score ?? 0,
    rcm_opportunity_score: fallbackPractice.rcm_opportunity_score ?? undefined,
    ownership_type: fallbackPractice.ownership_type ?? null,
    service_recommendations: fallbackPractice.service_recommendations ?? [],
    rationale: fallbackPractice.priority_reasons ?? [],
    sales_brief: {
      angle: fallbackPractice.detected_technologies?.ehr?.length
        ? `${fallbackPractice.detected_technologies.ehr[0]} workflow fit`
        : "Outreach qualification",
      pitch: fallbackPractice.ai_verification?.reasoning || "",
      target_persona: "Practice Administrator",
      urgency: score >= 80 ? "HIGH" : score >= 60 ? "MEDIUM" : "STANDARD",
    },
    website_intelligence: fallbackPractice.website_url
      ? {
          website_url: fallbackPractice.website_url,
          has_patient_portal: Boolean(fallbackPractice.detected_technologies?.patient_portal?.length),
          has_online_scheduling: Boolean(fallbackPractice.booking_cta_found),
          has_telehealth: Boolean(fallbackPractice.telehealth_available),
          has_bill_pay: Boolean(fallbackPractice.detected_technologies?.billing?.length),
          ehr_system: fallbackPractice.detected_technologies?.ehr?.[0] || null,
          detected_technologies: fallbackPractice.detected_technologies || {},
        }
      : null,
    detected_technologies: fallbackPractice.detected_technologies || {},
    evidence_count: fallbackPractice.sources_scraped?.length || 0,
    location_count: fallbackPractice.location_count ?? 1,
    provider_count: fallbackPractice.provider_count ?? fallbackPractice.users_count ?? 0,
    employee_count: fallbackPractice.employee_count ?? 0,
  };
}

export async function calculatePracticeScore(practiceId: string): Promise<LeadScoreBreakdown> {
  if (!_UUID_RE.test(practiceId)) {
    throw new Error("Save this practice as a database entity first to calculate persistent scoring.");
  }
  const res = await apiFetch(`/research/scoring/${practiceId}`, {
    method: "POST",
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Score calculation failed"));
  }
  const data = await res.json();
  const totalScore = data.total_score ?? 0;
  return {
    practice_id: practiceId,
    total_score: totalScore,
    tier: data.tier ?? "TIER_4_UNVERIFIED",
    scale_score: data.scale_score ?? 0,
    tech_score: data.tech_score ?? data.technology_score ?? 0,
    reachability_score: data.reachability_score ?? 0,
    verification_score:
      data.verification_reliability_score ?? data.verification_score ?? 0,
    rcm_opportunity_score: data.rcm_opportunity_score ?? undefined,
    ownership_type: data.ownership_type ?? null,
    service_recommendations: data.service_recommendations ?? [],
    breakdown: data.breakdown || {
      scale: { score: data.scale_score ?? 0, max: 30, details: "Recorded practice scale" },
      tech: {
        score: data.tech_score ?? data.technology_score ?? 0,
        max: 25,
        details: "Verified digital front door & EHR signals",
      },
      reachability: {
        score: data.reachability_score ?? 0,
        max: 25,
        details: "Verified phone, email, and domain signals",
      },
      verification: {
        score: data.verification_score ?? 0,
        max: 20,
        details: "CMS NPPES and source reliability check",
      },
    },
    rationale: data.rationale ?? (data.summary ? [data.summary] : []),
    calculated_at: new Date().toISOString(),
  };
}

export async function searchNPI(query: {
  search_term?: string;
  npi?: string;
  state?: string;
  specialty?: string;
  limit?: number;
}): Promise<NPISearchResponse> {
  const payload: Record<string, string | number> = {
    limit: query.limit ?? 10,
  };
  if (query.npi) payload.npi = query.npi.trim();
  if (query.search_term) payload.organization_name = query.search_term.trim();
  if (query.state) payload.state = query.state.trim().toUpperCase();
  if (query.specialty) payload.specialty = query.specialty.trim();

  const res = await apiFetch("/research/npi/search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "NPI lookup failed"));
  }
  const data = await res.json();
  const mappedResults: NPIRecord[] = (data.results || []).map((r: any) => {
    const addresses = Array.isArray(r.addresses) ? r.addresses : [];
    const loc =
      addresses.find((a: any) => a?.address_purpose === "LOCATION") || addresses[0] || {};
    const entityType =
      String(r.entity_type || "").toLowerCase() === "individual" || !r.is_organization
        ? "individual"
        : "organization";
    return {
      npi: String(r.npi || ""),
      entity_type: entityType,
      name: r.display_name || r.organization_name || r.name || "Provider",
      first_name: r.first_name ?? null,
      last_name: r.last_name ?? null,
      credential: r.credential ?? null,
      primary_specialty: r.primary_specialty ?? null,
      taxonomy_code: r.primary_taxonomy_code ?? r.taxonomy_code ?? null,
      address_line1: loc.address_1 ?? r.address_line1 ?? null,
      city: loc.city ?? r.city ?? null,
      state: loc.state ?? r.state ?? null,
      postal_code: loc.postal_code ? String(loc.postal_code).slice(0, 5) : r.postal_code ?? null,
      phone: loc.telephone_number ?? r.phone ?? null,
      status: r.status || "A",
      match_confidence:
        typeof r.local_match_confidence === "number"
          ? Math.round(r.local_match_confidence * 100)
          : r.match_confidence,
    };
  });
  return {
    results: mappedResults,
    total_count: data.count ?? mappedResults.length,
    cached: Boolean(data.cached),
    source: "CMS NPPES NPI Registry v2.1",
  };
}

export async function importNPIRecord(payload: {
  npi: string;
  practice_id?: string;
  auto_affiliate?: boolean;
  auto_create_location?: boolean;
  auto_create_practice?: boolean;
}): Promise<{ message: string; npi: string; practice_id?: string; provider_id?: string }> {
  const res = await apiFetch("/research/npi/import", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      npi: payload.npi,
      practice_id: payload.practice_id || null,
      auto_affiliate: payload.auto_affiliate ?? true,
    }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "NPI import failed"));
  }
  const data = await res.json();
  return {
    message: data.message,
    npi: data.npi,
    practice_id: data.entity_type === "practice" ? data.entity_id : undefined,
    provider_id: data.entity_type === "provider" ? data.entity_id : undefined,
  };
}

export async function batchEnrichNPIs(npis: string[]): Promise<Practice[]> {
  const res = await apiFetch("/research/npi/batch-enrich", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ npis, enrich_ehr: true, enrich_ai_score: true }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Batch NPI enrichment failed"));
  }
  const data = await res.json();
  return (data.items || []).map((item: any, i: number) => ({
    id: `batch_${item.npi || i}_${Date.now()}`,
    name: item.name || `NPI ${item.npi}`,
    specialty: item.specialty ?? undefined,
    state: item.state ?? undefined,
    city: item.city ?? undefined,
    npi: item.npi,
    enrichment_status: item.enrichment_status ?? "lookup_failed",
    enrichment_error: item.error_detail ?? null,
    enumeration_date: item.enumeration_date ?? null,
    status: "active",
    verification_status:
      item.enrichment_status === "verified"
        ? "verified"
        : item.enrichment_status === "partially_enriched"
          ? "in_review"
          : "unverified",
    lead_score: item.lead_score ?? undefined,
    verification_score: item.verification_score ?? null,
    rcm_opportunity_score: item.rcm_opportunity_score ?? null,
    service_recommendations: Array.isArray(item.service_recommendations)
      ? item.service_recommendations
      : [],
    tier: item.tier ?? undefined,
    detected_technologies: {
      ehr: Array.isArray(item.ehr_detected) ? item.ehr_detected : [],
    },
  }));
}

export async function syncLeadToCRM(payload: {
  practice_id: string;
  destination: "hubspot" | "salesforce" | "webhook";
  deal_name?: string;
  deal_notes?: string;
  webhook_url?: string;
}): Promise<{ status: string; destination: string; crm_record_id: string }> {
  const res = await apiFetch("/research/crm-sync", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "CRM sync failed"));
  }
  return res.json();
}

export interface AICrossReferenceResult {
  verification_confidence: number;
  match_status: "VERIFIED_EXACT" | "VERIFIED_HIGH_CONFIDENCE" | "PARTIAL_DISCREPANCY" | "MISMATCH_ALERT";
  ai_reasoning: string;
  discrepancies: Array<{
    field: string;
    cms_value?: string | null;
    scraped_value?: string | null;
    explanation: string;
  }>;
  detected_ehr_tech: string[];
  detected_patient_portal?: string | null;
  b2b_sales_angle: string;
  llm_model_used: string;
  computed_at: string;
}

export interface RuntimeApiOverrides {
  google_maps_api_key?: string;
  ai_provider?: "auto" | "gemini" | "openai" | "heuristic";
  ai_api_key?: string;
  ai_model?: string;
}

export interface IntegrationsStatus {
  npi_registry_status: "live" | "unconfigured";
  npi_registry_url: string;
  cms_npi_configured: boolean;
  google_maps_configured: boolean;
  gemini_configured: boolean;
  openai_configured: boolean;
  active_ai_model: string;
}

export interface KeySlotStatus {
  configured: boolean;
  source: "vault" | "env" | "none";
  masked_hint?: string | null;
  model?: string | null;
  base_url?: string | null;
}

export interface OutboundSafetySettings {
  api_max_concurrency: number;
  web_max_concurrency: number;
  min_delay_ms: number;
  jitter_ms: number;
  max_retries: number;
  circuit_failures: number;
  circuit_cooldown_sec: number;
  enable_browser_enrichment: boolean;
  browser_ws_configured: boolean;
  google_places_daily_quota: number;
  places_requests_today: number;
  rdap_lookup_enabled: boolean;
}

export interface HostHealthItem {
  host: string;
  state: "healthy" | "degraded" | "open";
  cooldown_remaining_sec: number;
  consecutive_failures: number;
  total_requests: number;
  total_retries: number;
  total_blocked: number;
  last_status?: number | null;
  last_reason?: string | null;
}

export interface VaultEncryptionMeta {
  exists: boolean;
  version: number;
  scheme: string;
  key_id?: string | null;
}

export interface SecretsStatus {
  npi_registry_status: "live" | "unconfigured";
  npi_registry_url: string;
  ai_provider: "auto" | "gemini" | "openai" | "heuristic";
  active_ai_model: string;
  cms_nppes: KeySlotStatus;
  google_maps: KeySlotStatus;
  gemini: KeySlotStatus;
  openai: KeySlotStatus;
  outbound_safety?: OutboundSafetySettings;
  host_health?: HostHealthItem[];
  vault_encryption?: VaultEncryptionMeta;
}

export interface SaveSecretsPayload {
  cms_npi_url?: string;
  cms_npi_api_key?: string;
  cms_npi_enabled?: boolean;
  clear_cms_npi?: boolean;
  google_maps_api_key?: string;
  gemini_api_key?: string;
  gemini_model?: string;
  openai_api_key?: string;
  openai_model?: string;
  openai_base_url?: string;
  ai_provider?: "auto" | "gemini" | "openai" | "heuristic";
  clear_google_maps?: boolean;
  clear_gemini?: boolean;
  clear_openai?: boolean;
  outbound_api_max_concurrency?: number;
  outbound_web_max_concurrency?: number;
  outbound_min_delay_ms?: number;
  outbound_jitter_ms?: number;
  outbound_max_retries?: number;
  outbound_circuit_failures?: number;
  outbound_circuit_cooldown_sec?: number;
  google_places_daily_quota?: number;
  rdap_lookup_enabled?: boolean;
}

export interface DeepInspectResult {
  website_url: string;
  mode: string;
  reachable: boolean;
  site_status: string;
  page_title?: string | null;
  booking_cta_found: boolean;
  email?: string | null;
  emails: string[];
  email_mx_valid?: boolean | null;
  linkedin_url?: string | null;
  facebook_url?: string | null;
  instagram_url?: string | null;
  detected_ehr: string[];
  detected_portal?: string | null;
  estimated_providers_onsite: number;
  note: string;
}

export interface VerifySecretResponse {
  ok: boolean;
  provider: "cms_nppes" | "google_maps" | "gemini" | "openai";
  message: string;
  tested_model?: string | null;
}

export async function fetchSecretsStatus(): Promise<SecretsStatus> {
  const res = await apiFetch("/research/secrets", { cache: "no-store" });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to fetch secrets status"));
  }
  return res.json();
}

export async function savePrivateSecrets(payload: SaveSecretsPayload): Promise<SecretsStatus> {
  const res = await apiFetch("/research/secrets", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to store API keys"));
  }
  return res.json();
}

export async function verifyProviderSecret(payload: {
  provider: "cms_nppes" | "google_maps" | "gemini" | "openai";
  api_key?: string;
  model?: string;
  base_url?: string;
}): Promise<VerifySecretResponse> {
  const res = await apiFetch("/research/secrets/verify", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Verification request failed"));
  }
  return res.json();
}

export async function exportVaultRecovery(
  recovery_passphrase: string
): Promise<{ bundle: Record<string, unknown>; key_id: string }> {
  const res = await apiFetch("/research/secrets/recovery/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ recovery_passphrase }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Vault recovery export failed"));
  }
  return res.json();
}

export async function restoreVaultRecovery(
  bundle: Record<string, unknown>,
  recovery_passphrase: string
): Promise<{ restored: boolean; key_id: string }> {
  const res = await apiFetch("/research/secrets/recovery/restore", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ bundle, recovery_passphrase }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Vault recovery restore failed"));
  }
  return res.json();
}

export async function resetOutboundCircuitBreakers(host?: string): Promise<SecretsStatus> {
  const qs = host ? `?host=${encodeURIComponent(host)}` : "";
  const res = await apiFetch(`/research/outbound/reset${qs}`, {
    method: "POST",
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to reset circuit breakers"));
  }
  return res.json();
}

export async function deepInspectLeadSite(websiteUrl: string): Promise<DeepInspectResult> {
  const res = await apiFetch("/research/deep-inspect", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ website_url: websiteUrl }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Site inspection failed"));
  }
  return res.json();
}

export async function fetchIntegrationsStatus(): Promise<IntegrationsStatus> {
  const res = await apiFetch("/research/integrations/status", {
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to load integration status"));
  }
  return res.json();
}

export async function crossReferenceLead(payload: {
  npi?: string;
  practice_name: string;
  city?: string;
  state?: string;
  phone?: string;
  website_url?: string;
  website_text_sample?: string;
  npi_official_name?: string;
  npi_official_address?: string;
  npi_taxonomy?: string;
  api_overrides?: RuntimeApiOverrides;
}): Promise<AICrossReferenceResult> {
  const res = await apiFetch("/research/ai-cross-reference", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "AI cross-reference failed"));
  }
  return res.json();
}

export interface DiscoveryRequestPayload {
  category: string;
  categories?: string[];
  country?: string;
  state: string;
  states?: string[];
  city?: string;
  postal_code?: string;
  office_size?: "any" | "solo" | "small" | "medium" | "enterprise";
  priority_mode?: "new_direct" | "balanced" | "enterprise";
  limit: number;
  all_available?: boolean;
  max_reviews?: number | null;
  line_filter?: "any" | "verified_direct" | "likely_direct" | "direct_local" | "new_small_direct";
  exclude_chains?: boolean;
  excluded_brands?: string[];
  dedupe_shared_directors?: boolean;
  force_refresh?: boolean;
  allow_demo_fallback?: boolean;
  sources: {
    npi: boolean;
    google_maps: boolean;
    websites: boolean;
    search_engines: boolean;
    social_media: boolean;
    doximity: boolean;
    ai_cross_reference: boolean;
  };
  api_overrides?: RuntimeApiOverrides;
}

export interface DiscoveryResult {
  query_summary: string;
  source_mode:
    | "live_google_maps_npi_ai"
    | "live_google_maps_ai"
    | "live_cms_and_ai"
    | "offline_fallback";
  google_maps_connected: boolean;
  ai_model_used: string;
  from_cache: boolean;
  cached_at?: string | null;
  history_id?: string | null;
  duplicates_removed: number;
  emails_found: number;
  strategy_version_tag?: string | null;
  token_usage?: Record<string, any>;
  warnings?: string[];
  items: Practice[];
}

export interface DiscoveryProgressEvent {
  stage:
    | "init"
    | "ping"
    | "cache_hit"
    | "sources_fetched"
    | "onsite_progress"
    | "verify_progress"
    | "dedupe"
    | "complete"
    | "error";
  query?: string;
  maps_found?: number;
  nppes_found?: number;
  raw_total?: number;
  phase?: string;
  sites_checked?: number;
  sites_total?: number;
  sites_failed?: number;
  emails_found?: number;
  socials_found?: number;
  partial_leads?: any[];
  verified?: number;
  total?: number;
  discrepancies?: number;
  before?: number;
  after?: number;
  duplicates_removed?: number;
  warnings?: string[];
  cached_at?: string;
  detail?: string;
  response?: any;
}

export interface SearchHistoryItem {
  id: string;
  cache_key: string;
  query_summary: string;
  country: string;
  state: string;
  city?: string | null;
  postal_code?: string | null;
  category: string;
  office_size: string;
  total_count: number;
  duplicates_removed: number;
  emails_found: number;
  source_mode: string;
  from_cache: boolean;
  revalidated: boolean;
  created_at: string;
}

function mapDiscoveredItem(item: any): Practice {
  return {
    id: item.id,
    name: item.facility_name || item.name,
    facility_name: item.facility_name || item.name,
    provider_name: item.provider_name ?? null,
    legal_name: item.legal_name ?? null,
    specialty: item.specialty,
    address: item.address ?? null,
    country: item.country || "US",
    state: item.state,
    city: item.city,
    postal_code: item.postal_code ?? null,
    npi: item.npi ?? null,
    npi_status: item.npi_status ?? null,
    website_url: item.website_url ?? null,
    website_footprint: item.website_footprint ?? (item.website_url ? "full_site" : "none"),
    website_match_score: item.website_match_score ?? null,
    website_match_status: item.website_match_status ?? null,
    website_match_reasons: Array.isArray(item.website_match_reasons)
      ? item.website_match_reasons
      : [],
    site_status: item.site_status ?? (item.website_url ? "unchecked" : "no_site"),
    page_title: item.page_title ?? null,
    booking_cta_found: Boolean(item.booking_cta_found),
    address_provider_density: item.address_provider_density ?? 1,
    shared_director_count: item.shared_director_count ?? 1,
    chain_matched: item.chain_matched ?? null,
    primary_phone: item.phone || item.primary_phone || null,
    phone_type: item.phone_type || "unknown",
    phone_confidence: item.phone_confidence ?? null,
    phone_type_note: item.phone_type_note ?? null,
    enumeration_date: item.enumeration_date ?? null,
    provider_npi_enumeration_date: item.provider_npi_enumeration_date ?? null,
    organization_npi_enumeration_date: item.organization_npi_enumeration_date ?? null,
    confirmed_opening_date: item.confirmed_opening_date ?? null,
    estimated_opening_period: item.estimated_opening_period ?? null,
    recency_confidence: item.recency_confidence ?? null,
    domain_registered_date: item.domain_registered_date ?? null,
    domain_age_days: item.domain_age_days ?? null,
    is_newly_opened: Boolean(item.is_newly_opened),
    ownership_type: item.ownership_type ?? null,
    ownership_note: item.ownership_note ?? null,
    priority_reasons: Array.isArray(item.priority_reasons) ? item.priority_reasons : [],
    primary_email: item.email ?? null,
    emails: Array.isArray(item.emails) ? item.emails : item.email ? [item.email] : [],
    email_mx_valid: item.email_mx_valid ?? null,
    status: item.business_status === "CLOSED_PERMANENTLY" ? "inactive" : "active",
    verification_status:
      item.discrepancies_count === 0 && (item.verification_score ?? 0) >= 60
        ? "verified"
        : "in_review",
    outreach_status: "new",
    provider_count: item.users_count ?? 1,
    users_count: item.users_count ?? 1,
    office_size_label: item.office_size_label,
    location_count: 1,
    employee_count: item.users_count ?? 1,
    lead_score: item.lead_score,
    verification_score: item.verification_score ?? null,
    rcm_opportunity_score: item.rcm_opportunity_score ?? null,
    identity_confidence: item.identity_confidence ?? null,
    business_existence_confidence: item.business_existence_confidence ?? null,
    contact_accuracy_confidence: item.contact_accuracy_confidence ?? null,
    practice_independence_confidence: item.practice_independence_confidence ?? null,
    scoring_version: item.scoring_version ?? null,
    score_explanations: item.score_explanations ?? {},
    rcm_signals: item.rcm_signals ?? {},
    activity_signals: Array.isArray(item.activity_signals) ? item.activity_signals : [],
    source_reliability_score: item.source_reliability_score ?? null,
    service_recommendations: Array.isArray(item.service_recommendations)
      ? item.service_recommendations
      : [],
    field_evidence: item.field_evidence ?? undefined,
    data_quality_issues: Array.isArray(item.data_quality_issues)
      ? item.data_quality_issues
      : [],
    is_demo_data: Boolean(item.is_demo_data),
    tier: item.tier,
    google_rating: item.rating ?? null,
    google_reviews_count: item.reviews_count ?? null,
    review_status: item.review_status ?? null,
    google_maps_url: item.google_maps_url ?? undefined,
    business_status: item.business_status ?? null,
    accepting_new_patients: item.accepting_new_patients ?? null,
    telehealth_available: Boolean(item.telehealth_available),
    social_profiles: {
      linkedin: item.linkedin_url ?? undefined,
      facebook: item.facebook_url ?? undefined,
      instagram: item.instagram_url ?? undefined,
    },
    clinical_directories:
      item.doximity_url || item.healthgrades_url || item.yelp_url
        ? {
            doximity_url: item.doximity_url ?? undefined,
            healthgrades_url: item.healthgrades_url ?? undefined,
            yelp_url: item.yelp_url ?? undefined,
          }
        : undefined,
    external_verified_sources: Array.isArray(item.external_verified_sources)
      ? item.external_verified_sources
      : [],
    ai_verification: {
      confidence: item.verification_confidence,
      match_status: item.match_status,
      discrepancies_count: item.discrepancies_count,
      reasoning: item.ai_reasoning,
    },
    sources_scraped: item.sources_scraped || [],
    detected_technologies: {
      ehr: item.detected_ehr || [],
      patient_portal: item.detected_portal ? [item.detected_portal] : [],
    },
  };
}

function mapDiscoveryResponse(data: any): DiscoveryResult {
  const mapped: Practice[] = (data.items || []).map(mapDiscoveredItem);
  return {
    query_summary: data.query_summary,
    source_mode: data.source_mode,
    google_maps_connected: Boolean(data.google_maps_connected),
    ai_model_used: data.ai_model_used || "Rule-based check",
    from_cache: Boolean(data.from_cache),
    cached_at: data.cached_at ?? null,
    history_id: data.history_id ?? null,
    duplicates_removed: data.duplicates_removed ?? 0,
    emails_found: data.emails_found ?? mapped.filter((m) => Boolean(m.primary_email)).length,
    strategy_version_tag: data.strategy_version_tag ?? null,
    token_usage: data.token_usage ?? {},
    warnings: Array.isArray(data.warnings) ? data.warnings : [],
    items: mapped,
  };
}

async function extractApiError(res: Response, fallback: string): Promise<string> {
  try {
    const data = await res.json();
    const msg =
      data?.error?.message ||
      data?.detail ||
      data?.error?.detail ||
      (typeof data?.error === "string" ? data.error : null);
    if (typeof msg === "string" && msg.trim()) {
      return `${msg.trim()} (HTTP ${res.status})`;
    }
  } catch {
    // Non-JSON error body
  }
  return `${fallback} (HTTP ${res.status})`;
}

export async function discoverAllSourceLeads(
  payload: DiscoveryRequestPayload,
  options?: { signal?: AbortSignal }
): Promise<DiscoveryResult> {
  const res = await apiFetch("/research/discover", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal: options?.signal,
  });

  if (!res.ok) {
    throw new Error(await extractApiError(res, "Discovery request failed"));
  }

  return mapDiscoveryResponse(await res.json());
}

export async function discoverAllSourceLeadsStream(
  payload: DiscoveryRequestPayload,
  onProgress: (evt: DiscoveryProgressEvent) => void,
  options?: { signal?: AbortSignal }
): Promise<DiscoveryResult> {
  const signal = options?.signal;
  let streamExplicitError: Error | null = null;

  try {
    const res = await apiFetch("/research/discover/stream", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/x-ndjson, application/json",
      },
      body: JSON.stringify(payload),
      signal,
    });

    if (!res.ok) {
      if (res.status === 404 || res.status === 405 || res.status === 501) {
        return discoverAllSourceLeads(payload, { signal });
      }
      throw new Error(await extractApiError(res, "Search request failed"));
    }

    if (!res.body) {
      return discoverAllSourceLeads(payload, { signal });
    }

    const reader = res.body.getReader();
    const onAbort = () => {
      reader.cancel().catch(() => {});
    };
    if (signal) {
      if (signal.aborted) {
        onAbort();
        throw new DOMException("Scraping aborted", "AbortError");
      }
      signal.addEventListener("abort", onAbort, { once: true });
    }

    const decoder = new TextDecoder();
    let buffer = "";
    let finalResponse: DiscoveryResult | null = null;

    try {
      const processLine = (rawLine: string) => {
        const line = rawLine.trim();
        if (!line) return;
        try {
          const evt: DiscoveryProgressEvent = JSON.parse(line);
          if (evt.stage === "ping") return;
          onProgress(evt);
          if (evt.stage === "complete" && evt.response) {
            finalResponse = mapDiscoveryResponse(evt.response);
          } else if (evt.stage === "error") {
            streamExplicitError = new Error(evt.detail || "Search failed on backend.");
            throw streamExplicitError;
          }
        } catch (err) {
          if (err instanceof SyntaxError) {
            streamExplicitError = new Error("Received malformed progress chunk from search stream.");
            throw streamExplicitError;
          }
          throw err;
        }
      };

      while (true) {
        if (signal?.aborted) {
          throw new DOMException("Scraping aborted", "AbortError");
        }
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const rawLine of lines) {
          processLine(rawLine);
        }
      }
      if (buffer.trim()) {
        processLine(buffer);
      }
    } finally {
      signal?.removeEventListener("abort", onAbort);
    }

    if (finalResponse) return finalResponse;
    throw new Error("Search stream ended before returning final results. Please retry.");
  } catch (err) {
    if (
      streamExplicitError ||
      signal?.aborted ||
      (err instanceof Error && err.name === "AbortError")
    ) {
      throw err;
    }
    throw err instanceof Error
      ? err
      : new Error("Search stream interrupted. Please retry or enable Background mode.");
  }
}

export async function deduplicateLeadsDoubleCheck(practices: Practice[]): Promise<{
  items: Practice[];
  duplicates_removed: number;
  matched_rules: string[];
}> {
  const res = await apiFetch("/research/deduplicate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      items: practices.map((p) => ({
        ...p,
        facility_name: p.facility_name || p.name,
        phone: p.primary_phone,
        email: p.primary_email,
      })),
    }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Deduplication failed"));
  }
  const data = await res.json();
  const restored: Practice[] = (data.items || []).map((row: any) => ({
    ...row,
    name: row.name || row.facility_name,
    primary_phone: row.primary_phone ?? row.phone ?? null,
    primary_email: row.primary_email ?? row.email ?? null,
  }));
  return {
    items: restored,
    duplicates_removed: data.duplicates_removed ?? 0,
    matched_rules: data.matched_rules ?? [],
  };
}

export async function fetchSearchHistory(): Promise<SearchHistoryItem[]> {
  const res = await apiFetch("/research/history", { cache: "no-store" });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to load search history"));
  }
  return res.json();
}

export async function loadHistoryRun(runId: string): Promise<DiscoveryResult> {
  const res = await apiFetch(`/research/history/${encodeURIComponent(runId)}`, {
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, `Failed to load history run ${runId}`));
  }
  return mapDiscoveryResponse(await res.json());
}

export async function deleteHistoryRun(runId: string): Promise<void> {
  const res = await apiFetch(`/research/history/${encodeURIComponent(runId)}`, {
    method: "DELETE",
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, `Failed to delete history run ${runId}`));
  }
}

export interface WarmCacheResult {
  warmed_count: number;
  skipped_count: number;
  stopped_early: boolean;
  warnings: string[];
  warmed_queries: string[];
}

export async function warmHistoryCache(limit = 3): Promise<WarmCacheResult> {
  const res = await apiFetch("/research/history/warm-cache", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ limit }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Cache warmup failed"));
  }
  return res.json();
}

export async function fetchSavedLeads(): Promise<Practice[]> {
  const res = await apiFetch("/research/saved-leads", { cache: "no-store" });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to load saved leads"));
  }
  return res.json();
}

export async function upsertSavedLeads(items: Practice[], replace = false): Promise<void> {
  const res = await apiFetch(`/research/saved-leads?replace=${replace ? "true" : "false"}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to save leads"));
  }
}

export interface DuplicatePairPreview {
  pair_id: string;
  primary: Practice;
  duplicate: Practice;
  matched_signals: string[];
}

export async function previewDuplicateLeads(practices: Practice[]): Promise<{
  total_checked: number;
  duplicate_count: number;
  pairs: DuplicatePairPreview[];
}> {
  const res = await apiFetch("/research/deduplicate/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      items: practices.map((p) => ({
        ...p,
        facility_name: p.facility_name || p.name,
        phone: p.primary_phone,
        email: p.primary_email,
      })),
    }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Duplicate preview failed"));
  }
  const data = await res.json();
  const normalize = (row: any): Practice => ({
    ...row,
    name: row.name || row.facility_name,
    primary_phone: row.primary_phone ?? row.phone ?? null,
    primary_email: row.primary_email ?? row.email ?? null,
  });
  return {
    total_checked: data.total_checked ?? practices.length,
    duplicate_count: data.duplicate_count ?? 0,
    pairs: (data.pairs || []).map((pair: any) => ({
      pair_id: pair.pair_id,
      primary: normalize(pair.primary),
      duplicate: normalize(pair.duplicate),
      matched_signals: Array.isArray(pair.matched_signals) ? pair.matched_signals : [],
    })),
  };
}

export async function updateSavedLeadCrm(
  leadId: string,
  patch: {
    outreach_status?: Practice["outreach_status"];
    crm_notes?: string;
    crm_tags?: string[];
    follow_up_date?: string;
  }
): Promise<{
  id: string;
  outreach_status: Practice["outreach_status"];
  crm_notes?: string | null;
  crm_tags: string[];
  follow_up_date?: string | null;
}> {
  const res = await apiFetch(`/research/saved-leads/${encodeURIComponent(leadId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to update lead CRM fields"));
  }
  return res.json();
}

export async function enrichSavedLead(leadId: string): Promise<Practice> {
  const res = await apiFetch(`/research/saved-leads/${encodeURIComponent(leadId)}/enrich`, {
    method: "POST",
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Lead enrichment failed"));
  }
  const row = await res.json();
  return {
    ...row,
    name: row.name || row.facility_name,
    primary_phone: row.primary_phone ?? row.phone ?? null,
    primary_email: row.primary_email ?? row.email ?? null,
  };
}

export async function exportLeadsToWebhook(
  webhookUrl: string,
  leads: Practice[]
): Promise<{ ok: boolean; status_code?: number | null; sent_count: number; message: string }> {
  const res = await apiFetch("/research/webhook-export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ webhook_url: webhookUrl, leads }),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Webhook export failed"));
  }
  return res.json();
}

export function mapPartialLeadPreview(item: any): Practice {
  return mapDiscoveredItem(item);
}

export async function updateSavedLeadStatus(
  leadId: string,
  outreach_status: Practice["outreach_status"]
): Promise<void> {
  await updateSavedLeadCrm(leadId, { outreach_status: outreach_status || "new" });
}

export async function clearSavedLeadsApi(): Promise<void> {
  const res = await apiFetch("/research/saved-leads", { method: "DELETE" });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "Failed to clear saved leads"));
  }
}

export interface CsvEnrichRowInput {
  name: string;
  city?: string;
  state?: string;
  postal_code?: string;
  country?: string;
  phone?: string;
  website_url?: string;
  npi?: string;
  specialty?: string;
}

export async function enrichUploadedCsv(payload: {
  rows: CsvEnrichRowInput[];
  scrape_websites?: boolean;
  ai_cross_reference?: boolean;
}): Promise<DiscoveryResult> {
  const res = await apiFetch("/research/enrich-csv", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(await extractApiError(res, "CSV enrichment failed"));
  }
  return mapDiscoveryResponse(await res.json());
}

export function getExcelExportUrl(): string {
  return `${API_BASE}/exports/leads/excel`;
}

export async function downloadExcelReport(practices: Practice[]): Promise<boolean> {
  try {
    const res =
      practices.length > 0
        ? await apiFetch("/exports/leads/records/excel", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, application/json",
            },
            body: JSON.stringify({ items: practices }),
          })
        : await apiFetch("/exports/leads/excel", {
            headers: {
              Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, application/json",
            },
          });
    const contentType = res.headers.get("content-type") || "";
    if (res.ok && contentType.includes("spreadsheetml")) {
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.setAttribute("download", `leadx_leads_${new Date().toISOString().slice(0, 10)}.xlsx`);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
      return true;
    }
  } catch {
    // Fall back to client-side CSV when Excel endpoint cannot be reached
  }

  exportToCsv(practices);
  return false;
}

export function exportCustomColumnsCsv(practices: Practice[], selectedFields: string[]): void {
  const fieldMapping: Record<string, { label: string; getValue: (p: Practice) => string | number }> = {
    name: { label: "Facility Name", getValue: (p) => p.facility_name || p.name || "" },
    provider_name: { label: "Provider / Official Name", getValue: (p) => p.provider_name || "" },
    legal_name: { label: "Legal Entity", getValue: (p) => p.legal_name || "" },
    specialty: { label: "Specialty", getValue: (p) => p.specialty || "General" },
    npi: { label: "NPI Number", getValue: (p) => p.npi || "" },
    address: {
      label: "Address",
      getValue: (p) => p.address || [p.city, p.state, p.postal_code].filter(Boolean).join(", "),
    },
    state: { label: "State", getValue: (p) => p.state || "" },
    country: { label: "Country", getValue: (p) => p.country || "US" },
    city: { label: "City", getValue: (p) => p.city || "" },
    postal_code: { label: "ZIP / Postal Code", getValue: (p) => p.postal_code || "" },
    phone: { label: "Primary Phone", getValue: (p) => p.primary_phone || "" },
    phone_type: { label: "Phone Type", getValue: (p) => p.phone_type || "unknown" },
    phone_confidence: {
      label: "Phone Confidence",
      getValue: (p) => (p.phone_confidence !== undefined && p.phone_confidence !== null ? p.phone_confidence : ""),
    },
    enumeration_date: { label: "Opened / NPI Date", getValue: (p) => p.enumeration_date || "" },
    provider_npi_enumeration_date: {
      label: "Provider NPI Date",
      getValue: (p) => p.provider_npi_enumeration_date || "",
    },
    organization_npi_enumeration_date: {
      label: "Org NPI Date",
      getValue: (p) => p.organization_npi_enumeration_date || "",
    },
    confirmed_opening_date: {
      label: "Confirmed Opening Date",
      getValue: (p) => p.confirmed_opening_date || "",
    },
    estimated_opening_period: {
      label: "Estimated Opening Period",
      getValue: (p) => p.estimated_opening_period || "",
    },
    recency_confidence: { label: "Recency Confidence", getValue: (p) => p.recency_confidence || "" },
    ownership_type: { label: "Ownership Classification", getValue: (p) => p.ownership_type || "" },
    domain_registered_date: {
      label: "Domain Registered Date",
      getValue: (p) => p.domain_registered_date || "",
    },
    domain_age_days: {
      label: "Domain Age (Days)",
      getValue: (p) => (p.domain_age_days !== undefined && p.domain_age_days !== null ? p.domain_age_days : ""),
    },
    email: { label: "Primary Email", getValue: (p) => p.primary_email || "" },
    website: { label: "Website URL", getValue: (p) => p.website_url || "" },
    website_footprint: { label: "Website Footprint", getValue: (p) => p.website_footprint || "none" },
    site_status: { label: "Site Pre-Check Status", getValue: (p) => p.site_status || "" },
    page_title: { label: "Site Title", getValue: (p) => p.page_title || "" },
    booking_cta_found: { label: "Booking CTA", getValue: (p) => (p.booking_cta_found ? "Yes" : "No") },
    google_rating: {
      label: "Google Rating",
      getValue: (p) =>
        p.google_rating !== undefined && p.google_rating !== null
          ? p.google_reviews_count !== undefined && p.google_reviews_count !== null
            ? `${p.google_rating} (${p.google_reviews_count} reviews)`
            : `${p.google_rating} (reviews unknown)`
          : "",
    },
    reviews_count: {
      label: "Reviews Count",
      getValue: (p) => (p.google_reviews_count !== undefined && p.google_reviews_count !== null ? p.google_reviews_count : ""),
    },
    review_status: { label: "Review Status", getValue: (p) => p.review_status || "unknown" },
    providers: { label: "No. of Users / Providers", getValue: (p) => p.users_count ?? p.provider_count ?? 1 },
    address_provider_density: {
      label: "Address Provider Density",
      getValue: (p) => p.address_provider_density ?? 1,
    },
    shared_director_count: {
      label: "Shared Director Clinics",
      getValue: (p) => p.shared_director_count ?? 1,
    },
    chain_matched: { label: "Chain Flag", getValue: (p) => p.chain_matched || "" },
    priority_reasons: {
      label: "Priority Signals",
      getValue: (p) => (p.priority_reasons || []).join("; "),
    },
    locations: { label: "Locations Count", getValue: (p) => p.location_count ?? 1 },
    ai_confidence: {
      label: "AI Match Accuracy %",
      getValue: (p) => (p.ai_verification ? `${p.ai_verification.confidence}%` : ""),
    },
    yelp: { label: "Yelp", getValue: (p) => p.clinical_directories?.yelp_url || "" },
    linkedin: { label: "LinkedIn", getValue: (p) => p.social_profiles?.linkedin || "" },
    facebook: { label: "Facebook", getValue: (p) => p.social_profiles?.facebook || "" },
    lead_score: {
      label: "Lead Score",
      getValue: (p) => (p.lead_score !== undefined && p.lead_score !== null ? p.lead_score : ""),
    },
    verification_score: {
      label: "Verification Score",
      getValue: (p) => (p.verification_score !== undefined && p.verification_score !== null ? p.verification_score : ""),
    },
    rcm_opportunity_score: {
      label: "RCM Opportunity Score",
      getValue: (p) => (p.rcm_opportunity_score !== undefined && p.rcm_opportunity_score !== null ? p.rcm_opportunity_score : ""),
    },
    service_recommendations: {
      label: "Service Recommendations",
      getValue: (p) => (p.service_recommendations || []).join("; "),
    },
    tier: { label: "Tier", getValue: (p) => p.tier || "" },
    ehr: { label: "EHR System", getValue: (p) => (p.detected_technologies?.ehr || []).join("; ") },
    portal: { label: "Patient Portal", getValue: (p) => (p.detected_technologies?.patient_portal || []).join("; ") },
    scheduling: { label: "Online Scheduling", getValue: (p) => (p.detected_technologies?.online_scheduling || []).join("; ") },
    outreach_status: { label: "Outreach Status", getValue: (p) => p.outreach_status || "new" },
  };

  const activeKeys = selectedFields.filter((k) => fieldMapping[k]);
  const headers = activeKeys.map((k) => fieldMapping[k].label);

  const safeCsvCell = (raw: string | number): string => {
    const str = typeof raw === "number" ? String(raw) : String(raw ?? "");
    const trimmedLeft = str.replace(/^\s+/, "");
    const escapedFormula =
      typeof raw === "string" &&
      str.length > 0 &&
      (/^[=+\-@\t\r]/.test(str) || /^[=@]/.test(trimmedLeft))
        ? `'${str}`
        : str;
    return `"${escapedFormula.replace(/"/g, '""')}"`;
  };

  const rows = practices.map((p) =>
    activeKeys.map((k) => safeCsvCell(fieldMapping[k].getValue(p)))
  );

  const csvContent = [headers.join(","), ...rows.map((e) => e.join(","))].join("\n");
  const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.setAttribute("href", url);
  link.setAttribute("download", `leadx_leads_${new Date().toISOString().slice(0, 10)}.csv`);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export function exportToCsv(practices: Practice[]): void {
  exportCustomColumnsCsv(practices, [
    "name",
    "provider_name",
    "specialty",
    "npi",
    "enumeration_date",
    "phone",
    "phone_type",
    "ownership_type",
    "email",
    "address",
    "city",
    "state",
    "postal_code",
    "website",
    "website_footprint",
    "google_rating",
    "reviews_count",
    "providers",
    "address_provider_density",
    "priority_reasons",
    "ai_confidence",
    "verification_score",
    "rcm_opportunity_score",
    "linkedin",
    "lead_score",
    "service_recommendations",
    "ehr",
    "outreach_status",
  ]);
}

export type LeadFeedbackType =
  | "correct_practice"
  | "wrong_practice"
  | "correct_provider_affiliation"
  | "incorrect_provider_affiliation"
  | "correct_phone"
  | "disconnected_phone"
  | "shared_reception"
  | "direct_office_line_confirmed"
  | "independent_practice"
  | "corporate_owned_practice"
  | "decision_maker_identified"
  | "interested"
  | "not_interested"
  | "follow_up_required"
  | "converted_customer";

export interface SourceReliabilityMetric {
  name: string;
  reliability: number;
  alpha_success: number;
  beta_failure: number;
  avg_latency_ms: number;
  avg_cost_usd: number;
  health_status: string;
}

export interface IntelligenceTelemetry {
  total_discovered_practices: number;
  verified_independent_practices: number;
  high_priority_rcm_opportunities: number;
  verification_success_rate: number;
  duplicate_rate: number;
  false_positive_rate: number;
  source_reliability: SourceReliabilityMetric[];
  leads_awaiting_verification: number;
  discovery_cost_usd: number;
  ai_token_usage: {
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    runs_count: number;
  };
  average_time_per_qualified_lead_ms: number;
  lead_quality_by_specialty: Array<{
    specialty: string;
    count: number;
    avg_rcm_score: number;
    avg_identity_confidence: number;
  }>;
  lead_quality_by_geography: Array<{
    state: string;
    count: number;
    avg_rcm_score: number;
  }>;
  conversion_feedback: {
    total_events: number;
    interested: number;
    converted_customer: number;
    by_type: Record<string, number>;
  };
  active_strategy_version: string;
  active_scoring_version: string;
  identity_gate_threshold: number;
}

export interface VerificationQueueItem {
  id: string;
  subject_id: string;
  practice_id?: string | null;
  practice_name?: string | null;
  field_name: string;
  issue_category: string;
  priority_score: number;
  expected_value: number;
  recommended_action?: string | null;
  status: string;
  attempts: number;
  last_error?: string | null;
  resolution_note?: string | null;
  resolved_at?: string | null;
  created_at?: string | null;
}

export interface BackgroundDiscoveryRun {
  id: string;
  query_summary: string;
  status: string;
  strategy_version_tag: string;
  cursor_state?: {
    stage?: string;
    maps_found?: number;
    nppes_found?: number;
    sites_checked?: number;
    sites_total?: number;
    sites_failed?: number;
    emails_found?: number;
    socials_found?: number;
    duplicates_removed?: number;
    history_id?: string | null;
  } | null;
  result_summary?: {
    history_id?: string | null;
    query_summary?: string;
    source_mode?: string;
    emails_found?: number;
    ai_model_used?: string;
    from_cache?: boolean;
    cached_at?: string | null;
    warnings?: string[];
  } | null;
  prompt_tokens: number;
  completion_tokens: number;
  estimated_cost_usd: number;
  source_calls: number;
  cache_hits: number;
  leads_found: number;
  verified_independent_count: number;
  high_priority_rcm_count: number;
  duplicates_removed: number;
  duration_ms?: number | null;
  error_message?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  created_at?: string | null;
}

export interface LeadEvidenceTimeline {
  subject_id: string | null;
  practice_id: string | null;
  practice_name: string | null;
  scores?: Record<string, any> | null;
  field_evidence: Array<{
    id: string;
    field_name: string;
    observed_value: any;
    source?: string | null;
    source_url?: string | null;
    evidence_status: string;
    confidence?: number | null;
    extraction_method?: string | null;
    first_observed_at?: string | null;
    collected_at?: string | null;
    conflicting_values: any[];
  }>;
  verification_history: Array<{
    id: string;
    field_name: string;
    previous_value?: any;
    new_value?: any;
    verification_method?: string;
    status: string;
    reason?: string | null;
    changed_at?: string | null;
  }>;
  verification_queue: Array<{
    id: string;
    field_name: string;
    issue_category: string;
    priority_score: number;
    recommended_action?: string | null;
    status: string;
    resolution_note?: string | null;
  }>;
  feedback_events: Array<{
    id: string;
    feedback_type: string;
    notes?: string | null;
    source_name?: string | null;
    created_at?: string | null;
  }>;
}

export interface StrategyVersion {
  id: string;
  version_tag: string;
  description?: string | null;
  decision_thresholds?: Record<string, number> | null;
  metrics_snapshot?: Record<string, any> | null;
  is_active: boolean;
  is_baseline: boolean;
  parent_version_tag?: string | null;
  created_at?: string | null;
}

export interface ScoringVersion {
  id: string;
  version_tag: string;
  weights?: Record<string, number> | null;
  identity_gate_threshold: number;
  calibration_notes?: string | null;
  evaluation_metrics?: Record<string, any> | null;
  is_active: boolean;
  created_at?: string | null;
}

export async function fetchIntelligenceTelemetry(): Promise<IntelligenceTelemetry> {
  const res = await apiFetch("/research/telemetry", { cache: "no-store" });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to load intelligence telemetry"));
  return res.json();
}

export async function fetchVerificationQueue(statusFilter = "pending"): Promise<VerificationQueueItem[]> {
  const res = await apiFetch(
    `/research/verification-queue?status_filter=${encodeURIComponent(statusFilter)}`,
    { cache: "no-store" }
  );
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to load verification queue"));
  return res.json();
}

export async function resolveVerificationItem(
  itemId: string,
  markUnresolvedReason?: string
): Promise<VerificationQueueItem> {
  const res = await apiFetch(`/research/verification-queue/${itemId}/resolve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mark_unresolved_reason: markUnresolvedReason || null }),
  });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to resolve verification item"));
  return res.json();
}

const _TERMINAL_RUN_STATUSES = new Set(["succeeded", "failed", "cancelled", "paused"]);

function _sleepWithAbort(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Detached stream", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException("Detached stream", "AbortError"));
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

export async function launchBackgroundDiscoveryRun(
  payload: DiscoveryRequestPayload
): Promise<BackgroundDiscoveryRun> {
  const cleanPayload: DiscoveryRequestPayload = {
    ...payload,
    // Keep Secrets Vault as single source of truth; do not submit raw keys to persistent DB payload
    api_overrides: payload.api_overrides
      ? {
          ai_provider: payload.api_overrides.ai_provider,
          ai_model: payload.api_overrides.ai_model,
        }
      : undefined,
  };
  const res = await apiFetch("/research/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(cleanPayload),
  });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to launch background search"));
  return res.json();
}

export async function fetchDiscoveryRuns(): Promise<BackgroundDiscoveryRun[]> {
  const res = await apiFetch("/research/runs", { cache: "no-store" });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to load discovery runs"));
  return res.json();
}

export async function fetchBackgroundDiscoveryRun(
  runId: string,
  options?: { signal?: AbortSignal }
): Promise<BackgroundDiscoveryRun> {
  const res = await apiFetch(`/research/runs/${encodeURIComponent(runId)}`, {
    cache: "no-store",
    signal: options?.signal,
  });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to read background run status"));
  return res.json();
}

export async function streamBackgroundDiscoveryRun(
  runId: string,
  onUpdate: (run: BackgroundDiscoveryRun) => void,
  options?: { signal?: AbortSignal }
): Promise<BackgroundDiscoveryRun> {
  const signal = options?.signal;
  let lastRun: BackgroundDiscoveryRun | null = null;

  try {
    const res = await apiFetch(`/research/runs/${encodeURIComponent(runId)}/stream`, {
      cache: "no-store",
      headers: { Accept: "application/x-ndjson, application/json" },
      signal,
    });
    if (!res.ok) {
      if (res.status !== 404 && res.status !== 405 && res.status !== 501) {
        throw new Error(await extractApiError(res, "Background stream failed"));
      }
    } else if (res.body) {
      const reader = res.body.getReader();
      const onAbort = () => {
        reader.cancel().catch(() => {});
      };
      if (signal) {
        if (signal.aborted) {
          onAbort();
          throw new DOMException("Detached stream", "AbortError");
        }
        signal.addEventListener("abort", onAbort, { once: true });
      }
      const decoder = new TextDecoder();
      let buffer = "";
      try {
        const handleLine = (raw: string) => {
          const line = raw.trim();
          if (!line) return;
          try {
            const evt = JSON.parse(line);
            if (evt?.type === "ping") return;
            if (evt?.type === "run" && evt.run) {
              lastRun = evt.run as BackgroundDiscoveryRun;
              onUpdate(lastRun);
            }
          } catch {
            // Skip partial/malformed chunk
          }
        };
        while (true) {
          if (signal?.aborted) {
            throw new DOMException("Detached stream", "AbortError");
          }
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n");
          buffer = lines.pop() || "";
          for (const line of lines) handleLine(line);
        }
        if (buffer.trim()) handleLine(buffer);
      } finally {
        signal?.removeEventListener("abort", onAbort);
      }

      const snapshot = lastRun as BackgroundDiscoveryRun | null;
      if (snapshot && _TERMINAL_RUN_STATUSES.has(snapshot.status)) {
        return snapshot;
      }
    }
  } catch (err) {
    if (signal?.aborted || (err instanceof Error && err.name === "AbortError")) {
      throw err;
    }
    if (err instanceof Error && /\(HTTP \d{3}\)$/.test(err.message)) {
      throw err;
    }
  }

  // Bounded fallback polling loop when stream terminates early or proxy buffers NDJSON
  let delayMs = 1200;
  for (let attempt = 0; attempt < 180; attempt += 1) {
    if (signal?.aborted) {
      throw new DOMException("Detached stream", "AbortError");
    }
    if (attempt > 0 || lastRun !== null) {
      await _sleepWithAbort(delayMs, signal);
      delayMs = Math.min(5000, Math.round(delayMs * 1.25));
    }
    const polled = await fetchBackgroundDiscoveryRun(runId, { signal });
    lastRun = polled;
    onUpdate(polled);
    if (_TERMINAL_RUN_STATUSES.has(polled.status)) {
      return polled;
    }
  }
  throw new Error("Timed out tracking background discovery run. Check Intelligence tab.");
}

export async function controlDiscoveryRun(
  runId: string,
  action: "pause" | "cancel" | "resume" | "retry"
): Promise<BackgroundDiscoveryRun> {
  const res = await apiFetch(`/research/runs/${encodeURIComponent(runId)}/${action}`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(await extractApiError(res, "Run control action failed"));
  return res.json();
}

export async function submitLeadFeedback(payload: {
  practice_id?: string;
  practice_name?: string;
  npi?: string | null;
  website_url?: string | null;
  phone?: string | null;
  feedback_type: LeadFeedbackType;
  notes?: string;
  source_name?: string;
}): Promise<any> {
  const res = await apiFetch("/research/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to submit feedback"));
  return res.json();
}

export async function fetchLeadEvidenceTimeline(practice: Practice): Promise<LeadEvidenceTimeline> {
  if (_UUID_RE.test(practice.id)) {
    const res = await apiFetch(
      `/research/evidence/by-practice/${encodeURIComponent(practice.id)}`,
      { cache: "no-store" }
    );
    if (res.ok) return res.json();
  }
  const params = new URLSearchParams({
    practice_name: practice.facility_name || practice.name,
  });
  if (practice.npi && practice.npi !== "Unmatched") params.set("npi", practice.npi);
  if (practice.website_url) params.set("website_url", practice.website_url);
  if (practice.primary_phone) params.set("phone", practice.primary_phone);
  const res = await apiFetch(`/research/evidence/by-lead?${params.toString()}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to load evidence timeline"));
  return res.json();
}

export async function fetchStrategies(): Promise<StrategyVersion[]> {
  const res = await apiFetch("/research/strategies", { cache: "no-store" });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to load strategies"));
  return res.json();
}

export async function adaptDiscoveryStrategy(): Promise<StrategyVersion> {
  const res = await apiFetch("/research/strategies/adapt?min_feedback_samples=1", {
    method: "POST",
  });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to adapt strategy"));
  return res.json();
}

export async function rollbackDiscoveryStrategy(versionTag: string): Promise<StrategyVersion> {
  const res = await apiFetch("/research/strategies/rollback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ version_tag: versionTag }),
  });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to rollback strategy"));
  return res.json();
}

export async function fetchScoringVersions(): Promise<ScoringVersion[]> {
  const res = await apiFetch("/research/scoring-versions", { cache: "no-store" });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to load scoring versions"));
  return res.json();
}

export async function calibrateScoringVersion(): Promise<ScoringVersion> {
  const res = await apiFetch("/research/scoring-versions/calibrate?min_feedback_samples=1", {
    method: "POST",
  });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to calibrate scoring"));
  return res.json();
}

export async function rollbackScoringVersion(versionTag: string): Promise<ScoringVersion> {
  const res = await apiFetch("/research/scoring-versions/rollback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ version_tag: versionTag }),
  });
  if (!res.ok) throw new Error(await extractApiError(res, "Failed to rollback scoring version"));
  return res.json();
}
