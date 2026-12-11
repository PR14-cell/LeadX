import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.security import get_current_user_optional
from app.db.session import get_db_session
from app.models.security import User
from app.schemas.research import RecordsExcelExportRequest
from app.services import exports as export_service

router = APIRouter(prefix="/exports", tags=["Export & Reporting"])


@router.get(
    "/leads/excel",
    summary="Export all healthcare leads and intelligence dossiers to Excel (.xlsx)",
    response_class=Response,
)
def export_all_leads_excel(
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> Response:
    stream = export_service.generate_leads_excel(session)
    filename = "Healthcare_Lead_Intelligence_Export.xlsx"
    return Response(
        content=stream.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/leads/records/excel",
    summary="Export provided LeadX discovery/saved lead records to Excel (.xlsx)",
    response_class=Response,
)
def export_lead_records_excel(
    payload: RecordsExcelExportRequest,
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> Response:
    stream = export_service.generate_discovered_leads_excel(payload.items)
    filename = "leadx_leads_export.xlsx"
    return Response(
        content=stream.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/leads/excel",
    summary="Export selected healthcare leads to Excel (.xlsx)",
    response_class=Response,
)
def export_selected_leads_excel(
    practice_ids: list[uuid.UUID],
    session: Annotated[Session, Depends(get_db_session)],
    current_user: Annotated[User | None, Depends(get_current_user_optional)] = None,
) -> Response:
    stream = export_service.generate_leads_excel(session, practice_ids=practice_ids)
    filename = "Healthcare_Leads_Selection.xlsx"
    return Response(
        content=stream.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
