import hashlib
import json
import logging
import re
import threading
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import Settings
from app.schemas.research import (
    AICrossReferenceRequest,
    AICrossReferenceResponse,
    DiscrepancyItem,
)
from app.services import adaptive_planner, local_cache, outbound_guard, secrets_vault
from app.services.outbound import OutboundPolicyError, validate_outbound_url_syntax

logger = logging.getLogger(__name__)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
_AI_CACHE_TTL_HOURS = 336  # 14 days
_AI_BATCH_MAX_ITEMS = 8
_CLIENT_LOCK = threading.Lock()
_SHARED_HTTP_CLIENT: httpx.Client | None = None


def _get_shared_client() -> httpx.Client:
    """Return a lazily initialized keep-alive httpx.Client shared across LLM calls."""
    global _SHARED_HTTP_CLIENT
    with _CLIENT_LOCK:
        if _SHARED_HTTP_CLIENT is None or getattr(_SHARED_HTTP_CLIENT, "is_closed", False):
            _SHARED_HTTP_CLIENT = httpx.Client(
                timeout=20.0,
                limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
            )
        return _SHARED_HTTP_CLIENT


def close_shared_client() -> None:
    """Close the shared keep-alive httpx.Client cleanly on application shutdown."""
    global _SHARED_HTTP_CLIENT
    with _CLIENT_LOCK:
        client = _SHARED_HTTP_CLIENT
        _SHARED_HTTP_CLIENT = None
    if client is not None and not getattr(client, "is_closed", False):
        closer = getattr(client, "close", None)
        if callable(closer):
            closer()


def _build_ai_cache_key(
    payload: AICrossReferenceRequest, *, provider: str, model: str
) -> str:
    sample_digest = hashlib.sha256(
        (payload.website_text_sample or "")[:1200].encode("utf-8")
    ).hexdigest()[:16]
    key_obj = {
        "p": provider,
        "m": model,
        "c": payload.task_complexity,
        "npi": (payload.npi or "").strip(),
        "name": (payload.practice_name or "").strip().lower(),
        "cms_name": (payload.npi_official_name or "").strip().lower(),
        "city": (payload.city or "").strip().lower(),
        "state": (payload.state or "").strip().upper(),
        "phone": re.sub(r"\D", "", payload.phone or "")[-10:],
        "url": (payload.website_url or "").strip().lower(),
        "txt": sample_digest,
    }
    raw = json.dumps(key_obj, sort_keys=True, separators=(",", ":"))
    return f"ai_rev:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


def _read_cached_ai(
    cache_db_path: str | None, cache_key: str
) -> AICrossReferenceResponse | None:
    if not cache_db_path:
        return None
    try:
        cached = local_cache.get_cached_onsite(cache_db_path, cache_key)
        if not isinstance(cached, dict):
            return None
        return AICrossReferenceResponse.model_validate(cached)
    except Exception as exc:
        logger.debug("AI cache read skipped (%s).", type(exc).__name__)
        return None


def _write_cached_ai(
    cache_db_path: str | None, cache_key: str, res: AICrossReferenceResponse
) -> None:
    if not cache_db_path or _is_llm_fallback(res):
        return
    try:
        payload = res.model_dump(mode="json")
        local_cache.set_cached_onsite(
            cache_db_path, cache_key, payload, ttl_hours=_AI_CACHE_TTL_HOURS
        )
    except Exception as exc:
        logger.debug("AI cache write skipped (%s).", type(exc).__name__)

_VALID_MATCH_STATUSES = {
    "VERIFIED_EXACT",
    "VERIFIED_HIGH_CONFIDENCE",
    "PARTIAL_DISCREPANCY",
    "MISMATCH_ALERT",
}

_NAME_STOP_WORDS = {
    "clinic",
    "health",
    "healthcare",
    "medical",
    "center",
    "care",
    "associates",
    "group",
    "partners",
    "institute",
    "practice",
    "specialists",
    "services",
    "hospital",
    "physicians",
    "llc",
    "inc",
    "pc",
    "pllc",
    "corp",
    "md",
    "do",
    "of",
    "and",
    "the",
}

_SYSTEM_INSTRUCTION = (
    "You are LeadX's Healthcare Intelligence AI reasoning brain. "
    "Cross-reference healthcare practice data from Google Maps, onsite websites, and "
    "social profiles against official CMS NPPES NPI Registry records. "
    "Assess entity resolution accuracy, uncover discrepancies (legal vs operating name, "
    "address moves, closed clinic status, credentials, specialty mismatches), "
    "detect EHR/portal technology stacks, and formulate a B2B sales outreach angle. "
    "Respond strictly with valid JSON conforming to the requested schema."
)


def _strip_json_fences(raw_text: str) -> str:
    """Strip optional Markdown code fences around JSON output."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _build_user_prompt(payload: AICrossReferenceRequest) -> str:
    return f"""
Official CMS NPPES Registry Record:
- NPI Number: {payload.npi or 'Unknown'}
- Official Registered Legal Name: {payload.npi_official_name or 'N/A'}
- Registered Practice Address: {payload.npi_official_address or 'N/A'}
- Primary Healthcare Taxonomy / Specialty: {payload.npi_taxonomy or 'N/A'}

Google Maps / Onsite Web / Social Entity:
- Practice Display Name: {payload.practice_name}
- Scraped City / State: {payload.city or 'N/A'}, {payload.state or 'N/A'}
- Primary Phone: {payload.phone or 'N/A'}
- Website URL: {payload.website_url or 'N/A'}
- Onsite / Google Maps / Social Sample:
\"\"\"{payload.website_text_sample or 'No website text available.'}\"\"\"

Generate JSON response with these exact keys:
{{
  "verification_confidence": <number between 0.0 and 100.0>,
  "match_status": <VERIFIED_EXACT|VERIFIED_HIGH_CONFIDENCE|PARTIAL_DISCREPANCY|MISMATCH_ALERT>,
  "ai_reasoning": <concise summary of cross-referencing audit findings>,
  "discrepancies": [
    {{
      "field": <field name>,
      "cms_value": <value or null>,
      "scraped_value": <value or null>,
      "explanation": <plain language explanation of the difference>
    }}
  ],
  "detected_ehr_tech": [<list of detected EHR or clinical software names>],
  "detected_patient_portal": <portal name or null>,
  "b2b_sales_angle": <strategic value proposition for clinical sales outreach>
}}
"""


def _coerce_confidence(value: Any, default: float = 85.0) -> float:
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, int | float):
        raw = float(value)
    else:
        cleaned = str(value).strip().rstrip("%").strip()
        try:
            raw = float(cleaned)
        except ValueError:
            return default
    return max(0.0, min(100.0, round(raw, 1)))


def _parse_llm_json_response(
    raw_json_str: str,
    payload: AICrossReferenceRequest,
    *,
    model_label: str,
) -> AICrossReferenceResponse:
    parsed = json.loads(_strip_json_fences(raw_json_str))
    if not isinstance(parsed, dict):
        raise ValueError("LLM response JSON must be an object.")
    confidence = _coerce_confidence(parsed.get("verification_confidence"), default=85.0)

    raw_status = str(parsed.get("match_status") or "VERIFIED_HIGH_CONFIDENCE").upper()
    match_status = raw_status if raw_status in _VALID_MATCH_STATUSES else "VERIFIED_HIGH_CONFIDENCE"

    raw_discs = parsed.get("discrepancies")
    discrepancies = [
        DiscrepancyItem(
            field=str(d.get("field") or "unknown"),
            cms_value=d.get("cms_value"),
            scraped_value=d.get("scraped_value"),
            explanation=str(d.get("explanation") or ""),
        )
        for d in (raw_discs if isinstance(raw_discs, list) else [])
        if isinstance(d, dict)
    ]

    raw_ehr = parsed.get("detected_ehr_tech")
    detected_ehr = [str(item) for item in raw_ehr] if isinstance(raw_ehr, list) else []
    raw_portal = parsed.get("detected_patient_portal")
    detected_portal = (
        str(raw_portal).strip() or None
        if isinstance(raw_portal, str)
        else None
    )
    default_pitch = "Contact leadership with customized clinical value proposition."

    return AICrossReferenceResponse(
        verification_confidence=confidence,
        match_status=match_status,
        ai_reasoning=str(
            parsed.get("ai_reasoning") or f"Verified with {model_label}."
        ),
        discrepancies=discrepancies,
        detected_ehr_tech=detected_ehr,
        detected_patient_portal=detected_portal,
        b2b_sales_angle=str(parsed.get("b2b_sales_angle") or default_pitch),
        llm_model_used=model_label,
        computed_at=datetime.now(UTC),
    )


def heuristic_cross_reference(
    payload: AICrossReferenceRequest, model_tag: str = "LeadX-RulesEngine"
) -> AICrossReferenceResponse:
    """Heuristic fallback cross-referencing engine when no LLM API key is configured."""
    discrepancies: list[DiscrepancyItem] = []
    has_npi = bool(payload.npi and payload.npi.strip() and payload.npi.strip() != "Unmatched")
    confidence = 85.0 if has_npi else 50.0
    detected_ehr: list[str] = []
    detected_portal: str | None = None

    name_clean = (payload.practice_name or "").strip().lower()
    cms_name_clean = (payload.npi_official_name or "").strip().lower()
    if cms_name_clean and name_clean:
        tokens_scraped = set(re.findall(r"\w+", name_clean)) - _NAME_STOP_WORDS
        tokens_cms = set(re.findall(r"\w+", cms_name_clean)) - _NAME_STOP_WORDS
        if not tokens_scraped:
            tokens_scraped = set(re.findall(r"\w+", name_clean))
        if not tokens_cms:
            tokens_cms = set(re.findall(r"\w+", cms_name_clean))
        common = tokens_scraped & tokens_cms
        if not common:
            confidence -= 25.0
            discrepancies.append(
                DiscrepancyItem(
                    field="entity_name",
                    cms_value=payload.npi_official_name,
                    scraped_value=payload.practice_name,
                    explanation=(
                        "Practice brand name has low textual overlap with official "
                        "CMS registry legal entity name."
                    ),
                )
            )
        elif len(common) < min(len(tokens_scraped), len(tokens_cms)):
            confidence += 5.0
        else:
            confidence += 10.0

    if payload.state:
        state_code = payload.state.strip().upper()
        addr_up = (payload.npi_official_address or "").upper()
        state_present = bool(
            addr_up and re.search(rf"(?:^|[\s,]){re.escape(state_code)}(?:$|[\s,\d])", addr_up)
        )
        if payload.npi_official_address and not state_present:
            confidence -= 20.0
            discrepancies.append(
                DiscrepancyItem(
                    field="jurisdiction_state",
                    cms_value=payload.npi_official_address,
                    scraped_value=payload.state,
                    explanation=(
                        f"State '{payload.state}' does not match CMS registered "
                        "practice location address."
                    ),
                )
            )
        elif state_present:
            confidence += 5.0

    text_corpus = (
        f"{payload.practice_name} {payload.website_text_sample or ''} "
        f"{payload.website_url or ''}"
    ).lower()

    ehr_signatures = {
        "Epic Systems": ["epic", "mychart", "epiccare", "epiclink"],
        "athenahealth": ["athena", "athenahealth", "athenanet", "athenaone"],
        "eClinicalWorks": ["eclinicalworks", "ecw", "healow", "ecwcloud"],
        "Cerner / Oracle Health": ["cerner", "healthelife", "millennium", "oracle health"],
        "NextGen Healthcare": ["nextgen", "nextmd"],
        "Modernizing Medicine": ["modmed", "ema.md", "modernizing medicine"],
        "Kareo": ["kareo"],
        "DrChrono": ["drchrono"],
        "CharmHealth": ["charmhealth", "charm portal"],
    }

    for ehr_name, patterns in ehr_signatures.items():
        if any(
            re.search(rf"(?<![a-z0-9]){re.escape(pat)}(?![a-z0-9])", text_corpus)
            for pat in patterns
        ):
            if ehr_name not in detected_ehr:
                detected_ehr.append(ehr_name)

    portal_signatures = {
        "Epic MyChart": ["mychart"],
        "athenaCommunicator": ["athenacommunicator", "athenahealth.com/portal", "athenanet"],
        "Healow Patient Portal": ["healow"],
        "NextMD Patient Portal": ["nextmd"],
        "FollowMyHealth": ["followmyhealth"],
        "NexHealth Portal": ["nexhealth"],
        "InteliChart": ["intelichart"],
    }
    for portal_name, patterns in portal_signatures.items():
        if any(pat in text_corpus for pat in patterns):
            detected_portal = portal_name
            break

    confidence = max(10.0, min(99.0, confidence))
    if confidence >= 90.0 and not discrepancies:
        match_status = "VERIFIED_EXACT"
    elif confidence >= 75.0:
        match_status = "VERIFIED_HIGH_CONFIDENCE"
    elif confidence >= 50.0:
        match_status = "PARTIAL_DISCREPANCY"
    else:
        match_status = "MISMATCH_ALERT"

    tech_str = ", ".join(detected_ehr) if detected_ehr else "No EHR detected"
    region = payload.state or "this region"
    sales_angle = (
        f"Uses {tech_str}; pitch integration and patient intake workflows for {region}."
        if detected_ehr
        else f"No public EHR found; open opportunity for intake or scheduling tools in {region}."
    )

    reasoning = (
        f"Matched NPI #{payload.npi} against {payload.practice_name} "
        f"({confidence:.0f}% match). Tech found: {tech_str}."
        if has_npi
        else f"No CMS NPI matched for {payload.practice_name} ({confidence:.0f}% unverified). "
        f"Tech found: {tech_str}."
    )

    return AICrossReferenceResponse(
        verification_confidence=round(confidence, 1),
        match_status=match_status,
        ai_reasoning=reasoning,
        discrepancies=discrepancies,
        detected_ehr_tech=detected_ehr,
        detected_patient_portal=detected_portal,
        b2b_sales_angle=sales_angle,
        llm_model_used=model_tag,
        computed_at=datetime.now(UTC),
    )


def _infer_provider_from_key(api_key: str) -> str:
    clean = api_key.strip()
    if clean.startswith("sk-"):
        return "openai"
    if clean.startswith("AIza"):
        return "gemini"
    return "gemini"


def _extract_provider_error(resp: httpx.Response, secret_key: str) -> str:
    detail = ""
    try:
        err = resp.json().get("error")
        if isinstance(err, dict):
            detail = str(err.get("message") or "").strip()
        elif isinstance(err, str):
            detail = err.strip()
    except Exception:
        detail = resp.text.strip()
    return secrets_vault.sanitize_error_message(detail, secret_key)


def verify_gemini_key(api_key: str, model_name: str = "gemini-2.5-flash") -> tuple[bool, str]:
    """Verify a Google Gemini API key via a tiny live generateContent call."""
    clean_key = (api_key or "").strip()
    if not clean_key:
        return False, "No Gemini API key provided."

    model = (model_name or "gemini-2.5-flash").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]+", model):
        return False, "Invalid Gemini model name."
    url = f"{GEMINI_API_BASE}/{model}:generateContent"
    headers = {"Content-Type": "application/json", "x-goog-api-key": clean_key}
    body: dict[str, Any] = {
        "contents": [{"parts": [{"text": 'Reply strictly with JSON: {"ok": true}'}]}],
        "generationConfig": {
            "response_mime_type": "application/json",
            "temperature": 0.0,
            "maxOutputTokens": 256,
        },
    }
    try:
        resp = outbound_guard.guarded_sync_request(
            _get_shared_client(), "POST", url, headers=headers, json=body, timeout=12.0
        )
        if resp.status_code == 200:
            return True, f"Gemini API verified ({model})."
        err_msg = _extract_provider_error(resp, clean_key)
        fallback_msg = err_msg or "Key or model rejected"
        return False, f"Gemini error (HTTP {resp.status_code}): {fallback_msg}"
    except Exception as exc:
        return False, f"Network error reaching Gemini API: {type(exc).__name__}"


def verify_openai_key(
    api_key: str,
    model_name: str = "gpt-4o-mini",
    base_url: str = "https://api.openai.com/v1",
) -> tuple[bool, str]:
    """Verify an OpenAI or OpenAI-compatible API key via a tiny live chat request."""
    clean_key = (api_key or "").strip()
    if not clean_key:
        return False, "No OpenAI API key provided."

    model = (model_name or "gpt-4o-mini").strip()
    endpoint = f"{(base_url or 'https://api.openai.com/v1').rstrip('/')}/chat/completions"
    try:
        validate_outbound_url_syntax(endpoint, allow_http=False)
    except OutboundPolicyError as exc:
        return False, f"OpenAI base URL rejected: {exc}"
    headers = {"Authorization": f"Bearer {clean_key}", "Content-Type": "application/json"}
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": "Reply with OK"}],
    }
    try:
        resp = outbound_guard.guarded_sync_request(
            _get_shared_client(), "POST", endpoint, headers=headers, json=body, timeout=12.0
        )
        if resp.status_code == 200:
            return True, f"OpenAI API verified ({model})."
        err_msg = _extract_provider_error(resp, clean_key)
        fallback_msg = err_msg or "Key or model rejected"
        return False, f"OpenAI error (HTTP {resp.status_code}): {fallback_msg}"
    except Exception as exc:
        return False, f"Network error reaching OpenAI API: {type(exc).__name__}"


def cross_reference_with_gemini(
    payload: AICrossReferenceRequest,
    api_key: str,
    model_name: str = "gemini-2.5-flash",
) -> AICrossReferenceResponse:
    """Perform cross-referencing and clinical reasoning using Google Gemini API."""
    clean_model = (model_name or "gemini-2.5-flash").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]+", clean_model):
        return heuristic_cross_reference(payload, model_tag="Gemini-InvalidModel")
    url = f"{GEMINI_API_BASE}/{clean_model}:generateContent"
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key.strip()}
    request_body: dict[str, Any] = {
        "system_instruction": {"parts": [{"text": _SYSTEM_INSTRUCTION}]},
        "contents": [{"parts": [{"text": _build_user_prompt(payload)}]}],
        "generationConfig": {"response_mime_type": "application/json", "temperature": 0.2},
    }

    try:
        t0 = time.perf_counter()
        resp = outbound_guard.guarded_sync_request(
            _get_shared_client(),
            "POST",
            url,
            headers=headers,
            json=request_body,
            timeout=20.0,
        )
        if resp.status_code != 200:
            logger.warning("Gemini API returned status %s. Falling back.", resp.status_code)
            return heuristic_cross_reference(
                payload, model_tag=f"Gemini-Fallback (HTTP {resp.status_code})"
            )

        data = resp.json()
        candidates = data.get("candidates", [])
        parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
        if not parts:
            return heuristic_cross_reference(payload, model_tag="Gemini-EmptyResponse")

        text_val = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))
        res = _parse_llm_json_response(
            text_val or "{}",
            payload,
            model_label=clean_model,
        )
        usage = data.get("usageMetadata", {}) if isinstance(data, dict) else {}
        if isinstance(usage, dict):
            p_tok = int(usage.get("promptTokenCount") or 0)
            c_tok = int(usage.get("candidatesTokenCount") or 0) + int(
                usage.get("thoughtsTokenCount") or 0
            )
            res.prompt_tokens = p_tok
            res.completion_tokens = c_tok
            res.estimated_cost_usd = adaptive_planner.estimate_token_cost_usd(
                clean_model, p_tok, c_tok
            )
        res.latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        return res
    except Exception as exc:
        logger.error("Exception while calling Gemini API: %s", type(exc).__name__)
        return heuristic_cross_reference(
            payload, model_tag=f"Gemini-ExceptionFallback ({type(exc).__name__})"
        )


def cross_reference_with_openai(
    payload: AICrossReferenceRequest,
    api_key: str,
    model_name: str = "gpt-4o-mini",
    base_url: str = "https://api.openai.com/v1",
) -> AICrossReferenceResponse:
    """Perform cross-referencing using OpenAI or an OpenAI-compatible REST endpoint."""
    endpoint = f"{base_url.rstrip('/')}/chat/completions"
    try:
        validate_outbound_url_syntax(endpoint, allow_http=False)
    except OutboundPolicyError:
        return heuristic_cross_reference(payload, model_tag="OpenAI-BlockedURLFallback")
    messages = [
        {"role": "system", "content": _SYSTEM_INSTRUCTION},
        {"role": "user", "content": _build_user_prompt(payload)},
    ]
    body: dict[str, Any] = {
        "model": model_name,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }
    headers = {"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"}

    try:
        t0 = time.perf_counter()
        resp = outbound_guard.guarded_sync_request(
            _get_shared_client(),
            "POST",
            endpoint,
            headers=headers,
            json=body,
            timeout=20.0,
        )
        # Retry without json_object/temperature only when model rejects those parameters
        if resp.status_code == 400:
            err_low = _extract_provider_error(resp, api_key.strip()).lower()
            if any(
                tok in err_low
                for tok in ("response_format", "json_object", "temperature", "unsupported")
            ):
                fallback_body = {"model": model_name, "messages": messages}
                resp = outbound_guard.guarded_sync_request(
                    _get_shared_client(),
                    "POST",
                    endpoint,
                    headers=headers,
                    json=fallback_body,
                    timeout=20.0,
                )

        if resp.status_code != 200:
            logger.warning("OpenAI API returned status %s. Falling back.", resp.status_code)
            return heuristic_cross_reference(
                payload, model_tag=f"OpenAI-Fallback (HTTP {resp.status_code})"
            )

        data = resp.json()
        choices = data.get("choices", [])
        content = choices[0].get("message", {}).get("content") if choices else None
        if not content:
            return heuristic_cross_reference(payload, model_tag="OpenAI-EmptyResponse")

        res = _parse_llm_json_response(
            content, payload, model_label=model_name
        )
        usage = data.get("usage", {}) if isinstance(data, dict) else {}
        if isinstance(usage, dict):
            p_tok = int(usage.get("prompt_tokens") or 0)
            c_tok = int(usage.get("completion_tokens") or 0)
            res.prompt_tokens = p_tok
            res.completion_tokens = c_tok
            res.estimated_cost_usd = adaptive_planner.estimate_token_cost_usd(
                model_name, p_tok, c_tok
            )
        res.latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        return res
    except Exception as exc:
        logger.error("Exception while calling OpenAI API: %s", type(exc).__name__)
        return heuristic_cross_reference(
            payload, model_tag=f"OpenAI-ExceptionFallback ({type(exc).__name__})"
        )


def _is_llm_fallback(res: AICrossReferenceResponse) -> bool:
    tag = res.llm_model_used or ""
    return (
        "Fallback" in tag
        or "EmptyResponse" in tag
        or "InvalidModel" in tag
    )


def _build_batch_user_prompt(payloads: list[AICrossReferenceRequest]) -> str:
    entries = []
    for idx, p in enumerate(payloads):
        entries.append(
            {
                "index": idx,
                "npi": p.npi or "Unknown",
                "npi_official_name": p.npi_official_name or "N/A",
                "npi_official_address": p.npi_official_address or "N/A",
                "npi_taxonomy": p.npi_taxonomy or "N/A",
                "practice_name": p.practice_name,
                "city": p.city or "N/A",
                "state": p.state or "N/A",
                "phone": p.phone or "N/A",
                "website_url": p.website_url or "N/A",
                "website_text_sample": (p.website_text_sample or "")[:650],
            }
        )
    return (
        "Cross-reference each healthcare practice below against its CMS NPPES record. "
        "Return strict JSON with a single top-level key 'results' containing one object per "
        "input item with keys: index (int), verification_confidence (0-100), "
        "match_status (VERIFIED_EXACT|VERIFIED_HIGH_CONFIDENCE|PARTIAL_DISCREPANCY|"
        "MISMATCH_ALERT), ai_reasoning (string), discrepancies (list of {field, cms_value, "
        "scraped_value, explanation}), detected_ehr_tech (list of strings), "
        "detected_patient_portal (string or null), b2b_sales_angle (string).\n\n"
        f"Practices JSON:\n{json.dumps(entries, ensure_ascii=False)}"
    )


def _parse_batch_llm_response(
    raw_json_str: str,
    payloads: list[AICrossReferenceRequest],
    *,
    model_label: str,
    prompt_tokens: int,
    completion_tokens: int,
    latency_ms: int,
) -> dict[int, AICrossReferenceResponse]:
    parsed = json.loads(_strip_json_fences(raw_json_str))
    rows = parsed.get("results") if isinstance(parsed, dict) else (
        parsed if isinstance(parsed, list) else None
    )
    if not isinstance(rows, list):
        return {}
    count = max(1, len(payloads))
    base_p, rem_p = divmod(max(0, prompt_tokens), count)
    base_c, rem_c = divmod(max(0, completion_tokens), count)
    total_cost = adaptive_planner.estimate_token_cost_usd(
        model_label, prompt_tokens, completion_tokens
    )
    per_cost = round(total_cost / count, 6)
    out: dict[int, AICrossReferenceResponse] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_idx = row.get("index")
        if raw_idx is None or isinstance(raw_idx, bool):
            continue
        try:
            idx = int(raw_idx)
        except (TypeError, ValueError):
            continue
        if idx < 0 or idx >= len(payloads) or idx in out:
            continue
        item_res = _parse_llm_json_response(
            json.dumps(row), payloads[idx], model_label=model_label
        )
        item_res.prompt_tokens = base_p + (rem_p if idx == 0 else 0)
        item_res.completion_tokens = base_c + (rem_c if idx == 0 else 0)
        item_res.estimated_cost_usd = per_cost
        item_res.latency_ms = max(1, latency_ms)
        out[idx] = item_res
    return out


def _cross_reference_batch_llm(
    payloads: list[AICrossReferenceRequest],
    *,
    provider: str,
    api_key: str,
    model_name: str,
    base_url: str,
) -> dict[int, AICrossReferenceResponse]:
    prompt_txt = _build_batch_user_prompt(payloads)
    t0 = time.perf_counter()
    try:
        if provider == "gemini":
            clean_model = (model_name or "gemini-2.5-flash").strip()
            if not re.fullmatch(r"[A-Za-z0-9._-]+", clean_model):
                return {}
            url = f"{GEMINI_API_BASE}/{clean_model}:generateContent"
            headers = {"Content-Type": "application/json", "x-goog-api-key": api_key.strip()}
            body: dict[str, Any] = {
                "system_instruction": {"parts": [{"text": _SYSTEM_INSTRUCTION}]},
                "contents": [{"parts": [{"text": prompt_txt}]}],
                "generationConfig": {"response_mime_type": "application/json", "temperature": 0.2},
            }
            resp = outbound_guard.guarded_sync_request(
                _get_shared_client(), "POST", url, headers=headers, json=body, timeout=25.0
            )
            if resp.status_code != 200:
                return {}
            data = resp.json()
            candidates = data.get("candidates", [])
            parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
            text_val = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))
            usage = data.get("usageMetadata", {}) if isinstance(data, dict) else {}
            p_tok = int(usage.get("promptTokenCount") or 0) if isinstance(usage, dict) else 0
            c_tok = (
                int(usage.get("candidatesTokenCount") or 0)
                + int(usage.get("thoughtsTokenCount") or 0)
                if isinstance(usage, dict)
                else 0
            )
            return _parse_batch_llm_response(
                text_val or "{}",
                payloads,
                model_label=clean_model,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
        endpoint = f"{base_url.rstrip('/')}/chat/completions"
        validate_outbound_url_syntax(endpoint, allow_http=False)
        headers = {"Authorization": f"Bearer {api_key.strip()}", "Content-Type": "application/json"}
        body = {
            "model": model_name,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": _SYSTEM_INSTRUCTION},
                {"role": "user", "content": prompt_txt},
            ],
        }
        resp = outbound_guard.guarded_sync_request(
            _get_shared_client(), "POST", endpoint, headers=headers, json=body, timeout=25.0
        )
        if resp.status_code != 200:
            return {}
        data = resp.json()
        choices = data.get("choices", [])
        content = choices[0].get("message", {}).get("content") if choices else None
        usage = data.get("usage", {}) if isinstance(data, dict) else {}
        p_tok = int(usage.get("prompt_tokens") or 0) if isinstance(usage, dict) else 0
        c_tok = int(usage.get("completion_tokens") or 0) if isinstance(usage, dict) else 0
        return _parse_batch_llm_response(
            content or "{}",
            payloads,
            model_label=model_name,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
    except Exception as exc:
        logger.debug("AI batch call fell back to per-lead calls (%s).", type(exc).__name__)
        return {}


def execute_ai_cross_reference(
    payload: AICrossReferenceRequest,
    settings: Settings,
    *,
    override_provider: str | None = None,
    override_api_key: str | None = None,
    override_model: str | None = None,
    cache_db_path: str | None = None,
    use_cache: bool = True,
) -> AICrossReferenceResponse:
    """Dispatch cross-referencing task using cache + task complexity routing to save tokens."""
    effective = secrets_vault.resolve_effective_secrets(settings)
    provider = (override_provider or effective.ai_provider or "auto").lower().strip()

    if provider == "heuristic":
        return heuristic_cross_reference(
            payload,
            model_tag="Rule-based check (rules only)",
        )

    compact_payload = payload
    if (
        payload.task_complexity == "routine"
        and payload.website_text_sample
        and len(payload.website_text_sample) > 650
    ):
        compact_payload = payload.model_copy(
            update={"website_text_sample": payload.website_text_sample[:650]}
        )

    is_complex = payload.task_complexity == "complex"
    gemini_target = (
        getattr(settings, "gemini_escalation_model", "gemini-2.5-pro")
        if is_complex
        else effective.gemini_model
    )
    openai_target = (
        getattr(settings, "openai_escalation_model", "gpt-4o")
        if is_complex
        else effective.openai_model
    )

    clean_override_key = (override_api_key or "").strip()
    cache_active = bool(cache_db_path and use_cache and not clean_override_key)

    def _run_gemini(key: str) -> AICrossReferenceResponse:
        chosen = override_model or gemini_target
        ckey = _build_ai_cache_key(compact_payload, provider="gemini", model=chosen)
        if cache_active:
            hit = _read_cached_ai(cache_db_path, ckey)
            if hit is not None:
                return hit.model_copy(
                    update={"prompt_tokens": 0, "completion_tokens": 0, "estimated_cost_usd": 0.0}
                )
        res = cross_reference_with_gemini(compact_payload, api_key=key, model_name=chosen)
        if (
            _is_llm_fallback(res)
            and is_complex
            and not override_model
            and effective.gemini_model
            and effective.gemini_model != chosen
        ):
            res = cross_reference_with_gemini(
                compact_payload, api_key=key, model_name=effective.gemini_model
            )
        if cache_active:
            _write_cached_ai(cache_db_path, ckey, res)
        return res

    def _run_openai(key: str) -> AICrossReferenceResponse:
        chosen = override_model or openai_target
        ckey = _build_ai_cache_key(compact_payload, provider="openai", model=chosen)
        if cache_active:
            hit = _read_cached_ai(cache_db_path, ckey)
            if hit is not None:
                return hit.model_copy(
                    update={"prompt_tokens": 0, "completion_tokens": 0, "estimated_cost_usd": 0.0}
                )
        res = cross_reference_with_openai(
            compact_payload,
            api_key=key,
            model_name=chosen,
            base_url=effective.openai_base_url,
        )
        if (
            _is_llm_fallback(res)
            and is_complex
            and not override_model
            and effective.openai_model
            and effective.openai_model != chosen
        ):
            res = cross_reference_with_openai(
                compact_payload,
                api_key=key,
                model_name=effective.openai_model,
                base_url=effective.openai_base_url,
            )
        if cache_active:
            _write_cached_ai(cache_db_path, ckey, res)
        return res

    if clean_override_key:
        resolved_provider = (
            _infer_provider_from_key(clean_override_key) if provider == "auto" else provider
        )
        if resolved_provider == "openai":
            return _run_openai(clean_override_key)
        return _run_gemini(clean_override_key)

    if provider in {"auto", "gemini"} and effective.gemini_api_key:
        res = _run_gemini(effective.gemini_api_key)
        if _is_llm_fallback(res) and provider == "auto" and effective.openai_api_key:
            return _run_openai(effective.openai_api_key)
        return res

    if provider in {"auto", "openai"} and effective.openai_api_key:
        return _run_openai(effective.openai_api_key)

    return heuristic_cross_reference(
        payload,
        model_tag="Rule-based check (no API key)",
    )


def execute_ai_cross_reference_batch(
    payloads: list[AICrossReferenceRequest],
    settings: Settings,
    *,
    override_provider: str | None = None,
    override_api_key: str | None = None,
    override_model: str | None = None,
    cache_db_path: str | None = None,
    use_cache: bool = True,
) -> list[tuple[AICrossReferenceResponse, bool]]:
    """Review multiple routine leads using AI cache + batched prompts to cut tokens & 429s."""
    if not payloads:
        return []
    effective = secrets_vault.resolve_effective_secrets(settings)
    provider = (override_provider or effective.ai_provider or "auto").lower().strip()
    clean_override_key = (override_api_key or "").strip()

    chosen_provider: str | None = None
    chosen_key: str | None = None
    chosen_model: str | None = None
    if clean_override_key:
        chosen_provider = (
            _infer_provider_from_key(clean_override_key) if provider == "auto" else provider
        )
        chosen_key = clean_override_key
        chosen_model = override_model or (
            effective.openai_model if chosen_provider == "openai" else effective.gemini_model
        )
    elif provider in {"auto", "gemini"} and effective.gemini_api_key:
        chosen_provider = "gemini"
        chosen_key = effective.gemini_api_key
        chosen_model = override_model or effective.gemini_model
    elif provider in {"auto", "openai"} and effective.openai_api_key:
        chosen_provider = "openai"
        chosen_key = effective.openai_api_key
        chosen_model = override_model or effective.openai_model

    if provider == "heuristic" or not chosen_provider or not chosen_key or not chosen_model:
        return [
            (
                execute_ai_cross_reference(
                    p,
                    settings,
                    override_provider=override_provider,
                    override_api_key=override_api_key,
                    override_model=override_model,
                    cache_db_path=cache_db_path,
                    use_cache=use_cache,
                ),
                False,
            )
            for p in payloads
        ]

    cache_active = bool(cache_db_path and use_cache and not clean_override_key)
    results: list[tuple[AICrossReferenceResponse, bool] | None] = [None] * len(payloads)
    pending: list[tuple[int, AICrossReferenceRequest, str]] = []

    for idx, p in enumerate(payloads):
        compact_p = (
            p.model_copy(update={"website_text_sample": p.website_text_sample[:650]})
            if p.website_text_sample and len(p.website_text_sample) > 650
            else p
        )
        ckey = _build_ai_cache_key(compact_p, provider=chosen_provider, model=chosen_model)
        if cache_active:
            hit = _read_cached_ai(cache_db_path, ckey)
            if hit is not None:
                results[idx] = (
                    hit.model_copy(
                        update={
                            "prompt_tokens": 0,
                            "completion_tokens": 0,
                            "estimated_cost_usd": 0.0,
                        }
                    ),
                    True,
                )
                continue
        pending.append((idx, compact_p, ckey))

    for start in range(0, len(pending), _AI_BATCH_MAX_ITEMS):
        chunk = pending[start : start + _AI_BATCH_MAX_ITEMS]
        if len(chunk) >= 2:
            batch_out = _cross_reference_batch_llm(
                [p for _, p, _ in chunk],
                provider=chosen_provider,
                api_key=chosen_key,
                model_name=chosen_model,
                base_url=effective.openai_base_url,
            )
            fallback_provider_override: str | None = override_provider
            if (
                not batch_out
                and not clean_override_key
                and provider == "auto"
                and chosen_provider == "gemini"
                and effective.openai_api_key
            ):
                fallback_provider_override = "openai"
                batch_out = _cross_reference_batch_llm(
                    [p for _, p, _ in chunk],
                    provider="openai",
                    api_key=effective.openai_api_key,
                    model_name=override_model or effective.openai_model,
                    base_url=effective.openai_base_url,
                )
            for local_i, (orig_i, p_item, ckey) in enumerate(chunk):
                res = batch_out.get(local_i)
                if res is not None:
                    if cache_active:
                        res_key = (
                            _build_ai_cache_key(
                                p_item,
                                provider=fallback_provider_override or chosen_provider,
                                model=res.llm_model_used,
                            )
                            if fallback_provider_override == "openai"
                            else ckey
                        )
                        _write_cached_ai(cache_db_path, res_key, res)
                    results[orig_i] = (res, False)
                else:
                    single = execute_ai_cross_reference(
                        p_item,
                        settings,
                        override_provider=fallback_provider_override,
                        override_api_key=override_api_key,
                        override_model=override_model,
                        cache_db_path=cache_db_path,
                        use_cache=use_cache,
                    )
                    results[orig_i] = (single, False)
        else:
            orig_i, p_item, _ckey = chunk[0]
            single = execute_ai_cross_reference(
                p_item,
                settings,
                override_provider=override_provider,
                override_api_key=override_api_key,
                override_model=override_model,
                cache_db_path=cache_db_path,
                use_cache=use_cache,
            )
            results[orig_i] = (single, False)

    return [
        r
        if r is not None
        else (heuristic_cross_reference(payloads[i]), False)
        for i, r in enumerate(results)
    ]
