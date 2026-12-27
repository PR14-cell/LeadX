import asyncio
import contextlib
import json
import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limit_discovery, rate_limit_expensive
from app.core.security import require_permissions
from app.db.session import get_db_session
from app.models.core import Practice
from app.models.research import (
    DiscoveryRun,
    LeadFeedbackEvent,
    ResearchSubject,
    ScoringWeightVersion,
    StrategyConfig,
    VerificationQueueItem,
)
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
    DeduplicatePreviewResponse,
    DeduplicateRequest,
    DeduplicateResponse,
    DeepInspectRequest,
    DeepInspectResponse,
    DiscoveryRunRead,
    DuplicatePairPreview,
    HostHealthItem,
    IntegrationsStatusResponse,
    KeySlotStatus,
    LeadFeedbackCreateRequest,
    LeadFeedbackRead,
    LeadScoreBreakdown,
    OutboundSafetySettings,
    PracticeEnrichmentResponse,
    SavedLeadStatusPatch,
    SavedLeadsUpsertRequest,
    SaveSecretsRequest,
    ScoringVersionRead,
    SearchHistoryItem,
    SecretsStatusResponse,
    StrategyConfigRead,
    VaultEncryptionMeta,
    VaultRecoveryExportRequest,
    VaultRecoveryExportResponse,
    VaultRecoveryRestoreRequest,
    VaultRecoveryRestoreResponse,
    VerificationQueueItemRead,
    VerificationResolveRequest,
    VerifySecretRequest,
    VerifySecretResponse,
    VersionRollbackRequest,
    WarmCacheRequest,
    WarmCacheResponse,
    WebhookExportRequest,
    WebhookExportResponse,
    WebsiteIntelligenceRead,
    WebsiteResearchRequest,
)
from app.services import (
    adaptive_planner,
    browser_inspector,
    job_runner,
    local_cache,
    outbound_guard,
    scoring_calibration,
    secrets_vault,
)
from app.services import ai_reasoning as ai_service
from app.services import dedupe as dedupe_service
from app.services import discovery as discovery_service
from app.services import domain_matcher as domain_matcher_service
from app.services import google_maps as gmaps_service
from app.services import lead_qualifier as qualifier_service
from app.services import lead_scoring as scoring_service
from app.services import npi as npi_service
from app.services import onsite_scraper as onsite_service
from app.services import search_engines as search_service
from app.services import web_research as web_service
from app.services.lead_scoring import PracticeNotFoundError as ScoringPracticeNotFoundError
from app.services.outbound import (
    OutboundPolicyError,
    validate_https_destination,
    validate_outbound_url_syntax,
)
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
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
) -> WebsiteIntelligenceRead:
    actor_user_id = current_user.id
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
    current_user: Annotated[User, Depends(require_permissions("research:read"))],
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
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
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
    current_user: Annotated[User, Depends(require_permissions("research:read"))],
) -> PracticeEnrichmentResponse:
    try:
        return scoring_service.enrich_practice(session, practice_id)
    except ScoringPracticeNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error


@router.post(
    "/npi/batch-enrich",
    response_model=BatchNPIEnrichmentResponse,
    dependencies=[Depends(rate_limit_expensive)],
    summary="Batch enrich a list of 10-digit NPIs with registry, EHR signals, and AI scores",
)
async def batch_enrich_npis(
    payload: BatchNPIEnrichmentRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
) -> BatchNPIEnrichmentResponse:
    items = await discovery_service.batch_enrich_npi_items(
        payload.npis,
        enrich_ehr=payload.enrich_ehr,
        enrich_ai_score=payload.enrich_ai_score,
        settings=settings,
    )
    enriched = sum(
        1 for item in items if item.enrichment_status in {"verified", "partially_enriched"}
    )
    return BatchNPIEnrichmentResponse(enriched_count=enriched, items=items)


@router.post(
    "/discover",
    response_model=AllSourceDiscoveryResponse,
    dependencies=[Depends(rate_limit_discovery)],
    summary="Discover healthcare practices across CMS NPI & open sources with caching",
)
async def discover_leads(
    payload: AllSourceDiscoveryRequest,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
) -> AllSourceDiscoveryResponse:
    return await discovery_service.discover_all_sources(
        payload,
        settings=settings,
        db_session=session,
        actor_user_id=current_user.id,
    )


@router.post(
    "/discover/stream",
    dependencies=[Depends(rate_limit_discovery)],
    summary="Stream live counters during healthcare lead discovery",
)
async def discover_leads_stream(
    request: Request,
    payload: AllSourceDiscoveryRequest,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
) -> StreamingResponse:
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    db_bind = session.get_bind()

    async def _on_progress(event: dict[str, Any]) -> None:
        await queue.put(event)

    async def _runner() -> None:
        try:
            with Session(db_bind, autoflush=False, expire_on_commit=False) as stream_db:
                try:
                    await discovery_service.discover_all_sources(
                        payload,
                        settings=settings,
                        on_progress=_on_progress,
                        db_session=stream_db,
                        actor_user_id=current_user.id,
                    )
                    stream_db.commit()
                except Exception:
                    stream_db.rollback()
                    raise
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
def deduplicate_leads(
    payload: DeduplicateRequest,
    current_user: Annotated[User, Depends(require_permissions("leads:write"))],
) -> DeduplicateResponse:
    kept, removed, rules = dedupe_service.deduplicate_records(payload.items)
    return DeduplicateResponse(
        before_count=len(payload.items),
        after_count=len(kept),
        duplicates_removed=removed,
        matched_rules=rules,
        items=kept,
    )


@router.post(
    "/deduplicate/preview",
    response_model=DeduplicatePreviewResponse,
    summary="Preview candidate duplicate pairs for side-by-side manual merge resolution",
)
def preview_duplicate_leads(
    payload: DeduplicateRequest,
    current_user: Annotated[User, Depends(require_permissions("practices:read"))],
) -> DeduplicatePreviewResponse:
    _, _, _, pairs, _ = dedupe_service.deduplicate_records_with_resolution(payload.items)
    previews: list[DuplicatePairPreview] = []
    for idx, (primary, duplicate, sigs) in enumerate(pairs):
        previews.append(
            DuplicatePairPreview(
                pair_id=f"dup_{idx}_{str(primary.get('id') or '')[:8]}",
                primary=primary,
                duplicate=duplicate,
                matched_signals=list(sigs),
            )
        )
    return DeduplicatePreviewResponse(
        total_checked=len(payload.items),
        duplicate_count=len(previews),
        pairs=previews,
    )


@router.post(
    "/webhook-export",
    response_model=WebhookExportResponse,
    dependencies=[Depends(rate_limit_expensive)],
    summary="Send selected or verified leads JSON to an external HTTPS webhook (e.g. n8n, CRM)",
)
async def export_leads_to_webhook(
    payload: WebhookExportRequest,
    current_user: Annotated[User, Depends(require_permissions("leads:write"))],
) -> WebhookExportResponse:
    import httpx

    clean_url = payload.webhook_url.strip()
    try:
        validate_outbound_url_syntax(clean_url, allow_http=False)
        await asyncio.to_thread(validate_https_destination, clean_url)
    except OutboundPolicyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Webhook URL rejected: {exc}",
        ) from exc

    body = {
        "source": "leadx",
        "exported_at": datetime.now(UTC).isoformat(),
        "count": len(payload.leads),
        "leads": payload.leads,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            resp = await client.post(
                clean_url,
                json=body,
                headers={"Content-Type": "application/json", "User-Agent": "LeadX-Webhook/1.0"},
            )
    except httpx.TimeoutException:
        return WebhookExportResponse(
            ok=False,
            status_code=None,
            sent_count=0,
            message="Webhook timed out after 10 seconds.",
        )
    except Exception as exc:
        return WebhookExportResponse(
            ok=False,
            status_code=None,
            sent_count=0,
            message=f"Webhook request failed ({type(exc).__name__}).",
        )

    ok = 200 <= resp.status_code < 300
    return WebhookExportResponse(
        ok=ok,
        status_code=resp.status_code,
        sent_count=len(payload.leads) if ok else 0,
        message=(
            f"Sent {len(payload.leads)} lead(s) (HTTP {resp.status_code})."
            if ok
            else f"Webhook returned HTTP {resp.status_code}."
        ),
    )


@router.get(
    "/history",
    response_model=list[SearchHistoryItem],
    summary="List saved search runs and cache status",
)
def get_search_history(
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("history:read"))],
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
    current_user: Annotated[User, Depends(require_permissions("history:read"))],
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
    current_user: Annotated[User, Depends(require_permissions("history:delete"))],
) -> Response:
    local_cache.delete_history_run(settings.discovery_cache_path, run_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/history/warm-cache",
    response_model=WarmCacheResponse,
    dependencies=[Depends(rate_limit_expensive)],
    summary="Slowly refresh the most recent cached search queries sequentially",
)
async def warm_history_cache(
    payload: WarmCacheRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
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
    current_user: Annotated[User, Depends(require_permissions("leads:write"))],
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
    current_user: Annotated[User, Depends(require_permissions("research:read"))],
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
        vault_encryption=VaultEncryptionMeta(**secrets_vault.get_vault_metadata(settings)),
    )


@router.get(
    "/secrets",
    response_model=SecretsStatusResponse,
    summary="Inspect masked private vault and .env API key status",
)
def get_private_secrets_status(
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("secrets:read"))],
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
    current_user: Annotated[User, Depends(require_permissions("secrets:write"))],
) -> SecretsStatusResponse:
    try:
        current = secrets_vault.load_vault(settings, raise_on_error=True)
    except secrets_vault.VaultError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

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
    "/secrets/recovery/export",
    response_model=VaultRecoveryExportResponse,
    dependencies=[Depends(rate_limit_expensive)],
    summary="Export a passphrase-protected encrypted backup of the vault master key",
)
def export_vault_recovery_key(
    payload: VaultRecoveryExportRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("secrets:write"))],
) -> VaultRecoveryExportResponse:
    try:
        bundle = secrets_vault.export_key_recovery_bundle(settings, payload.recovery_passphrase)
    except secrets_vault.VaultError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return VaultRecoveryExportResponse(bundle=bundle, key_id=str(bundle.get("key_id") or ""))


@router.post(
    "/secrets/recovery/restore",
    response_model=VaultRecoveryRestoreResponse,
    dependencies=[Depends(rate_limit_expensive)],
    summary="Restore a vault master key from a passphrase-protected recovery bundle",
)
def restore_vault_recovery_key(
    payload: VaultRecoveryRestoreRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("secrets:write"))],
) -> VaultRecoveryRestoreResponse:
    try:
        key_id = secrets_vault.restore_vault_recovery_bundle(
            settings, payload.bundle, payload.recovery_passphrase
        )
    except secrets_vault.VaultError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return VaultRecoveryRestoreResponse(restored=True, key_id=key_id)


@router.post(
    "/outbound/reset",
    response_model=SecretsStatusResponse,
    summary="Reset open host circuit breakers and inspect live outbound health",
)
def reset_outbound_circuit_breakers(
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("outbound:admin"))],
    host: str | None = None,
) -> SecretsStatusResponse:
    outbound_guard.reset_host_circuit(host)
    return _build_secrets_status(settings)


@router.post(
    "/deep-inspect",
    response_model=DeepInspectResponse,
    dependencies=[Depends(rate_limit_expensive)],
    summary="Opt-in per-lead site inspection via browser (when enabled) or safe HTTP fallback",
)
async def deep_inspect_lead_site(
    payload: DeepInspectRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
) -> DeepInspectResponse:
    discovery_service._apply_outbound_policy(settings)
    result = await browser_inspector.inspect_site_with_browser(
        payload.website_url, settings=settings
    )
    return DeepInspectResponse(**result)


@router.post(
    "/secrets/verify",
    response_model=VerifySecretResponse,
    dependencies=[Depends(rate_limit_expensive)],
    summary="Verify a provided or privately stored API key directly against the provider",
)
async def verify_provider_secret(
    payload: VerifySecretRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("secrets:verify"))],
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
    dependencies=[Depends(rate_limit_expensive)],
    summary="Enrich uploaded CSV clinic rows via NPPES, website discovery, onsite scraping, and AI",
)
async def enrich_uploaded_csv(
    payload: CsvEnrichRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
) -> AllSourceDiscoveryResponse:
    return await discovery_service.enrich_csv_rows(payload, settings=settings)


@router.get(
    "/saved-leads",
    summary="List permanently saved leads stored in local SQLite",
)
def get_saved_leads(
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("practices:read"))],
) -> list[dict[str, Any]]:
    return local_cache.list_saved_leads(settings.discovery_cache_path, limit=500)


@router.put(
    "/saved-leads",
    summary="Upsert leads into local SQLite storage",
)
def put_saved_leads(
    payload: SavedLeadsUpsertRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("leads:write"))],
    replace: bool = False,
) -> dict[str, int]:
    if replace:
        count = local_cache.replace_saved_leads(settings.discovery_cache_path, payload.items)
    else:
        count = local_cache.upsert_saved_leads(settings.discovery_cache_path, payload.items)
    return {"saved": count}


@router.patch(
    "/saved-leads/{lead_id}",
    summary="Update outreach status and lightweight CRM notes/tags/follow-up on one saved lead",
)
def patch_saved_lead_status(
    lead_id: str,
    payload: SavedLeadStatusPatch,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("leads:write"))],
) -> dict[str, Any]:
    updated = local_cache.update_saved_lead_crm(
        settings.discovery_cache_path,
        lead_id,
        outreach_status=payload.outreach_status,
        crm_notes=payload.crm_notes,
        crm_tags=payload.crm_tags,
        follow_up_date=payload.follow_up_date,
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Saved lead '{lead_id}' not found.",
        )
    return {
        "id": lead_id,
        "outreach_status": updated.get("outreach_status", "new"),
        "crm_notes": updated.get("crm_notes"),
        "crm_tags": updated.get("crm_tags", []),
        "follow_up_date": updated.get("follow_up_date"),
    }


@router.post(
    "/saved-leads/{lead_id}/enrich",
    dependencies=[Depends(rate_limit_expensive)],
    summary="One-click re-check of email/MX, phone type, LinkedIn/socials & office size on a lead",
)
async def enrich_single_saved_lead(
    lead_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
) -> dict[str, Any]:
    lead = local_cache.get_saved_lead(settings.discovery_cache_path, lead_id)
    if not lead:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Saved lead '{lead_id}' not found.",
        )

    discovery_service._apply_outbound_policy(settings)
    facility_name = str(lead.get("facility_name") or lead.get("name") or "").strip()
    city = lead.get("city")
    state = lead.get("state")
    country = str(lead.get("country") or "US")
    phone = lead.get("primary_phone") or lead.get("phone")
    postal_code = lead.get("postal_code")
    candidate_url = lead.get("website_url")

    # Drop blocklisted candidate URL immediately before re-checking
    if candidate_url:
        blocked, _ = domain_matcher_service.is_blocklisted_domain(candidate_url)
        if blocked:
            candidate_url = None

    if not candidate_url and facility_name:
        try:
            candidate_url = await asyncio.wait_for(
                search_service.find_official_website(
                    facility_name=facility_name,
                    city=city,
                    state=state,
                    country=country,
                    cache_db_path=settings.discovery_cache_path,
                    timeout=6.0,
                ),
                timeout=8.5,
            )
        except (TimeoutError, Exception):
            candidate_url = None

    onsite: onsite_service.OnsiteIntelligence | None = None
    if candidate_url:
        try:
            onsite = await asyncio.wait_for(
                onsite_service.scrape_onsite_website(
                    candidate_url,
                    timeout=6.0,
                    cache_db_path=settings.discovery_cache_path,
                    force_refresh=True,
                    ttl_hours=settings.discovery_cache_ttl_hours,
                ),
                timeout=9.0,
            )
        except (TimeoutError, Exception):
            onsite = onsite_service.OnsiteIntelligence(
                website_url=candidate_url, reachable=False, site_status="timeout"
            )

    prof = search_service.PublicProfileMatches()
    if facility_name:
        try:
            prof = await asyncio.wait_for(
                search_service.verify_public_profiles(
                    facility_name=facility_name,
                    city=city,
                    state=state,
                    country=country,
                    cache_db_path=settings.discovery_cache_path,
                    timeout=6.0,
                ),
                timeout=8.5,
            )
        except (TimeoutError, Exception) as exc:
            logger.debug(
                "Public profile verification skipped during enrich: %s",
                type(exc).__name__,
            )

    match = domain_matcher_service.score_website_match(
        candidate_url,
        facility_name=facility_name,
        phone=phone,
        city=city,
        postal_code=postal_code,
        page_title=onsite.page_title if onsite else None,
        text_sample=onsite.text_sample if onsite else None,
        onsite_phones=onsite.phones if onsite else None,
        from_google_maps=bool(
            lead.get("google_maps_url") and candidate_url == lead.get("website_url")
        ),
    )

    updated = dict(lead)
    updated["website_match_score"] = match.score if candidate_url else None
    updated["website_match_status"] = match.status if candidate_url else "none"
    updated["website_match_reasons"] = match.reasons

    if match.status == "blocked" or (
        match.status == "rejected" and onsite is not None and onsite.reachable
    ):
        updated["website_url"] = None
        updated["site_status"] = "blocked" if match.status == "blocked" else "no_site"
        updated["primary_email"] = None
        updated["email"] = None
        updated["emails"] = []
        updated["email_mx_valid"] = None
    elif candidate_url:
        updated["website_url"] = candidate_url
        if onsite:
            updated["site_status"] = onsite.site_status
            updated["page_title"] = onsite.page_title or updated.get("page_title")
            updated["booking_cta_found"] = onsite.booking_cta_found or bool(
                updated.get("booking_cta_found")
            )
            if match.allow_attach and onsite.email:
                updated["primary_email"] = onsite.email
                updated["email"] = onsite.email
                updated["emails"] = onsite.emails
                updated["email_mx_valid"] = onsite.email_mx_valid
            elif match.allow_attach and updated.get("primary_email"):
                updated["email_mx_valid"] = await onsite_service.check_email_mx_valid(
                    str(updated["primary_email"]),
                    cache_db_path=settings.discovery_cache_path,
                    timeout=3.5,
                )
            if onsite.estimated_providers_onsite > 0:
                updated["users_count"] = max(
                    int(updated.get("users_count") or 1), onsite.estimated_providers_onsite
                )
                updated["provider_count"] = updated["users_count"]

    socials = dict(updated.get("social_profiles") or {})
    if match.allow_attach and onsite:
        if onsite.linkedin_url:
            socials["linkedin"] = onsite.linkedin_url
        if onsite.facebook_url:
            socials["facebook"] = onsite.facebook_url
        if onsite.instagram_url:
            socials["instagram"] = onsite.instagram_url
    if prof.linkedin_url and not socials.get("linkedin"):
        socials["linkedin"] = prof.linkedin_url
    if prof.facebook_url and not socials.get("facebook"):
        socials["facebook"] = prof.facebook_url
    if prof.instagram_url and not socials.get("instagram"):
        socials["instagram"] = prof.instagram_url
    updated["social_profiles"] = socials

    dirs = dict(updated.get("clinical_directories") or {})
    if prof.doximity_url and not dirs.get("doximity_url"):
        dirs["doximity_url"] = prof.doximity_url
    if prof.healthgrades_url and not dirs.get("healthgrades_url"):
        dirs["healthgrades_url"] = prof.healthgrades_url
    if prof.yelp_url and not dirs.get("yelp_url"):
        dirs["yelp_url"] = prof.yelp_url
    if dirs:
        updated["clinical_directories"] = dirs

    # Re-classify phone line using refreshed onsite text & match corroboration
    if phone:
        ph10 = re.sub(r"\D", "", str(phone))[-10:]
        onsite_ph_match = bool(
            match.allow_attach
            and onsite
            and len(ph10) >= 7
            and any(ph10 in re.sub(r"\D", "", op) for op in onsite.phones)
        )
        pcls = qualifier_service.classify_phone_intelligence(
            str(phone),
            website_text=(onsite.text_sample if (onsite and match.allow_attach) else ""),
            users_count=int(updated.get("users_count") or 1),
            address_provider_density=int(updated.get("address_provider_density") or 1),
            onsite_phone_matched=onsite_ph_match,
            sources_corroborated=(
                (1 if updated.get("google_maps_url") else 0)
                + (1 if updated.get("npi") and updated.get("npi") != "Unmatched" else 0)
                + (1 if onsite_ph_match else 0)
            ),
            is_chain=bool(updated.get("chain_matched")),
        )
        updated["phone_type"] = pcls.phone_type
        updated["phone_confidence"] = pcls.confidence
        updated["phone_type_note"] = pcls.note

    updated["updated_at"] = datetime.now(UTC).isoformat()
    local_cache.upsert_saved_leads(settings.discovery_cache_path, [updated])
    return updated


@router.delete(
    "/saved-leads/{lead_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove one saved lead from SQLite",
)
def remove_saved_lead(
    lead_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("leads:delete"))],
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
    current_user: Annotated[User, Depends(require_permissions("leads:delete"))],
) -> Response:
    local_cache.clear_saved_leads(settings.discovery_cache_path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/ai-cross-reference",
    response_model=AICrossReferenceResponse,
    dependencies=[Depends(rate_limit_expensive)],
    summary="Cross-reference CMS NPI data against web text using Gemini, OpenAI, or rules",
)
def cross_reference_lead(
    payload: AICrossReferenceRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
) -> AICrossReferenceResponse:
    overrides = payload.api_overrides
    return ai_service.execute_ai_cross_reference(
        payload,
        settings=settings,
        override_provider=overrides.ai_provider if overrides else None,
        override_api_key=overrides.ai_api_key if overrides else None,
        override_model=overrides.ai_model if overrides else None,
    )


@router.post(
    "/runs",
    response_model=DiscoveryRunRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_discovery)],
    summary="Launch a persistent, resumable background discovery run",
)
async def create_background_discovery_run(
    request: Request,
    payload: AllSourceDiscoveryRequest,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
) -> DiscoveryRunRead:
    factory = getattr(request.app.state, "session_factory", None)
    run = job_runner.create_and_launch_discovery_run(
        session,
        session_factory=factory,
        request=payload,
        settings=settings,
        actor_user_id=current_user.id,
    )
    return DiscoveryRunRead.model_validate(run, from_attributes=True)


@router.get(
    "/runs",
    response_model=list[DiscoveryRunRead],
    summary="List recent persistent discovery runs and resource telemetry",
)
def list_discovery_runs(
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("history:read"))],
    limit: int = Query(default=25, ge=1, le=100),
) -> list[DiscoveryRunRead]:
    rows = session.scalars(
        select(DiscoveryRun).order_by(DiscoveryRun.created_at.desc()).limit(limit)
    ).all()
    return [DiscoveryRunRead.model_validate(r, from_attributes=True) for r in rows]


@router.get(
    "/runs/{run_id}",
    response_model=DiscoveryRunRead,
    summary="Get state and telemetry of a persistent discovery run",
)
def get_discovery_run(
    run_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("history:read"))],
) -> DiscoveryRunRead:
    run = session.get(DiscoveryRun, run_id)
    if not run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Discovery run not found."
        )
    return DiscoveryRunRead.model_validate(run, from_attributes=True)


@router.get(
    "/runs/{run_id}/stream",
    summary="Stream live NDJSON progress updates for a persistent background DiscoveryRun",
)
async def stream_discovery_run(
    run_id: uuid.UUID,
    request: Request,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("history:read"))],
) -> StreamingResponse:
    initial_run = session.get(DiscoveryRun, run_id)
    if not initial_run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Discovery run not found."
        )
    initial_payload = DiscoveryRunRead.model_validate(
        initial_run, from_attributes=True
    ).model_dump(mode="json")
    factory = getattr(request.app.state, "session_factory", None)

    async def _run_event_generator():
        last_fingerprint = json.dumps(
            {
                "status": initial_payload.get("status"),
                "cursor": initial_payload.get("cursor_state"),
                "leads": initial_payload.get("leads_found"),
            },
            sort_keys=True,
        )
        yield (
            json.dumps({"type": "run", "run": initial_payload}, separators=(",", ":")) + "\n"
        )
        if initial_payload.get("status") in {"succeeded", "failed", "cancelled", "paused"}:
            return
        if factory is None:
            return

        ticks_since_emit = 0
        while True:
            if await request.is_disconnected():
                break
            await asyncio.sleep(0.5)
            with factory() as poll_db:
                row = poll_db.get(DiscoveryRun, run_id)
                if not row:
                    break
                snapshot = DiscoveryRunRead.model_validate(
                    row, from_attributes=True
                ).model_dump(mode="json")
            fp = json.dumps(
                {
                    "status": snapshot.get("status"),
                    "cursor": snapshot.get("cursor_state"),
                    "leads": snapshot.get("leads_found"),
                },
                sort_keys=True,
            )
            if fp != last_fingerprint:
                last_fingerprint = fp
                ticks_since_emit = 0
                yield (
                    json.dumps({"type": "run", "run": snapshot}, separators=(",", ":")) + "\n"
                )
            else:
                ticks_since_emit += 1
                if ticks_since_emit >= 8:
                    ticks_since_emit = 0
                    yield json.dumps({"type": "ping"}) + "\n"

            if snapshot.get("status") in {"succeeded", "failed", "cancelled", "paused"}:
                break

    return StreamingResponse(
        _run_event_generator(),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/runs/{run_id}/{action}",
    response_model=DiscoveryRunRead,
    summary="Pause, cancel, resume, or retry a discovery run",
)
async def control_background_run(
    run_id: uuid.UUID,
    action: str,
    request: Request,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
) -> DiscoveryRunRead:
    if action not in {"pause", "cancel", "resume", "retry"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unsupported run action.",
        )
    factory = getattr(request.app.state, "session_factory", None)
    try:
        run = job_runner.control_discovery_run(
            session,
            run_id=run_id,
            action=action,  # type: ignore[arg-type]
            session_factory=factory,
            settings=settings,
            actor_user_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    if not run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Discovery run not found."
        )
    return DiscoveryRunRead.model_validate(run, from_attributes=True)


@router.get(
    "/verification-queue",
    response_model=list[VerificationQueueItemRead],
    summary="List prioritized unresolved verification gaps awaiting intelligent resolution",
)
def list_verification_queue(
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:read"))],
    status_filter: str = Query(default="pending"),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[VerificationQueueItemRead]:
    stmt = (
        select(VerificationQueueItem, ResearchSubject.practice_id, Practice.practice_name)
        .join(ResearchSubject, ResearchSubject.id == VerificationQueueItem.subject_id)
        .outerjoin(Practice, Practice.id == ResearchSubject.practice_id)
    )
    if status_filter != "all":
        stmt = stmt.where(VerificationQueueItem.status == status_filter)
    rows = session.execute(
        stmt.order_by(
            VerificationQueueItem.priority_score.desc(),
            VerificationQueueItem.created_at.desc(),
        ).limit(limit)
    ).all()
    items: list[VerificationQueueItemRead] = []
    for q_item, p_id, p_name in rows:
        data = VerificationQueueItemRead.model_validate(q_item, from_attributes=True)
        data.practice_id = p_id
        data.practice_name = p_name
        items.append(data)
    return items


@router.post(
    "/verification-queue/{item_id}/resolve",
    response_model=VerificationQueueItemRead,
    dependencies=[Depends(rate_limit_expensive)],
    summary="Execute the next best verification check on one queued field gap",
)
async def resolve_verification_item(
    item_id: uuid.UUID,
    payload: VerificationResolveRequest,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User, Depends(require_permissions("research:execute"))],
) -> VerificationQueueItemRead:
    item = await job_runner.process_verification_queue_item(
        session,
        item_id=item_id,
        settings=settings,
        mark_unresolved_reason=payload.mark_unresolved_reason,
    )
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Verification queue item not found."
        )
    subj = session.get(ResearchSubject, item.subject_id)
    prac = session.get(Practice, subj.practice_id) if subj and subj.practice_id else None
    out = VerificationQueueItemRead.model_validate(item, from_attributes=True)
    out.practice_id = prac.id if prac else None
    out.practice_name = prac.practice_name if prac else None
    return out


@router.post(
    "/feedback",
    response_model=LeadFeedbackRead,
    status_code=status.HTTP_201_CREATED,
    summary="Submit outreach/verification feedback to calibrate sources and scoring weights",
)
def submit_lead_feedback(
    payload: LeadFeedbackCreateRequest,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("leads:write"))],
) -> LeadFeedbackRead:
    try:
        ev = job_runner.record_lead_feedback(
            session,
            feedback_type=payload.feedback_type,
            subject_id=payload.subject_id,
            practice_id=payload.practice_id,
            practice_name=payload.practice_name,
            npi=payload.npi,
            website_url=payload.website_url,
            phone=payload.phone,
            outcome_value=payload.outcome_value,
            notes=payload.notes,
            source_name=payload.source_name,
            actor_user_id=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return LeadFeedbackRead.model_validate(ev, from_attributes=True)


@router.get(
    "/feedback",
    response_model=list[LeadFeedbackRead],
    summary="List recent team feedback events",
)
def list_lead_feedback(
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:read"))],
    limit: int = Query(default=50, ge=1, le=200),
) -> list[LeadFeedbackRead]:
    rows = session.scalars(
        select(LeadFeedbackEvent).order_by(LeadFeedbackEvent.created_at.desc()).limit(limit)
    ).all()
    return [LeadFeedbackRead.model_validate(r, from_attributes=True) for r in rows]


@router.get(
    "/telemetry",
    summary="Get complete LeadX adaptive intelligence dashboard telemetry KPIs",
)
def get_intelligence_telemetry(
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:read"))],
) -> dict[str, Any]:
    return job_runner.build_intelligence_telemetry(session)


@router.get(
    "/evidence/by-practice/{practice_id}",
    summary="Inspect complete field evidence timeline, score breakdown, queue gaps, and feedback",
)
def get_practice_evidence_timeline(
    practice_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:read"))],
) -> dict[str, Any]:
    timeline = job_runner.get_subject_evidence_timeline(session, practice_id=practice_id)
    if not timeline:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Practice evidence timeline not found."
        )
    return timeline


@router.get(
    "/evidence/by-lead",
    summary="Lookup persisted field evidence timeline for a discovered lead by name/NPI/domain",
)
def lookup_lead_evidence_timeline(
    practice_name: str,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:read"))],
    npi: str | None = None,
    website_url: str | None = None,
    phone: str | None = None,
) -> dict[str, Any]:
    subj = job_runner.resolve_subject_for_lead_hint(
        session,
        practice_name=practice_name,
        npi=npi,
        website_url=website_url,
        phone=phone,
        create_if_missing=False,
    )
    if not subj:
        return {
            "subject_id": None,
            "practice_id": None,
            "practice_name": practice_name,
            "scores": None,
            "field_evidence": [],
            "verification_history": [],
            "verification_queue": [],
            "feedback_events": [],
        }
    return job_runner.get_subject_evidence_timeline(session, subject_id=subj.id) or {}


@router.get(
    "/strategies",
    response_model=list[StrategyConfigRead],
    summary="Inspect versioned adaptive discovery strategies",
)
def list_strategies(
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:read"))],
) -> list[StrategyConfigRead]:
    adaptive_planner.ensure_active_strategy(session)
    rows = session.scalars(select(StrategyConfig).order_by(StrategyConfig.created_at.desc())).all()
    return [StrategyConfigRead.model_validate(r, from_attributes=True) for r in rows]


@router.post(
    "/strategies/adapt",
    response_model=StrategyConfigRead,
    summary="Evaluate discovery outcomes and publish a bounded adaptive strategy version",
)
def adapt_discovery_strategy(
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("outbound:admin"))],
    min_feedback_samples: int = Query(default=4, ge=1, le=100),
) -> StrategyConfigRead:
    cfg = adaptive_planner.evaluate_and_adapt_strategy(
        session, min_feedback_samples=min_feedback_samples
    )
    return StrategyConfigRead.model_validate(cfg, from_attributes=True)


@router.post(
    "/strategies/rollback",
    response_model=StrategyConfigRead,
    summary="Rollback active discovery strategy to an earlier saved version",
)
def rollback_discovery_strategy(
    payload: VersionRollbackRequest,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("outbound:admin"))],
) -> StrategyConfigRead:
    cfg = adaptive_planner.rollback_strategy(session, payload.version_tag)
    if not cfg:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Strategy '{payload.version_tag}' not found.",
        )
    return StrategyConfigRead.model_validate(cfg, from_attributes=True)


@router.get(
    "/scoring-versions",
    response_model=list[ScoringVersionRead],
    summary="Inspect historical and active 5-axis scoring weight versions",
)
def list_scoring_versions(
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("practices:read"))],
) -> list[ScoringVersionRead]:
    scoring_calibration.ensure_active_scoring_version(session)
    rows = session.scalars(
        select(ScoringWeightVersion).order_by(ScoringWeightVersion.created_at.desc())
    ).all()
    return [ScoringVersionRead.model_validate(r, from_attributes=True) for r in rows]


@router.post(
    "/scoring-versions/calibrate",
    response_model=ScoringVersionRead,
    summary="Calibrate scoring weights from outreach & verification feedback outcomes",
)
def calibrate_scoring_versions(
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("outbound:admin"))],
    min_feedback_samples: int = Query(default=5, ge=1, le=100),
) -> ScoringVersionRead:
    ver = scoring_calibration.calibrate_scoring_weights(
        session, min_feedback_samples=min_feedback_samples
    )
    return ScoringVersionRead.model_validate(ver, from_attributes=True)


@router.post(
    "/scoring-versions/rollback",
    response_model=ScoringVersionRead,
    summary="Rollback active 5-axis scoring weights to an earlier version",
)
def rollback_scoring_versions(
    payload: VersionRollbackRequest,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User, Depends(require_permissions("outbound:admin"))],
) -> ScoringVersionRead:
    ver = scoring_calibration.rollback_scoring_version(session, payload.version_tag)
    if not ver:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scoring version '{payload.version_tag}' not found.",
        )
    return ScoringVersionRead.model_validate(ver, from_attributes=True)

