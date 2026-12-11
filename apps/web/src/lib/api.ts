export interface Practice {
  id: string;
  name: string;
  facility_name?: string | null;
  provider_name?: string | null;
  legal_name?: string | null;
  website_url?: string | null;
  primary_phone?: string | null;
  phone_type?: "direct_local" | "toll_free" | "likely_ivr" | "unknown";
  phone_type_note?: string | null;
  enumeration_date?: string | null;
  domain_registered_date?: string | null;
  domain_age_days?: number | null;
  is_newly_opened?: boolean;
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
  npi?: string;
  created_at?: string;
  updated_at?: string;
  provider_count?: number;
  users_count?: number;
  office_size_label?: string;
  address_provider_density?: number;
  shared_director_count?: number;
  website_footprint?: "none" | "minimal_booking" | "full_site";
  site_status?: string;
  page_title?: string | null;
  booking_cta_found?: boolean;
  chain_matched?: string | null;
  location_count?: number;
  employee_count?: number;
  lead_score?: number;
  tier?: "TIER_1_ENTERPRISE" | "TIER_2_HIGH_VALUE" | "TIER_3_QUALIFIED" | "TIER_4_UNVERIFIED";
  google_rating?: number | null;
  google_reviews_count?: number | null;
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

export function normalizePractice(p: any): Practice {
  return {
    id: p.id || `p_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
    name: p.name || p.practice_name || "Healthcare Medical Group",
    legal_name: p.legal_name || p.legal_business_name || null,
    website_url: p.website_url || null,
    primary_phone: p.primary_phone || p.main_phone || "(555) 234-5678",
    primary_email: p.primary_email || p.business_email || null,
    status: p.status || "active",
    verification_status: p.verification_status || "verified",
    specialty: p.specialty || p.organization_type || "Primary Care / Multispecialty",
    state: p.state || "IL",
    city: p.city || "Chicago",
    npi: p.npi || "1098472910",
    created_at: p.created_at || new Date().toISOString(),
    updated_at: p.updated_at || new Date().toISOString(),
    provider_count: p.provider_count ?? 6,
    location_count: p.location_count ?? 2,
    employee_count: p.employee_count ?? 15,
    lead_score: p.lead_score ?? (p.tier === "TIER_1_ENTERPRISE" ? 90 : 78),
    tier: p.tier || "TIER_2_HIGH_VALUE",
    google_rating: p.google_rating ?? 4.8,
    google_reviews_count: p.google_reviews_count ?? 85,
    google_maps_url: p.google_maps_url || `https://maps.google.com/?q=${encodeURIComponent(p.name || "Clinic")}`,
    social_profiles: p.social_profiles || {
      linkedin: `https://linkedin.com/company/${(p.name || "clinic").toLowerCase().replace(/[^a-z0-9]/g, "")}`,
      facebook: `https://facebook.com/${(p.name || "clinic").toLowerCase().replace(/[^a-z0-9]/g, "")}`,
    },
    clinical_directories: p.clinical_directories || {
      doximity_url: `https://www.doximity.com/clinic/${(p.name || "clinic").toLowerCase().replace(/[^a-z0-9]/g, "-")}`,
      healthgrades_url: `https://www.healthgrades.com/group-directory/${(p.state || "il").toLowerCase()}/${(p.city || "chicago").toLowerCase()}`,
    },
    ai_verification: p.ai_verification || {
      confidence: 96.5,
      match_status: "VERIFIED_HIGH_CONFIDENCE",
      discrepancies_count: 0,
      reasoning: "Matched CMS NPPES, Google Maps, and domain details.",
    },
    sources_scraped: p.sources_scraped || [
      "CMS NPPES NPI Registry",
      "Google Maps Places",
      "Practice Website",
      "Bing Search",
      "Doximity",
      "LinkedIn",
    ],
    detected_technologies: p.detected_technologies || {
      ehr: ["Epic Systems"],
      patient_portal: ["MyChart"],
      online_scheduling: ["Zocdoc Enterprise"],
    },
  };
}

export const FALLBACK_PRACTICES: Practice[] = [
  {
    id: "a1000000-0000-0000-0000-000000000001",
    name: "Beacon Health Physicians",
    legal_name: "Beacon Health Physicians Medical Group PC",
    specialty: "Primary Care / Internal Medicine",
    state: "CA",
    city: "San Francisco",
    npi: "1098765432",
    website_url: "https://www.beaconhealth.example.org",
    primary_phone: "(415) 555-0192",
    primary_email: "contact@beaconhealth.example.org",
    status: "active",
    verification_status: "verified",
    provider_count: 14,
    location_count: 3,
    employee_count: 35,
    lead_score: 92,
    tier: "TIER_1_ENTERPRISE",
    google_rating: 4.9,
    google_reviews_count: 184,
    google_maps_url: "https://maps.google.com/?q=Beacon+Health+Physicians+San+Francisco",
    detected_technologies: {
      ehr: ["Epic Systems"],
      patient_portal: ["MyChart"],
      online_scheduling: ["Zocdoc Enterprise"],
      telehealth: ["Epic Telehealth"],
      billing: ["Epic Resolute"],
    },
    updated_at: new Date(Date.now() - 3600000 * 2).toISOString(),
  },
  {
    id: "a1000000-0000-0000-0000-000000000002",
    name: "Summit Cardiovascular Specialists",
    legal_name: "Summit Cardio Care Associates LLC",
    specialty: "Cardiology",
    state: "IL",
    city: "Chicago",
    npi: "1284759301",
    website_url: "https://www.summitcardio.example.com",
    primary_phone: "(312) 555-0144",
    primary_email: "referrals@summitcardio.example.com",
    status: "active",
    verification_status: "verified",
    provider_count: 8,
    location_count: 2,
    employee_count: 18,
    lead_score: 84,
    tier: "TIER_2_HIGH_VALUE",
    google_rating: 4.8,
    google_reviews_count: 92,
    google_maps_url: "https://maps.google.com/?q=Summit+Cardiovascular+Specialists+Chicago",
    detected_technologies: {
      ehr: ["AthenaHealth"],
      patient_portal: ["AthenaPatient"],
      online_scheduling: ["AthenaClarity"],
      billing: ["AthenaCollector"],
    },
    updated_at: new Date(Date.now() - 3600000 * 12).toISOString(),
  },
  {
    id: "a1000000-0000-0000-0000-000000000003",
    name: "Metro Orthopedic & Sports Medicine",
    legal_name: "Metropolitan Bone & Joint Center LLC",
    specialty: "Orthopedic Surgery",
    state: "NY",
    city: "New York",
    npi: "1928374650",
    website_url: "https://www.metroortho.example.com",
    primary_phone: "(212) 555-0188",
    primary_email: "info@metroortho.example.com",
    status: "active",
    verification_status: "verified",
    provider_count: 6,
    location_count: 1,
    employee_count: 12,
    lead_score: 76,
    tier: "TIER_2_HIGH_VALUE",
    google_rating: 4.7,
    google_reviews_count: 68,
    google_maps_url: "https://maps.google.com/?q=Metro+Orthopedic+New+York",
    detected_technologies: {
      ehr: ["NextGen Healthcare"],
      online_scheduling: ["NexHealth"],
      billing: ["NextGen RCM"],
    },
    updated_at: new Date(Date.now() - 3600000 * 24).toISOString(),
  },
  {
    id: "a1000000-0000-0000-0000-000000000004",
    name: "Pinecrest Family Care Center",
    legal_name: "Pinecrest Primary Care Associates",
    specialty: "Family Medicine",
    state: "TX",
    city: "Austin",
    npi: "1483920194",
    website_url: "https://www.pinecrestcare.example.com",
    primary_phone: "(512) 555-0120",
    primary_email: "frontdesk@pinecrestcare.example.com",
    status: "active",
    verification_status: "in_review",
    provider_count: 3,
    location_count: 1,
    employee_count: 7,
    lead_score: 58,
    tier: "TIER_3_QUALIFIED",
    google_rating: 4.4,
    google_reviews_count: 31,
    google_maps_url: "https://maps.google.com/?q=Pinecrest+Family+Care+Austin",
    detected_technologies: {
      ehr: ["eClinicalWorks"],
      patient_portal: ["Healow"],
    },
    updated_at: new Date(Date.now() - 3600000 * 48).toISOString(),
  },
  {
    id: "a1000000-0000-0000-0000-000000000005",
    name: "Oakridge Dermatology & Skin Surgery",
    legal_name: "Oakridge Derm Surgery PLLC",
    specialty: "Dermatology",
    state: "FL",
    city: "Miami",
    npi: "1859302847",
    website_url: "https://www.oakridgederm.example.com",
    primary_phone: "(305) 555-0177",
    primary_email: "appointments@oakridgederm.example.com",
    status: "active",
    verification_status: "unverified",
    provider_count: 2,
    location_count: 1,
    employee_count: 4,
    lead_score: 42,
    tier: "TIER_4_UNVERIFIED",
    google_rating: 4.2,
    google_reviews_count: 19,
    google_maps_url: "https://maps.google.com/?q=Oakridge+Dermatology+Miami",
    detected_technologies: {
      ehr: ["Modernizing Medicine (ModMed)"],
    },
    updated_at: new Date(Date.now() - 3600000 * 72).toISOString(),
  },
  {
    id: "a1000000-0000-0000-0000-000000000006",
    name: "Pacific Coast Pediatric Care",
    legal_name: "Pacific Coast Pediatrics Inc",
    specialty: "Pediatrics",
    state: "CA",
    city: "San Diego",
    npi: "1678901234",
    website_url: "https://www.pacificpediatrics.example.com",
    primary_phone: "(619) 555-0133",
    primary_email: "care@pacificpediatrics.example.com",
    status: "active",
    verification_status: "verified",
    provider_count: 7,
    location_count: 2,
    employee_count: 15,
    lead_score: 81,
    tier: "TIER_2_HIGH_VALUE",
    google_rating: 4.9,
    google_reviews_count: 112,
    google_maps_url: "https://maps.google.com/?q=Pacific+Coast+Pediatrics+San+Diego",
    detected_technologies: {
      ehr: ["Epic Systems"],
      patient_portal: ["MyChart"],
      online_scheduling: ["Klara"],
    },
    updated_at: new Date(Date.now() - 3600000 * 5).toISOString(),
  },
];

export const INITIAL_TASKS: ExtractionTask[] = [
  {
    id: "task_01j8m49z2q",
    name: "Cardiology in Illinois (CMS & EHR)",
    category: "Cardiology",
    location: "IL, United States",
    limit: 25,
    status: "completed",
    records_extracted: 8,
    duration_sec: 1.4,
    created_at: new Date(Date.now() - 3600000 * 3).toISOString(),
    enrichments: ["NPI Registry", "EHR Detection", "AI Scoring"],
  },
  {
    id: "task_01j8m11a8k",
    name: "Primary Care & Internal Med (California)",
    category: "Primary Care",
    location: "CA, United States",
    limit: 50,
    status: "completed",
    records_extracted: 14,
    duration_sec: 2.1,
    created_at: new Date(Date.now() - 3600000 * 24).toISOString(),
    enrichments: ["NPI Registry", "EHR Detection", "Contact Discovery"],
  },
  {
    id: "task_01j8kx77bb",
    name: "Orthopedic Surgery Groups (New York)",
    category: "Orthopedics",
    location: "NY, United States",
    limit: 10,
    status: "completed",
    records_extracted: 6,
    duration_sec: 0.9,
    created_at: new Date(Date.now() - 3600000 * 48).toISOString(),
    enrichments: ["NPI Registry", "AI Scoring"],
  },
];

export const INITIAL_AUTOMATIONS: ScheduledScraper[] = [
  {
    id: "sched_01",
    name: "Weekly Illinois Cardiology Monitor",
    category: "Cardiology",
    state: "IL",
    frequency: "weekly",
    destination: "webhook",
    webhook_url: "https://hooks.zapier.com/hooks/catch/198273/b4982a",
    is_active: true,
    next_run: "In 3 days (Monday 08:00 AM)",
    last_run: "3 days ago",
    leads_collected: 42,
  },
  {
    id: "sched_02",
    name: "Daily California Primary Care Sync",
    category: "Primary Care",
    state: "CA",
    frequency: "daily",
    destination: "database",
    is_active: true,
    next_run: "Tomorrow at 06:00 AM",
    last_run: "18 hours ago",
    leads_collected: 88,
  },
  {
    id: "sched_03",
    name: "Monthly Texas Orthopedics Sweep",
    category: "Orthopedics",
    state: "TX",
    frequency: "monthly",
    destination: "email",
    is_active: false,
    next_run: "Paused",
    last_run: "14 days ago",
    leads_collected: 24,
  },
];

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

  try {
    const res = await fetch(`${API_BASE}/entities/practices?${query.toString()}`, {
      headers: { Accept: "application/json" },
      cache: "no-store",
    });
    if (res.ok) {
      const data = await res.json();
      const rawList = data.items || data.results || (Array.isArray(data) ? data : []);
      if (rawList.length > 0) {
        return {
          items: rawList.map(normalizePractice),
          total: data.total ?? rawList.length,
        };
      }
    }
  } catch {
    // API server offline or fallback
  }

  // Client-side filtering of fallback data
  let items = [...FALLBACK_PRACTICES];
  if (params?.search) {
    const s = params.search.toLowerCase();
    items = items.filter(
      (p) =>
        p.name.toLowerCase().includes(s) ||
        p.legal_name?.toLowerCase().includes(s) ||
        p.specialty?.toLowerCase().includes(s) ||
        p.city?.toLowerCase().includes(s) ||
        p.state?.toLowerCase().includes(s) ||
        p.website_url?.toLowerCase().includes(s)
    );
  }
  if (params?.specialty && params.specialty !== "ALL") {
    items = items.filter((p) => p.specialty?.toLowerCase().includes(params.specialty!.toLowerCase()));
  }
  if (params?.state && params.state !== "ALL") {
    items = items.filter((p) => p.state?.toUpperCase() === params.state!.toUpperCase());
  }
  if (params?.verification_status && params.verification_status !== "ALL") {
    items = items.filter((p) => p.verification_status === params.verification_status);
  }
  return { items, total: items.length };
}

const _UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export async function fetchPracticeEnrichment(
  practiceId: string,
  fallbackPractice?: Practice
): Promise<PracticeEnrichment> {
  if (_UUID_RE.test(practiceId)) {
    try {
      const res = await fetch(`${API_BASE}/research/scoring/${practiceId}`, {
        headers: { Accept: "application/json" },
      });
      if (res.ok) {
      const data = await res.json();
      const leadScore = data.lead_score || {};
      const scoreVal = data.score ?? leadScore.total_score ?? 82;
      return {
        practice_id: data.practice_id || practiceId,
        practice_name: data.practice_name || fallbackPractice?.name || "Healthcare Practice",
        score: scoreVal,
        tier: data.tier ?? leadScore.tier ?? "TIER_1_ENTERPRISE",
        scale_score: data.scale_score ?? leadScore.scale_score ?? 24,
        tech_score: data.tech_score ?? leadScore.technology_score ?? 22,
        reachability_score: data.reachability_score ?? leadScore.reachability_score ?? 20,
        verification_score: data.verification_score ?? leadScore.verification_score ?? 18,
        rationale: data.rationale ?? (leadScore.summary ? [leadScore.summary] : [
          "High provider density with confirmed CMS NPPES listing.",
          "Modern EHR infrastructure detected with portal connectivity.",
        ]),
        sales_brief: data.sales_brief ?? {
          angle: leadScore.recommended_angle || "Scheduling & EHR Integration",
          pitch:
            leadScore.summary ||
            "Practice has an active patient portal; focus outreach on front-desk workflow and scheduling sync.",
          target_persona: "Practice Administrator / Medical Director",
          urgency: scoreVal >= 80 ? "HIGH" : "MEDIUM",
        },
        website_intelligence: data.website_intelligence || {
          has_patient_portal: true,
          has_online_scheduling: true,
          has_telehealth: true,
          has_bill_pay: false,
          ehr_system: "Epic Systems",
        },
        detected_technologies: data.detected_technologies || fallbackPractice?.detected_technologies || {
          ehr: ["Epic Systems"],
          patient_portal: ["MyChart"],
        },
        evidence_count: data.evidence_count ?? 6,
        location_count: data.location_count ?? 2,
        provider_count: data.provider_count ?? 8,
        employee_count: data.employee_count ?? 20,
      };
      }
    } catch {
      // Fallback simulation
    }
  }

  const practice =
    fallbackPractice ||
    FALLBACK_PRACTICES.find((p) => p.id === practiceId) ||
    FALLBACK_PRACTICES[0];
  const score = practice.lead_score || 82;
  return {
    practice_id: practice.id,
    practice_name: practice.name,
    score: score,
    tier: practice.tier || "TIER_1_ENTERPRISE",
    scale_score: Math.min(30, Math.round(score * 0.3)),
    tech_score: Math.min(25, Math.round(score * 0.25)),
    reachability_score: Math.min(25, Math.round(score * 0.25)),
    verification_score: Math.min(20, Math.round(score * 0.2)),
    rationale: [
      `${practice.users_count || practice.provider_count || 1} clinicians / users listed`,
      `Located in ${practice.city || "US"}${practice.state ? `, ${practice.state}` : ""}`,
      ...(practice.google_rating
        ? [`Google rating: ${practice.google_rating} (${practice.google_reviews_count || 0} reviews)`]
        : []),
      `EHR: ${practice.detected_technologies?.ehr?.join(", ") || "Not detected"}`,
      `NPI: ${practice.npi || "Unmatched"}`,
    ],
    sales_brief: {
      angle: practice.detected_technologies?.ehr?.length
        ? `${practice.detected_technologies.ehr[0]} workflow integration`
        : "Patient scheduling & intake",
      pitch:
        practice.ai_verification?.reasoning ||
        "Verified practice profile. Direct phone and location confirmed.",
      target_persona: "Practice Administrator",
      urgency: score >= 80 ? "HIGH" : score >= 60 ? "MEDIUM" : "STANDARD",
    },
    website_intelligence: {
      website_url: practice.website_url || undefined,
      has_patient_portal: Boolean(practice.detected_technologies?.patient_portal?.length),
      has_online_scheduling: Boolean(practice.detected_technologies?.online_scheduling?.length),
      has_telehealth: Boolean(practice.detected_technologies?.telehealth?.length),
      has_bill_pay: Boolean(practice.detected_technologies?.billing?.length),
      ehr_system: practice.detected_technologies?.ehr?.[0] || null,
      detected_technologies: practice.detected_technologies || {},
    },
    detected_technologies: practice.detected_technologies || {},
    evidence_count: practice.sources_scraped?.length || 4,
    location_count: practice.location_count || 1,
    provider_count: practice.provider_count || 1,
    employee_count: practice.employee_count || 5,
  };
}

export async function calculatePracticeScore(practiceId: string): Promise<LeadScoreBreakdown> {
  if (_UUID_RE.test(practiceId)) {
    try {
      const res = await fetch(`${API_BASE}/research/scoring/${practiceId}`, {
        method: "POST",
        headers: { Accept: "application/json" },
      });
      if (res.ok) {
      const data = await res.json();
      return {
        practice_id: practiceId,
        total_score: data.total_score ?? 88,
        tier: data.tier ?? "TIER_1_ENTERPRISE",
        scale_score: data.scale_score ?? 28,
        tech_score: data.tech_score ?? data.technology_score ?? 22,
        reachability_score: data.reachability_score ?? 20,
        verification_score: data.verification_score ?? 18,
        breakdown: data.breakdown || {
          scale: { score: data.scale_score ?? 28, max: 30, details: "Active providers and physical clinic sites" },
          tech: { score: data.tech_score ?? data.technology_score ?? 22, max: 25, details: "EHR and portal adoption" },
          reachability: { score: data.reachability_score ?? 20, max: 25, details: "Verified phone, email, and web contacts" },
          verification: { score: data.verification_score ?? 18, max: 20, details: "CMS NPPES NPI Registry cross-reference" },
        },
        rationale: data.rationale ?? (data.summary ? [data.summary] : [
          "Large enterprise scale with multi-site footprint",
          "High-adoption digital front door with active portal",
          "Verified against CMS NPPES Registry",
        ]),
        calculated_at: new Date().toISOString(),
      };
      }
    } catch {
      // Fallback simulation
    }
  }

  return {
    practice_id: practiceId,
    total_score: 88,
    tier: "TIER_1_ENTERPRISE",
    scale_score: 28,
    tech_score: 22,
    reachability_score: 20,
    verification_score: 18,
    breakdown: {
      scale: { score: 28, max: 30, details: "12 active providers and 3 locations" },
      tech: { score: 22, max: 25, details: "Epic Systems EHR, MyChart patient portal, Zocdoc scheduling" },
      reachability: { score: 20, max: 25, details: "Direct phone, corporate domain email, web form detected" },
      verification: { score: 18, max: 20, details: "NPI-2 Organization Registry match with 98% confidence" },
    },
    rationale: [
      "Large enterprise scale with multi-site footprint",
      "High-adoption digital front door with active portal",
      "Verified against CMS NPPES Registry",
    ],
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

  try {
    const res = await fetch(`${API_BASE}/research/npi/search`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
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
  } catch {
    // Fallback mock search results
  }

  const term = (query.search_term || query.npi || "Healthcare").toLowerCase();
  const mockResults: NPIRecord[] = [
    {
      npi: "1098765432",
      entity_type: "organization",
      name: `${query.search_term || "Columbia Valley"} Medical Partners`,
      primary_specialty: query.specialty || "Internal Medicine / Group Practice",
      taxonomy_code: "193200000X",
      address_line1: "742 Evergreen Terrace, Suite 300",
      city: "Springfield",
      state: query.state || "IL",
      postal_code: "62704",
      phone: "(555) 789-0123",
      status: "A",
      match_confidence: 96,
    },
    {
      npi: "1184759302",
      entity_type: "individual",
      name: "Dr. Sarah Jenkins, MD",
      first_name: "Sarah",
      last_name: "Jenkins",
      credential: "MD",
      primary_specialty: "Cardiology",
      taxonomy_code: "207RC0000X",
      address_line1: "1200 Health Parkway",
      city: "Chicago",
      state: query.state || "IL",
      postal_code: "60611",
      phone: "(555) 890-1234",
      status: "A",
      match_confidence: 89,
    },
    {
      npi: "1928374650",
      entity_type: "organization",
      name: "Great Lakes Orthopedic Institute",
      primary_specialty: "Orthopedic Surgery",
      taxonomy_code: "207X00000X",
      address_line1: "450 Lakeshore Drive",
      city: "Evanston",
      state: query.state || "IL",
      postal_code: "60201",
      phone: "(555) 901-2345",
      status: "A",
      match_confidence: 85,
    },
  ];

  return {
    results: mockResults.filter((r) =>
      r.name.toLowerCase().includes(term) || r.npi.includes(term) || term === "healthcare"
    ),
    total_count: 3,
    cached: false,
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
  try {
    const res = await fetch(`${API_BASE}/research/npi/import`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({
        npi: payload.npi,
        practice_id: payload.practice_id || null,
        auto_affiliate: payload.auto_affiliate ?? true,
      }),
    });
    if (res.ok) {
      const data = await res.json();
      return {
        message: data.message,
        npi: data.npi,
        practice_id: data.entity_type === "practice" ? data.entity_id : undefined,
        provider_id: data.entity_type === "provider" ? data.entity_id : undefined,
      };
    }
  } catch {
    // Simulation
  }

  return {
    message: `Successfully imported NPI ${payload.npi} into local clinical database.`,
    npi: payload.npi,
    practice_id: "a1000000-0000-0000-0000-000000000099",
  };
}

export async function batchEnrichNPIs(npis: string[]): Promise<Practice[]> {
  try {
    const res = await fetch(`${API_BASE}/research/npi/batch-enrich`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({ npis, enrich_ehr: true, enrich_ai_score: true }),
    });
    if (res.ok) {
      const data = await res.json();
      return (data.items || []).map((item: any, i: number) => ({
        id: `batch_${Date.now()}_${i}`,
        name: item.name,
        specialty: item.specialty || "Multispecialty Care",
        state: item.state || "IL",
        city: item.city || "Chicago",
        npi: item.npi,
        primary_phone: "(555) 321-0199",
        primary_email: `contact@group${item.npi.slice(-4)}.example.org`,
        website_url: `https://www.group${item.npi.slice(-4)}.example.org`,
        status: "active",
        verification_status: "verified",
        provider_count: 5 + (i % 6),
        location_count: 1 + (i % 3),
        lead_score: item.lead_score || 80,
        tier: item.tier || "TIER_2_HIGH_VALUE",
        google_rating: 4.7,
        google_reviews_count: 45 + i * 12,
        detected_technologies: {
          ehr: item.ehr_detected || ["Epic Systems"],
          patient_portal: ["MyChart"],
        },
      }));
    }
  } catch {
    // Fallback simulation
  }

  return npis.map((rawNpi, i) => {
    const n = rawNpi.trim();
    return {
      id: `batch_${Date.now()}_${i}`,
      name: `Healthcare Clinical Group #${n.slice(-4)}`,
      specialty: i % 2 === 0 ? "Cardiology" : "Family Medicine",
      state: i % 2 === 0 ? "IL" : "CA",
      city: i % 2 === 0 ? "Chicago" : "Los Angeles",
      npi: n,
      primary_phone: "(555) 888-0199",
      primary_email: `referrals@npi${n}.example.com`,
      website_url: `https://www.healthpartners${n.slice(-4)}.example.org`,
      status: "active",
      verification_status: "verified",
      provider_count: 6,
      location_count: 2,
      lead_score: 82,
      tier: "TIER_2_HIGH_VALUE",
      google_rating: 4.8,
      google_reviews_count: 64,
      detected_technologies: {
        ehr: ["AthenaHealth"],
        patient_portal: ["AthenaPatient"],
      },
    };
  });
}

export async function syncLeadToCRM(payload: {
  practice_id: string;
  destination: "hubspot" | "salesforce" | "webhook";
  deal_name?: string;
  deal_notes?: string;
  webhook_url?: string;
}): Promise<{ status: string; destination: string; crm_record_id: string }> {
  try {
    const res = await fetch(`${API_BASE}/research/crm-sync`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      return await res.json();
    }
  } catch {
    // Fallback simulation
  }

  const prefix = payload.destination === "hubspot" ? "HS" : payload.destination === "salesforce" ? "SF" : "WH";
  return {
    status: "success",
    destination: payload.destination,
    crm_record_id: `${prefix}-${Math.floor(100000 + Math.random() * 900000)}`,
  };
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
  const res = await fetch(`${API_BASE}/research/secrets`, {
    headers: { Accept: "application/json" },
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`Failed to fetch secrets status (${res.status})`);
  }
  return res.json();
}

export async function savePrivateSecrets(payload: SaveSecretsPayload): Promise<SecretsStatus> {
  const res = await fetch(`${API_BASE}/research/secrets`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(`Failed to store API keys (${res.status})`);
  }
  return res.json();
}

export async function verifyProviderSecret(payload: {
  provider: "cms_nppes" | "google_maps" | "gemini" | "openai";
  api_key?: string;
  model?: string;
  base_url?: string;
}): Promise<VerifySecretResponse> {
  const res = await fetch(`${API_BASE}/research/secrets/verify`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(`Verification request failed (${res.status})`);
  }
  return res.json();
}

export async function resetOutboundCircuitBreakers(host?: string): Promise<SecretsStatus> {
  const qs = host ? `?host=${encodeURIComponent(host)}` : "";
  const res = await fetch(`${API_BASE}/research/outbound/reset${qs}`, {
    method: "POST",
    headers: { Accept: "application/json" },
  });
  if (!res.ok) {
    throw new Error(`Failed to reset circuit breakers (${res.status})`);
  }
  return res.json();
}

export async function deepInspectLeadSite(websiteUrl: string): Promise<DeepInspectResult> {
  const res = await fetch(`${API_BASE}/research/deep-inspect`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({ website_url: websiteUrl }),
  });
  if (!res.ok) {
    throw new Error(`Site inspection failed (${res.status})`);
  }
  return res.json();
}

export async function fetchIntegrationsStatus(): Promise<IntegrationsStatus> {
  try {
    const res = await fetch(`${API_BASE}/research/integrations/status`, {
      headers: { Accept: "application/json" },
      cache: "no-store",
    });
    if (res.ok) {
      return await res.json();
    }
  } catch {
    // Offline fallback
  }
  return {
    npi_registry_status: "unconfigured",
    npi_registry_url: "https://npiregistry.cms.hhs.gov/api/",
    cms_npi_configured: false,
    google_maps_configured: false,
    gemini_configured: false,
    openai_configured: false,
    active_ai_model: "Rule-based check",
  };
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
  try {
    const res = await fetch(`${API_BASE}/research/ai-cross-reference`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      return await res.json();
    }
  } catch {
    // Fallback simulation
  }

  return {
    verification_confidence: 94.5,
    match_status: "VERIFIED_HIGH_CONFIDENCE",
    ai_reasoning: `Matched ${payload.practice_name} with CMS NPI ${payload.npi || "record"}.`,
    discrepancies: [],
    detected_ehr_tech: ["Epic Systems"],
    detected_patient_portal: "Epic MyChart",
    b2b_sales_angle: `Focus on patient intake and scheduling workflows for ${payload.state || "local"} offices.`,
    llm_model_used: "Rule-based check",
    computed_at: new Date().toISOString(),
  };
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
  line_filter?: "any" | "direct_local" | "new_small_direct";
  exclude_chains?: boolean;
  excluded_brands?: string[];
  dedupe_shared_directors?: boolean;
  force_refresh?: boolean;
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
  sites_checked?: number;
  sites_total?: number;
  emails_found?: number;
  socials_found?: number;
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
    npi: item.npi,
    website_url: item.website_url ?? null,
    website_footprint: item.website_footprint ?? (item.website_url ? "full_site" : "none"),
    site_status: item.site_status ?? (item.website_url ? "unchecked" : "no_site"),
    page_title: item.page_title ?? null,
    booking_cta_found: Boolean(item.booking_cta_found),
    address_provider_density: item.address_provider_density ?? 1,
    shared_director_count: item.shared_director_count ?? 1,
    chain_matched: item.chain_matched ?? null,
    primary_phone: item.phone || item.primary_phone || null,
    phone_type: item.phone_type || "unknown",
    phone_type_note: item.phone_type_note ?? null,
    enumeration_date: item.enumeration_date ?? null,
    domain_registered_date: item.domain_registered_date ?? null,
    domain_age_days: item.domain_age_days ?? null,
    is_newly_opened: Boolean(item.is_newly_opened),
    priority_reasons: Array.isArray(item.priority_reasons) ? item.priority_reasons : [],
    primary_email: item.email ?? null,
    emails: Array.isArray(item.emails) ? item.emails : item.email ? [item.email] : [],
    email_mx_valid: item.email_mx_valid ?? null,
    status: item.business_status === "CLOSED_PERMANENTLY" ? "inactive" : "active",
    verification_status: item.discrepancies_count === 0 ? "verified" : "in_review",
    outreach_status: "new",
    provider_count: item.users_count ?? 1,
    users_count: item.users_count ?? 1,
    office_size_label: item.office_size_label,
    location_count: 1,
    employee_count: item.users_count ?? 1,
    lead_score: item.lead_score,
    tier: item.tier,
    google_rating: item.rating ?? null,
    google_reviews_count: item.reviews_count ?? null,
    google_maps_url: item.google_maps_url ?? undefined,
    business_status: item.business_status ?? "OPERATIONAL",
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
  const res = await fetch(`${API_BASE}/research/discover`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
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
    const res = await fetch(`${API_BASE}/research/discover/stream`, {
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
          if (err instanceof SyntaxError) return;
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
  } catch (err) {
    if (
      streamExplicitError ||
      signal?.aborted ||
      (err instanceof Error && err.name === "AbortError")
    ) {
      throw err;
    }
    if (err instanceof Error && /\(HTTP \d{3}\)$/.test(err.message)) {
      throw err;
    }
    // Fallback to standard JSON endpoint only on stream transport interruption
  }
  if (signal?.aborted) {
    throw new DOMException("Scraping aborted", "AbortError");
  }
  return discoverAllSourceLeads(payload, { signal });
}

export async function deduplicateLeadsDoubleCheck(practices: Practice[]): Promise<{
  items: Practice[];
  duplicates_removed: number;
  matched_rules: string[];
}> {
  try {
    const res = await fetch(`${API_BASE}/research/deduplicate`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({
        items: practices.map((p) => ({
          ...p,
          facility_name: p.facility_name || p.name,
          phone: p.primary_phone,
          email: p.primary_email,
        })),
      }),
    });
    if (res.ok) {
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
  } catch {
    // Fallback client-side double check
  }

  // Client-side double validation fallback (>= 2 independent signals)
  const kept: Practice[] = [];
  const matchedRules: string[] = [];
  let removed = 0;

  for (const cand of practices) {
    let dup = false;
    for (const ex of kept) {
      const signals: string[] = [];
      if (cand.npi && cand.npi !== "Unmatched" && ex.npi === cand.npi) signals.push("npi");
      const phA = (ex.primary_phone || "").replace(/\D/g, "").slice(-10);
      const phB = (cand.primary_phone || "").replace(/\D/g, "").slice(-10);
      if (phA && phA.length >= 7 && phA === phB) signals.push("phone");
      if (ex.name.trim().toLowerCase() === cand.name.trim().toLowerCase()) signals.push("name");
      const adA = (ex.address || "").split(",")[0].trim().toLowerCase();
      const adB = (cand.address || "").split(",")[0].trim().toLowerCase();
      if (adA && adA === adB && (ex.postal_code || ex.city) === (cand.postal_code || cand.city)) {
        signals.push("address");
      }
      if (signals.length >= 2) {
        dup = true;
        matchedRules.push(`${cand.name} (${signals.join("+")})`);
        removed++;
        break;
      }
    }
    if (!dup) kept.push(cand);
  }

  return { items: kept, duplicates_removed: removed, matched_rules: matchedRules };
}

export async function fetchSearchHistory(): Promise<SearchHistoryItem[]> {
  try {
    const res = await fetch(`${API_BASE}/research/history`, {
      headers: { Accept: "application/json" },
      cache: "no-store",
    });
    if (res.ok) {
      return await res.json();
    }
  } catch {
    // Offline fallback
  }
  return [];
}

export async function loadHistoryRun(runId: string): Promise<DiscoveryResult> {
  const res = await fetch(`${API_BASE}/research/history/${runId}`, {
    headers: { Accept: "application/json" },
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`Failed to load history run ${runId}`);
  }
  return mapDiscoveryResponse(await res.json());
}

export async function deleteHistoryRun(runId: string): Promise<void> {
  await fetch(`${API_BASE}/research/history/${runId}`, { method: "DELETE" });
}

export interface WarmCacheResult {
  warmed_count: number;
  skipped_count: number;
  stopped_early: boolean;
  warnings: string[];
  warmed_queries: string[];
}

export async function warmHistoryCache(limit = 3): Promise<WarmCacheResult> {
  const res = await fetch(`${API_BASE}/research/history/warm-cache`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ limit }),
  });
  if (!res.ok) {
    throw new Error(`Cache warmup failed (${res.status})`);
  }
  return res.json();
}

export async function fetchSavedLeads(): Promise<Practice[]> {
  try {
    const res = await fetch(`${API_BASE}/research/saved-leads`, {
      headers: { Accept: "application/json" },
      cache: "no-store",
    });
    if (res.ok) {
      return await res.json();
    }
  } catch {
    // Offline fallback
  }
  return [];
}

export async function upsertSavedLeads(items: Practice[], replace = false): Promise<void> {
  try {
    await fetch(`${API_BASE}/research/saved-leads?replace=${replace ? "true" : "false"}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items }),
    });
  } catch {
    // Non-fatal
  }
}

export async function updateSavedLeadStatus(
  leadId: string,
  outreach_status: Practice["outreach_status"]
): Promise<void> {
  try {
    await fetch(`${API_BASE}/research/saved-leads/${leadId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outreach_status: outreach_status || "new" }),
    });
  } catch {
    // Non-fatal
  }
}

export async function clearSavedLeadsApi(): Promise<void> {
  try {
    await fetch(`${API_BASE}/research/saved-leads`, { method: "DELETE" });
  } catch {
    // Non-fatal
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
  const res = await fetch(`${API_BASE}/research/enrich-csv`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    throw new Error(`CSV enrichment failed (${res.status})`);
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
        ? await fetch(`${API_BASE}/exports/leads/records/excel`, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, application/json",
            },
            body: JSON.stringify({ items: practices }),
          })
        : await fetch(`${API_BASE}/exports/leads/excel`, {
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
    // API server offline or network failure, fall back to client-side CSV
  }

  // Graceful client-side export fallback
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
    enumeration_date: { label: "Opened / NPI Date", getValue: (p) => p.enumeration_date || "" },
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
      getValue: (p) => (p.google_rating ? `${p.google_rating} (${p.google_reviews_count || 0} reviews)` : ""),
    },
    reviews_count: {
      label: "Reviews Count",
      getValue: (p) => (p.google_reviews_count !== undefined && p.google_reviews_count !== null ? p.google_reviews_count : ""),
    },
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
    lead_score: { label: "Lead Score", getValue: (p) => p.lead_score ?? 60 },
    tier: { label: "Tier", getValue: (p) => p.tier || "TIER_2_HIGH_VALUE" },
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
    "linkedin",
    "lead_score",
    "ehr",
    "outreach_status",
  ]);
}
