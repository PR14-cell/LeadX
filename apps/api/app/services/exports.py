import io
import uuid
from collections.abc import Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.core import Practice, Provider, ProviderAffiliation
from app.services.lead_scoring import calculate_lead_score


def _style_header_row(ws, columns: list[str]) -> None:
    header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    thin_border = Border(
        left=Side(style="thin", color="D9D9D9"),
        right=Side(style="thin", color="D9D9D9"),
        top=Side(style="thin", color="D9D9D9"),
        bottom=Side(style="thin", color="1F4E79"),
    )

    ws.append(columns)
    for col_idx in range(1, len(columns) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
    ws.row_dimensions[1].height = 26


def _autofit_columns(ws) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val_str = str(cell.value or "")
            if len(val_str) > max_len:
                max_len = len(val_str)
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 45)


def generate_leads_excel(
    session: Session, practice_ids: Sequence[uuid.UUID] | None = None
) -> io.BytesIO:
    """Generate a multi-tab formatted Excel workbook containing comprehensive lead intelligence."""
    wb = openpyxl.Workbook()

    # --- Sheet 1: Lead Intelligence Overview ---
    ws_overview = wb.active
    ws_overview.title = "Leads Overview"

    overview_cols = [
        "Practice Name",
        "Lead Tier",
        "Total Score",
        "Scale (30)",
        "Tech (25)",
        "Reach (25)",
        "Verify (20)",
        "Status",
        "Website Domain",
        "Phone",
        "EHR Signal",
        "Portal Signal",
        "Scheduling Signal",
        "Providers",
        "Locations",
        "Employees",
        "Strategic Outreach Angle",
    ]
    _style_header_row(ws_overview, overview_cols)

    # --- Sheet 2: Provider Roster ---
    ws_providers = wb.create_sheet(title="Provider Roster")
    provider_cols = [
        "Practice Name",
        "Provider Name",
        "NPI",
        "Credentials",
        "Primary Specialty",
        "Taxonomy Code",
        "Clinical Role",
        "Primary",
        "Verification Status",
    ]
    _style_header_row(ws_providers, provider_cols)

    # --- Sheet 3: Clinical Facilities ---
    ws_facilities = wb.create_sheet(title="Facilities")
    facility_cols = [
        "Practice Name",
        "Facility Name",
        "Address",
        "City",
        "State",
        "Zip Code",
        "Phone",
        "Facility Type",
        "Status",
    ]
    _style_header_row(ws_facilities, facility_cols)

    # Query practices
    stmt = select(Practice).options(
        selectinload(Practice.locations),
        selectinload(Practice.employees),
    )
    if practice_ids:
        stmt = stmt.where(Practice.id.in_(practice_ids))
    practices = session.scalars(stmt).all()

    for p in practices:
        score = calculate_lead_score(session, p.id)

        prov_affs = session.scalars(
            select(ProviderAffiliation)
            .options(
                selectinload(ProviderAffiliation.provider).selectinload(Provider.person)
            )
            .where(ProviderAffiliation.practice_id == p.id)
        ).all()

        ehr_sig = next(
            (s.replace("EHR: ", "") for s in score.signals_detected if s.startswith("EHR:")),
            "N/A",
        )
        portal_sig = next(
            (s.replace("Portal: ", "") for s in score.signals_detected if s.startswith("Portal:")),
            "N/A",
        )
        sched_sig = next(
            (
                s.replace("Scheduling: ", "")
                for s in score.signals_detected
                if s.startswith("Scheduling:")
            ),
            "N/A",
        )

        # Add to overview sheet
        ws_overview.append(
            [
                p.practice_name,
                score.tier,
                score.total_score,
                score.scale_score,
                score.technology_score,
                score.reachability_score,
                score.verification_score,
                p.status,
                p.normalized_domain or p.website_url or "N/A",
                p.main_phone or "N/A",
                ehr_sig,
                portal_sig,
                sched_sig,
                len(prov_affs),
                len(p.locations),
                len(p.employees),
                score.recommended_angle,
            ]
        )

        # Add to providers sheet
        for aff in prov_affs:
            prov = aff.provider
            if prov and prov.person:
                ws_providers.append(
                    [
                        p.practice_name,
                        prov.person.full_name,
                        prov.npi,
                        prov.credentials or "N/A",
                        prov.primary_specialty or "N/A",
                        prov.taxonomy_code or "N/A",
                        aff.role or "Physician",
                        "Yes" if aff.is_primary else "No",
                        aff.verification_status,
                    ]
                )

        # Add to facilities sheet
        for loc in p.locations:
            ws_facilities.append(
                [
                    p.practice_name,
                    loc.facility_name,
                    loc.address_line_1,
                    loc.city,
                    loc.state,
                    loc.zip_code,
                    loc.phone or "N/A",
                    loc.facility_type or "Clinic",
                    loc.status,
                ]
            )

    _autofit_columns(ws_overview)
    _autofit_columns(ws_providers)
    _autofit_columns(ws_facilities)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output
