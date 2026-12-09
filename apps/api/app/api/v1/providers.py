import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.security import get_current_user_optional
from app.db.session import get_db_session
from app.models.security import User
from app.schemas.provider import (
    ProviderAffiliationCreate,
    ProviderAffiliationRead,
    ProviderCreate,
    ProviderPage,
    ProviderRead,
    ProviderUpdate,
)
from app.services import providers as provider_service
from app.services.providers import (
    AffiliationTargetNotFoundError,
    DuplicateNPIError,
    ProviderNotFoundError,
)

router = APIRouter(prefix="/entities/providers", tags=["Providers"])


def _raise_provider_error(error: Exception) -> None:
    if isinstance(error, ProviderNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    if isinstance(error, DuplicateNPIError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    if isinstance(error, AffiliationTargetNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    raise error


@router.get(
    "",
    response_model=ProviderPage,
    summary="List and search healthcare providers",
)
def list_providers(
    session: Annotated[Session, Depends(get_db_session)],
    search: Annotated[str | None, Query(max_length=200)] = None,
    npi: Annotated[str | None, Query(max_length=10)] = None,
    specialty: Annotated[str | None, Query(max_length=160)] = None,
    taxonomy_code: Annotated[str | None, Query(max_length=20)] = None,
    practice_id: uuid.UUID | None = None,
    provider_status: Annotated[str | None, Query(alias="status")] = "active",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> ProviderPage:
    return provider_service.list_providers(
        session,
        search=search,
        npi=npi,
        specialty=specialty,
        taxonomy_code=taxonomy_code,
        status=provider_status,
        practice_id=practice_id,
        limit=limit,
        offset=offset,
    )


@router.post(
    "",
    response_model=ProviderRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a healthcare provider",
)
def create_provider(
    payload: ProviderCreate,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> ProviderRead:
    actor_user_id = current_user.id if current_user else None
    try:
        return provider_service.create_provider(
            session, payload, actor_user_id=actor_user_id
        )
    except (ProviderNotFoundError, DuplicateNPIError) as error:
        _raise_provider_error(error)


@router.get(
    "/{provider_id}",
    response_model=ProviderRead,
    summary="Fetch provider by ID",
)
def get_provider(
    provider_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> ProviderRead:
    try:
        return provider_service.get_provider(session, provider_id)
    except ProviderNotFoundError as error:
        _raise_provider_error(error)


@router.patch(
    "/{provider_id}",
    response_model=ProviderRead,
    summary="Update provider details and specialties",
)
def update_provider(
    provider_id: uuid.UUID,
    payload: ProviderUpdate,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> ProviderRead:
    actor_user_id = current_user.id if current_user else None
    try:
        return provider_service.update_provider(
            session, provider_id, payload, actor_user_id=actor_user_id
        )
    except ProviderNotFoundError as error:
        _raise_provider_error(error)


@router.post(
    "/{provider_id}/affiliations",
    response_model=ProviderAffiliationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add clinical affiliation between provider and practice / facility",
)
def add_affiliation(
    provider_id: uuid.UUID,
    payload: ProviderAffiliationCreate,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> ProviderAffiliationRead:
    actor_user_id = current_user.id if current_user else None
    try:
        return provider_service.add_affiliation(
            session, provider_id, payload, actor_user_id=actor_user_id
        )
    except (ProviderNotFoundError, AffiliationTargetNotFoundError) as error:
        _raise_provider_error(error)


@router.get(
    "/{provider_id}/affiliations",
    response_model=list[ProviderAffiliationRead],
    summary="List affiliations for a provider",
)
def list_affiliations(
    provider_id: uuid.UUID,
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> list[ProviderAffiliationRead]:
    try:
        return provider_service.list_affiliations(session, provider_id)
    except ProviderNotFoundError as error:
        _raise_provider_error(error)

