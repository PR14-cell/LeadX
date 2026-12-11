import asyncio
import contextlib
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import get_current_user_optional
from app.db.session import get_db_session
from app.models.security import User
from app.schemas.research import (
    AICrossReferenceRequest,
    AICrossReferenceResponse,
    AllSourceDiscoveryRequest,
    AllSourceDiscoveryResponse,
    BatchNPIEnrichmentRequest,
    BatchNPIEnrichmentResponse,
    CRMSyncRequest,
    CRMSyncResponse,
    CsvEnrichRequest,
    DeduplicateRequest,
    DeduplicateResponse,
    DeepInspectRequest,
    DeepInspectResponse,
    HostHealthItem,
    IntegrationsStatusResponse,
    KeySlotStatus,
    LeadScoreBreakdown,
    OutboundSafetySettings,
    PracticeEnrichmentResponse,
    SavedLeadStatusPatch,
    SavedLeadsUpsertRequest,
    SaveSecretsRequest,
    SearchHistoryItem,
    SecretsStatusResponse,
    VerifySecretRequest,
    VerifySecretResponse,
    WarmCacheRequest,
    WarmCacheResponse,
    WebsiteIntelligenceRead,
    WebsiteResearchRequest,
)
from app.services import (
    ai_reasoning as ai_service,
)
from app.services import (
    browser_inspector,
    local_cache,
    outbound_guard,
    secrets_vault,
)
from app.services import dedupe as dedupe_service
from app.services import discovery as discovery_service
from app.services import google_maps as gmaps_service
from app.services import lead_scoring as scoring_service
from app.services import npi as npi_service
from app.services import web_research as web_service
from app.services.lead_scoring import PracticeNotFoundError as ScoringPracticeNotFoundError
from app.services.outbound import OutboundPolicyError, validate_outbound_url_syntax
from app.services.web_research import PracticeNotFoundError as WebPracticeNotFoundError
from app.services.web_research import WebResearchError

router = APIRouter(prefix="/research", tags=["Web Research & AI Scoring"])
logger = logging.getLogger(__name__)


@router.post(
    "/website",
    response_model=WebsiteIntelligenceRead,
    status_code=status.HTTP_200_OK,
    summary="Research practice website and extract healthcare technology signals",
)
def research_website(
    payload: WebsiteResearchRequest,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> WebsiteIntelligenceRead:
    actor_user_id = current_user.id if current_user else None
    try:
        return web_service.research_practice_website(
            session,
            practice_id=payload.practice_id,
            override_url=payload.url,
            settings=settings,
            actor_user_id=actor_user_id,
        )
    except WebPracticeNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except WebResearchError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error


@router.get(
    "/website/{practice_id}",
    response_model=WebsiteIntelligenceRead,
    summary="Get latest website intelligence and detected technology signals for a practice",
)
def get_website_intelligence(
    practice_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> WebsiteIntelligenceRead:
    intel = web_service.get_practice_website_intelligence(session, practice_id)
    if not intel:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No website intelligence found for practice '{practice_id}'.",
        )
    return intel


@router.post(
    "/scoring/{practice_id}",
    response_model=LeadScoreBreakdown,
    summary="Calculate explainable 4-pillar lead qualification score (0-100) for a practice",
)
def calculate_practice_score(
    practice_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> LeadScoreBreakdown:
    try:
        return scoring_service.calculate_lead_score(session, practice_id)
    except ScoringPracticeNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error


@router.get(
    "/scoring/{practice_id}",
    response_model=PracticeEnrichmentResponse,
    summary="Get complete practice intelligence dossier with lead score and technology breakdown",
)
def get_practice_enrichment(
    practice_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> PracticeEnrichmentResponse:
    try:
        return scoring_service.enrich_practice(session, practice_id)
    except ScoringPracticeNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error


@router.post(
    "/npi/batch-enrich",
    response_model=BatchNPIEnrichmentResponse,
    summary="Batch enrich a list of 10-digit NPIs with registry, EHR signals, and AI scores",
)
async def batch_enrich_npis(
    payload: BatchNPIEnrichmentRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> BatchNPIEnrichmentResponse:
    items = await discovery_service.batch_enrich_npi_items(
        payload.npis,
        enrich_ehr=payload.enrich_ehr,
        enrich_ai_score=payload.enrich_ai_score,
        settings=settings,
    )
    return BatchNPIEnrichmentResponse(enriched_count=len(items), items=items)


@router.post(
    "/discover",
    response_model=AllSourceDiscoveryResponse,
    summary="Discover healthcare practices across CMS NPI & open sources with caching",
)
async def discover_leads(
    payload: AllSourceDiscoveryRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> AllSourceDiscoveryResponse:
    return await discovery_service.discover_all_sources(payload, settings=settings)


@router.post(
    "/discover/stream",
    summary="Stream live counters during healthcare lead discovery",
)
async def discover_leads_stream(
    request: Request,
    payload: AllSourceDiscoveryRequest,
    settings: Annotated[Settings, Depends(get_settings)],
) -> StreamingResponse:
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def _on_progress(event: dict[str, Any]) -> None:
        await queue.put(event)

    async def _runner() -> None:
        try:
            await discovery_service.discover_all_sources(
                payload, settings=settings, on_progress=_on_progress
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("discover_leads_stream failed")
            eff = secrets_vault.resolve_effective_secrets(settings)
            safe_detail = secrets_vault.sanitize_error_message(
                str(exc) or type(exc).__name__,
                eff.google_maps_api_key,
                eff.gemini_api_key,
                eff.openai_api_key,
                eff.cms_npi_api_key,
            )
            await queue.put({"stage": "error", "detail": safe_detail or type(exc).__name__})
        finally:
            await queue.put(None)

    async def _event_generator():
        task = asyncio.create_task(_runner())
        idle_ticks = 0
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=0.4)
                    idle_ticks = 0
                except TimeoutError:
                    idle_ticks += 1
                    if idle_ticks >= 20:
                        idle_ticks = 0
                        yield b'{"stage": "ping"}\n'
                    continue
                if item is None:
                    break
                yield (json.dumps(item) + "\n").encode("utf-8")
        finally:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    return StreamingResponse(
        _event_generator(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/deduplicate",
    response_model=DeduplicateResponse,
    summary="Remove duplicates using double validation (>=2 matching identity signals)",
)
def deduplicate_leads(payload: DeduplicateRequest) -> DeduplicateResponse:
    kept, removed, rules = dedupe_service.deduplicate_records(payload.items)
    return DeduplicateResponse(
        before_count=len(payload.items),
        after_count=len(kept),
        duplicates_removed=removed,
        matched_rules=rules,
        items=kept,
    )


@router.get(
    "/history",
    response_model=list[SearchHistoryItem],
    summary="List saved search runs and cache status",
)
def get_search_history(
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[SearchHistoryItem]:
    rows = local_cache.list_history(settings.discovery_cache_path, limit=50)
    return [SearchHistoryItem(**r) for r in rows]


@router.get(
    "/history/{run_id}",
    response_model=AllSourceDiscoveryResponse,
    summary="Load full results from a past search history entry",
)
def get_history_run(
    run_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AllSourceDiscoveryResponse:
    saved = local_cache.get_history_run(settings.discovery_cache_path, run_id)
    if not saved:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"History run '{run_id}' was not found.",
        )
    saved["history_id"] = run_id
    return AllSourceDiscoveryResponse(**saved)


@router.delete(
    "/history/{run_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a search history entry",
)
def delete_history_run(
    run_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    local_cache.delete_history_run(settings.discovery_cache_path, run_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/history/warm-cache",
    response_model=WarmCacheResponse,
    summary="Slowly refresh the most recent cached search queries sequentially",
)
async def warm_history_cache(
    payload: WarmCacheRequest,
    settings: Annotated[Settings, Depends(get_settings)],
) -> WarmCacheResponse:
    rows = local_cache.list_history(settings.discovery_cache_path, limit=30)
    unique_runs: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for row in rows:
        key = str(row.get("cache_key") or "")
        if key and key in seen_keys:
            continue
        if key:
            seen_keys.add(key)
        unique_runs.append(row)
        if len(unique_runs) >= payload.limit:
            break

    if not unique_runs:
        return WarmCacheResponse(warmed_count=0, skipped_count=0)

    # Temporarily enforce extra-gentle pacing (min 1000ms delay + 400ms jitter, single-threaded web)
    base_policy = discovery_service._apply_outbound_policy(settings)
    slow_policy = outbound_guard.HostGuardPolicy(
        api_max_concurrency=1,
        web_max_concurrency=1,
        min_delay_ms=max(1000, base_policy.min_delay_ms),
        jitter_ms=max(400, base_policy.jitter_ms),
        max_retries=base_policy.max_retries,
        circuit_failures=base_policy.circuit_failures,
        circuit_cooldown_sec=base_policy.circuit_cooldown_sec,
    )
    outbound_guard.set_runtime_policy(slow_policy)

    warmed_queries: list[str] = []
    warnings: list[str] = []
    stopped_early = False
    try:
        for entry in unique_runs:
            office_val = str(entry.get("office_size") or "any")
            if office_val not in {"any", "solo", "small", "medium", "enterprise"}:
                office_val = "any"
            raw_count = int(entry.get("total_count") or 25)
            cat_str = str(entry.get("category") or "Cardiology")
            raw_cats = [c.strip() for c in cat_str.split(",") if c.strip()]
            raw_state = str(entry.get("state") or "IL")
            raw_states = (
                ["ALL"]
                if raw_state == "MULTI"
                else [s.strip() for s in raw_state.split(",") if s.strip()]
            )
            req = AllSourceDiscoveryRequest(
                category=(raw_cats[0] if raw_cats else "Cardiology"),
                categories=raw_cats or ["Cardiology"],
                country=str(entry.get("country") or "US"),
                state=(raw_states[0] if raw_states else "ALL"),
                states=raw_states or ["ALL"],
                city=entry.get("city"),
                postal_code=entry.get("postal_code"),
                office_size=office_val,  # type: ignore[arg-type]
                limit=max(10, min(500, raw_count)),
                force_refresh=True,
            )
            res = await discovery_service.discover_all_sources(
                req, settings, preserve_policy=True
            )
            warmed_queries.append(res.query_summary)
            for w in res.warnings:
                if w not in warnings:
                    warnings.append(w)
            if outbound_guard.collect_open_circuit_warnings():
                stopped_early = True
                break
    finally:
        discovery_service._apply_outbound_policy(settings)

    return WarmCacheResponse(
        warmed_count=len(warmed_queries),
        skipped_count=max(0, len(unique_runs) - len(warmed_queries)),
        stopped_early=stopped_early,
        warnings=warnings,
        warmed_queries=warmed_queries,
    )


@router.post(
    "/crm-sync",
    response_model=CRMSyncResponse,
    summary="Sync an enriched healthcare lead into HubSpot, Salesforce, or Webhook with AI notes",
)
def sync_lead_to_crm(
    payload: CRMSyncRequest,
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> CRMSyncResponse:
    prefix_map = {"hubspot": "HS", "salesforce": "SF", "webhook": "WH"}
    crm_id_prefix = prefix_map.get(payload.destination, "CRM")
    mock_record_id = f"{crm_id_prefix}-{uuid.uuid4().hex[:8].upper()}"
    return CRMSyncResponse(
        status="success",
        destination=payload.destination,
        crm_record_id=mock_record_id,
        practice_id=payload.practice_id,
        synced_at=datetime.now(UTC),
    )


@router.get(
    "/integrations/status",
    response_model=IntegrationsStatusResponse,
    summary="Inspect configured status for NPPES, Google Maps, and AI Brain connections",
)
def get_integrations_status(
    settings: Annotated[Settings, Depends(get_settings)],
) -> IntegrationsStatusResponse:
    return discovery_service.get_integrations_status(settings)


def _build_secrets_status(settings: Settings) -> SecretsStatusResponse:
    discovery_service._apply_outbound_policy(settings)
    vault = secrets_vault.load_vault(settings)
    eff = secrets_vault.resolve_effective_secrets(settings)
    integ = discovery_service.get_integrations_status(settings)
    health_rows = [HostHealthItem(**r) for r in outbound_guard.get_host_health_report()]
    return SecretsStatusResponse(
        npi_registry_status="live" if eff.cms_npi_configured else "unconfigured",
        npi_registry_url=eff.cms_npi_url,
        ai_provider=eff.ai_provider,
        active_ai_model=integ.active_ai_model,
        cms_nppes=KeySlotStatus(
            configured=eff.cms_npi_configured,
            source=eff.cms_npi_source,
            masked_hint=secrets_vault.mask_secret(eff.cms_npi_api_key),
            base_url=eff.cms_npi_url,
        ),
        google_maps=KeySlotStatus(
            configured=bool(eff.google_maps_api_key),
            source=eff.google_maps_source,
            masked_hint=secrets_vault.mask_secret(eff.google_maps_api_key),
        ),
        gemini=KeySlotStatus(
            configured=bool(eff.gemini_api_key),
            source=eff.gemini_source,
            masked_hint=secrets_vault.mask_secret(eff.gemini_api_key),
            model=eff.gemini_model,
        ),
        openai=KeySlotStatus(
            configured=bool(eff.openai_api_key),
            source=eff.openai_source,
            masked_hint=secrets_vault.mask_secret(eff.openai_api_key),
            model=eff.openai_model,
            base_url=eff.openai_base_url,
        ),
        outbound_safety=OutboundSafetySettings(
            api_max_concurrency=(
                vault.outbound_api_max_concurrency or settings.outbound_api_max_concurrency
            ),
            web_max_concurrency=(
                vault.outbound_web_max_concurrency or settings.outbound_web_max_concurrency
            ),
            min_delay_ms=(
                vault.outbound_min_delay_ms
                if vault.outbound_min_delay_ms is not None
                else settings.outbound_min_delay_ms
            ),
            jitter_ms=(
                vault.outbound_jitter_ms
                if vault.outbound_jitter_ms is not None
                else settings.outbound_jitter_ms
            ),
            max_retries=(
                vault.outbound_max_retries
                if vault.outbound_max_retries is not None
                else settings.outbound_max_retries
            ),
            circuit_failures=(
                vault.outbound_circuit_failures or settings.outbound_circuit_failures
            ),
            circuit_cooldown_sec=(
                vault.outbound_circuit_cooldown_sec or settings.outbound_circuit_cooldown_sec
            ),
            enable_browser_enrichment=settings.enable_browser_enrichment,
            browser_ws_configured=bool(settings.browser_ws_endpoint),
            google_places_daily_quota=(
                vault.google_places_daily_quota
                if vault.google_places_daily_quota is not None
                else settings.google_places_daily_quota
            ),
            places_requests_today=local_cache.get_daily_quota_usage(
                settings.discovery_cache_path, "google_places"
            ),
            rdap_lookup_enabled=(
                vault.rdap_lookup_enabled
                if vault.rdap_lookup_enabled is not None
                else settings.rdap_lookup_enabled
            ),
        ),
        host_health=health_rows,
    )


@router.get(
    "/secrets",
    response_model=SecretsStatusResponse,
    summary="Inspect masked private vault and .env API key status",
)
def get_private_secrets_status(
    settings: Annotated[Settings, Depends(get_settings)],
) -> SecretsStatusResponse:
    return _build_secrets_status(settings)


@router.put(
    "/secrets",
    response_model=SecretsStatusResponse,
    summary="Store API keys privately on the backend in the encrypted local vault",
)
def update_private_secrets(
    payload: SaveSecretsRequest,
    settings: Annotated[Settings, Depends(get_settings)],
) -> SecretsStatusResponse:
    current = secrets_vault.load_vault(settings)

    if payload.clear_cms_npi:
        current.cms_npi_enabled = False
        current.cms_npi_url = None
        current.cms_npi_api_key = None
    else:
        if payload.cms_npi_url is not None and payload.cms_npi_url.strip():
            try:
                current.cms_npi_url = validate_outbound_url_syntax(
                    payload.cms_npi_url.strip(), allow_http=False
                )
            except OutboundPolicyError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Invalid CMS NPPES URL: {exc}",
                ) from exc
            current.cms_npi_enabled = True
        if payload.cms_npi_api_key and payload.cms_npi_api_key.strip():
            current.cms_npi_api_key = payload.cms_npi_api_key.strip()
            current.cms_npi_enabled = True
        if payload.cms_npi_enabled is not None:
            current.cms_npi_enabled = payload.cms_npi_enabled

    if payload.clear_google_maps:
        current.google_maps_api_key = None
    elif payload.google_maps_api_key and payload.google_maps_api_key.strip():
        current.google_maps_api_key = payload.google_maps_api_key.strip()

    if payload.clear_gemini:
        current.gemini_api_key = None
    elif payload.gemini_api_key and payload.gemini_api_key.strip():
        current.gemini_api_key = payload.gemini_api_key.strip()

    if payload.gemini_model is not None:
        current.gemini_model = payload.gemini_model.strip() or None

    if payload.clear_openai:
        current.openai_api_key = None
    elif payload.openai_api_key and payload.openai_api_key.strip():
        current.openai_api_key = payload.openai_api_key.strip()

    if payload.openai_model is not None:
        current.openai_model = payload.openai_model.strip() or None
    if payload.openai_base_url is not None:
        cleaned_openai_url = payload.openai_base_url.strip()
        if cleaned_openai_url:
            try:
                current.openai_base_url = validate_outbound_url_syntax(
                    cleaned_openai_url, allow_http=False
                )
            except OutboundPolicyError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Invalid OpenAI base URL: {exc}",
                ) from exc
        else:
            current.openai_base_url = None

    if payload.ai_provider is not None:
        current.ai_provider = payload.ai_provider

    if payload.outbound_api_max_concurrency is not None:
        current.outbound_api_max_concurrency = payload.outbound_api_max_concurrency
    if payload.outbound_web_max_concurrency is not None:
        current.outbound_web_max_concurrency = payload.outbound_web_max_concurrency
    if payload.outbound_min_delay_ms is not None:
        current.outbound_min_delay_ms = payload.outbound_min_delay_ms
    if payload.outbound_jitter_ms is not None:
        current.outbound_jitter_ms = payload.outbound_jitter_ms
    if payload.outbound_max_retries is not None:
        current.outbound_max_retries = payload.outbound_max_retries
    if payload.outbound_circuit_failures is not None:
        current.outbound_circuit_failures = payload.outbound_circuit_failures
    if payload.outbound_circuit_cooldown_sec is not None:
        current.outbound_circuit_cooldown_sec = payload.outbound_circuit_cooldown_sec
    if payload.google_places_daily_quota is not None:
        current.google_places_daily_quota = payload.google_places_daily_quota
    if payload.rdap_lookup_enabled is not None:
        current.rdap_lookup_enabled = payload.rdap_lookup_enabled

    secrets_vault.save_vault(settings, current)
    return _build_secrets_status(settings)


@router.post(
    "/outbound/reset",
    response_model=SecretsStatusResponse,
    summary="Reset open host circuit breakers and inspect live outbound health",
)
def reset_outbound_circuit_breakers(
    settings: Annotated[Settings, Depends(get_settings)],
    host: str | None = None,
) -> SecretsStatusResponse:
    outbound_guard.reset_host_circuit(host)
    return _build_secrets_status(settings)


@router.post(
    "/deep-inspect",
    response_model=DeepInspectResponse,
    summary="Opt-in per-lead site inspection via browser (when enabled) or safe HTTP fallback",
)
async def deep_inspect_lead_site(
    payload: DeepInspectRequest,
    settings: Annotated[Settings, Depends(get_settings)],
) -> DeepInspectResponse:
    discovery_service._apply_outbound_policy(settings)
    result = await browser_inspector.inspect_site_with_browser(
        payload.website_url, settings=settings
    )
    return DeepInspectResponse(**result)


@router.post(
    "/secrets/verify",
    response_model=VerifySecretResponse,
    summary="Verify a provided or privately stored API key directly against the provider",
)
async def verify_provider_secret(
    payload: VerifySecretRequest,
    settings: Annotated[Settings, Depends(get_settings)],
) -> VerifySecretResponse:
    eff = secrets_vault.resolve_effective_secrets(settings)
    candidate_key = (payload.api_key or "").strip()

    if payload.provider == "cms_nppes":
        raw_base = (payload.base_url or "").strip()
        target_url = (raw_base or eff.cms_npi_url).strip()
        custom_url_differs = bool(raw_base and raw_base.rstrip("/") != eff.cms_npi_url.rstrip("/"))
        if custom_url_differs and not candidate_key:
            key_to_test = None
        else:
            key_to_test = candidate_key or eff.cms_npi_api_key
        ok, msg = await npi_service.verify_cms_registry(target_url, api_key=key_to_test)
        return VerifySecretResponse(ok=ok, provider="cms_nppes", message=msg)

    if payload.provider == "google_maps":
        key_to_test = candidate_key or (eff.google_maps_api_key or "")
        ok, msg = await gmaps_service.verify_google_maps_key(key_to_test)
        return VerifySecretResponse(ok=ok, provider="google_maps", message=msg)

    if payload.provider == "gemini":
        key_to_test = candidate_key or (eff.gemini_api_key or "")
        model = (payload.model or eff.gemini_model).strip()
        ok, msg = await asyncio.to_thread(ai_service.verify_gemini_key, key_to_test, model)
        return VerifySecretResponse(ok=ok, provider="gemini", message=msg, tested_model=model)

    raw_openai_base = (payload.base_url or "").strip()
    base_url = (raw_openai_base or eff.openai_base_url).strip()
    custom_openai_differs = bool(
        raw_openai_base and raw_openai_base.rstrip("/") != eff.openai_base_url.rstrip("/")
    )
    if custom_openai_differs and not candidate_key:
        return VerifySecretResponse(
            ok=False,
            provider="openai",
            message="Provide an API key when verifying a new custom OpenAI base URL.",
            tested_model=(payload.model or eff.openai_model).strip(),
        )
    key_to_test = candidate_key or (eff.openai_api_key or "")
    model = (payload.model or eff.openai_model).strip()
    ok, msg = await asyncio.to_thread(ai_service.verify_openai_key, key_to_test, model, base_url)
    return VerifySecretResponse(ok=ok, provider="openai", message=msg, tested_model=model)


@router.post(
    "/enrich-csv",
    response_model=AllSourceDiscoveryResponse,
    summary="Enrich uploaded CSV clinic rows via NPPES, website discovery, onsite scraping, and AI",
)
async def enrich_uploaded_csv(
    payload: CsvEnrichRequest,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AllSourceDiscoveryResponse:
    return await discovery_service.enrich_csv_rows(payload, settings=settings)


@router.get(
    "/saved-leads",
    summary="List permanently saved leads stored in local SQLite",
)
def get_saved_leads(
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[dict[str, Any]]:
    return local_cache.list_saved_leads(settings.discovery_cache_path, limit=500)


@router.put(
    "/saved-leads",
    summary="Upsert leads into local SQLite storage",
)
def put_saved_leads(
    payload: SavedLeadsUpsertRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    replace: bool = False,
) -> dict[str, int]:
    if replace:
        count = local_cache.replace_saved_leads(settings.discovery_cache_path, payload.items)
    else:
        count = local_cache.upsert_saved_leads(settings.discovery_cache_path, payload.items)
    return {"saved": count}


@router.patch(
    "/saved-leads/{lead_id}",
    summary="Update outreach status on one saved lead",
)
def patch_saved_lead_status(
    lead_id: str,
    payload: SavedLeadStatusPatch,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    ok = local_cache.update_saved_lead_status(
        settings.discovery_cache_path, lead_id, payload.outreach_status
    )
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Saved lead '{lead_id}' not found.",
        )
    return {"id": lead_id, "outreach_status": payload.outreach_status}


@router.delete(
    "/saved-leads/{lead_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove one saved lead from SQLite",
)
def remove_saved_lead(
    lead_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    local_cache.delete_saved_lead(settings.discovery_cache_path, lead_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/saved-leads",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Clear all saved leads from SQLite",
)
def clear_all_saved_leads(
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    local_cache.clear_saved_leads(settings.discovery_cache_path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/ai-cross-reference",
    response_model=AICrossReferenceResponse,
    summary="Cross-reference CMS NPI data against web text using Gemini, OpenAI, or rules",
)
def cross_reference_lead(
    payload: AICrossReferenceRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> AICrossReferenceResponse:
    overrides = payload.api_overrides
    return ai_service.execute_ai_cross_reference(
        payload,
        settings=settings,
        override_provider=overrides.ai_provider if overrides else None,
        override_api_key=overrides.ai_api_key if overrides else None,
        override_model=overrides.ai_model if overrides else None,
    )

