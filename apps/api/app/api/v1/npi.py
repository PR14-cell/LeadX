from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import get_current_user_optional
from app.db.session import get_db_session
from app.models.security import User
from app.schemas.npi import (
    NPIImportRequest,
    NPIImportResponse,
    NPIRecord,
    NPISearchRequest,
    NPISearchResponse,
)
from app.services import npi as npi_service
from app.services.npi import NPINotFoundError, NPIRegistryAPIError

router = APIRouter(prefix="/research/npi", tags=["NPI Research"])


@router.post(
    "/search",
    response_model=NPISearchResponse,
    summary="Search CMS NPI Registry with caching and cross-referencing",
)
async def search_npi_registry(
    payload: NPISearchRequest,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> NPISearchResponse:
    actor_user_id = current_user.id if current_user else None
    try:
        return await npi_service.search_npi(
            session, payload, settings, actor_user_id=actor_user_id
        )
    except NPIRegistryAPIError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        ) from error


@router.get(
    "/lookup/{npi}",
    response_model=NPIRecord,
    summary="Lookup provider or healthcare organization by 10-digit NPI number",
)
async def lookup_npi_record(
    npi: str,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> NPIRecord:
    actor_user_id = current_user.id if current_user else None
    try:
        return await npi_service.lookup_npi(
            session, npi, settings, actor_user_id=actor_user_id
        )
    except NPINotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except NPIRegistryAPIError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        ) from error


@router.post(
    "/import",
    response_model=NPIImportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Directly import and cross-reference an NPI record into local database",
)
async def import_npi_to_database(
    payload: NPIImportRequest,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> NPIImportResponse:
    actor_user_id = current_user.id if current_user else None
    try:
        return await npi_service.import_npi_record(
            session, payload, settings, actor_user_id=actor_user_id
        )
    except NPINotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except NPIRegistryAPIError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        ) from error
