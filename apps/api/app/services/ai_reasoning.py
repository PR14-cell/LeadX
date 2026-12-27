import json
import logging
import re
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
from app.services import adaptive_planner, outbound_guard, secrets_vault
from app.services.outbound import OutboundPolicyError, validate_outbound_url_syntax

logger = logging.getLogger(__name__)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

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
        with httpx.Client(timeout=12.0) as client:
            resp = outbound_guard.guarded_sync_request(
                client, "POST", url, headers=headers, json=body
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
        with httpx.Client(timeout=12.0) as client:
            resp = outbound_guard.guarded_sync_request(
                client, "POST", endpoint, headers=headers, json=body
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
        with httpx.Client(timeout=20.0) as client:
            resp = outbound_guard.guarded_sync_request(
                client, "POST", url, headers=headers, json=request_body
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
        with httpx.Client(timeout=20.0) as client:
            resp = outbound_guard.guarded_sync_request(
                client, "POST", endpoint, headers=headers, json=body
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
                        client, "POST", endpoint, headers=headers, json=fallback_body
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


def execute_ai_cross_reference(
    payload: AICrossReferenceRequest,
    settings: Settings,
    *,
    override_provider: str | None = None,
    override_api_key: str | None = None,
    override_model: str | None = None,
) -> AICrossReferenceResponse:
    """Dispatch cross-referencing task using task complexity routing to save tokens."""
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

    def _run_gemini(key: str) -> AICrossReferenceResponse:
        chosen = override_model or gemini_target
        res = cross_reference_with_gemini(compact_payload, api_key=key, model_name=chosen)
        if (
            _is_llm_fallback(res)
            and is_complex
            and not override_model
            and effective.gemini_model
            and effective.gemini_model != chosen
        ):
            return cross_reference_with_gemini(
                compact_payload, api_key=key, model_name=effective.gemini_model
            )
        return res

    def _run_openai(key: str) -> AICrossReferenceResponse:
        chosen = override_model or openai_target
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
            return cross_reference_with_openai(
                compact_payload,
                api_key=key,
                model_name=effective.openai_model,
                base_url=effective.openai_base_url,
            )
        return res

    clean_override_key = (override_api_key or "").strip()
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
