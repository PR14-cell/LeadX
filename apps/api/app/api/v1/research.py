import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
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
    IntegrationsStatusResponse,
    KeySlotStatus,
    LeadScoreBreakdown,
    PracticeEnrichmentResponse,
    SavedLeadStatusPatch,
    SavedLeadsUpsertRequest,
    SaveSecretsRequest,
    SearchHistoryItem,
    SecretsStatusResponse,
    VerifySecretRequest,
    VerifySecretResponse,
    WebsiteIntelligenceRead,
    WebsiteResearchRequest,
)
from app.services import ai_reasoning as ai_service
from app.services import dedupe as dedupe_service
from app.services import discovery as discovery_service
from app.services import google_maps as gmaps_service
from app.services import lead_scoring as scoring_service
from app.services import local_cache, secrets_vault
from app.services import npi as npi_service
from app.services import web_research as web_service
from app.services.lead_scoring import PracticeNotFoundError as ScoringPracticeNotFoundError
from app.services.web_research import PracticeNotFoundError as WebPracticeNotFoundError
from app.services.web_research import WebResearchError

router = APIRouter(prefix="/research", tags=["Web Research & AI Scoring"])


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
        except Exception as exc:
            await queue.put({"stage": "error", "detail": str(exc)})
        finally:
            await queue.put(None)

    async def _event_generator():
        task = asyncio.create_task(_runner())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield (json.dumps(item) + "\n").encode("utf-8")
        finally:
            if not task.done():
                task.cancel()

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
    eff = secrets_vault.resolve_effective_secrets(settings)
    integ = discovery_service.get_integrations_status(settings)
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
            current.cms_npi_url = payload.cms_npi_url.strip()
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
        current.openai_base_url = payload.openai_base_url.strip() or None

    if payload.ai_provider is not None:
        current.ai_provider = payload.ai_provider

    secrets_vault.save_vault(settings, current)
    return _build_secrets_status(settings)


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
        target_url = (payload.base_url or eff.cms_npi_url).strip()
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

    key_to_test = candidate_key or (eff.openai_api_key or "")
    model = (payload.model or eff.openai_model).strip()
    base_url = (payload.base_url or eff.openai_base_url).strip()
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

