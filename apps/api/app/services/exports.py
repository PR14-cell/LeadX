import io
import uuid
from collections.abc import Sequence
from typing import Any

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


def _safe_cell(value: Any) -> Any:
    """Prevent Excel formula injection on untrusted string cells while preserving numbers."""
    if isinstance(value, str):
        stripped = value.lstrip()
        if value and (
            value[0] in ("=", "+", "-", "@", "\t", "\r", "\n")
            or (stripped and stripped[0] in ("=", "+", "-", "@"))
        ):
            return "'" + value
    return value


def _append_safe_row(ws, row: list[Any]) -> None:
    ws.append([_safe_cell(val) for val in row])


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
    if practice_ids is not None:
        if len(practice_ids) == 0:
            practices: list[Practice] = []
        else:
            stmt = stmt.where(Practice.id.in_(practice_ids))
            practices = list(session.scalars(stmt).all())
    else:
        practices = list(session.scalars(stmt).all())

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
        _append_safe_row(
            ws_overview,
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
            ],
        )

        # Add to providers sheet
        for aff in prov_affs:
            prov = aff.provider
            if prov and prov.person:
                _append_safe_row(
                    ws_providers,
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
                    ],
                )

        # Add to facilities sheet
        for loc in p.locations:
            _append_safe_row(
                ws_facilities,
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
                ],
            )

    _autofit_columns(ws_overview)
    _autofit_columns(ws_providers)
    _autofit_columns(ws_facilities)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output


def generate_discovered_leads_excel(items: Sequence[dict]) -> io.BytesIO:
    """Generate a formatted Excel workbook from discovered/saved lead dicts."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "LeadX Leads"

    cols = [
        "Facility Name",
        "Provider / Official Name",
        "Specialty",
        "NPI",
        "Enumeration / Opened Date",
        "Domain Registered Date",
        "Domain Age (Days)",
        "Newly Opened",
        "Phone",
        "Line Type",
        "Primary Email",
        "MX Valid",
        "Website",
        "Website Footprint",
        "Site Status",
        "Page Title",
        "Booking CTA",
        "Address",
        "City",
        "State",
        "ZIP",
        "Country",
        "Users / Providers",
        "Address Density",
        "Shared Director Clinics",
        "Google Rating",
        "Reviews Count",
        "Priority Reasons",
        "Lead Score",
        "Match Confidence %",
        "EHR Detected",
        "Chain Flag",
        "Outreach Status",
        "Google Maps",
        "LinkedIn",
        "Yelp",
        "Doximity",
        "Verification Score",
        "RCM Opportunity Score",
        "Ownership Type",
        "Service Recommendations",
    ]
    _style_header_row(ws, cols)

    for item in items:
        raw_ai = item.get("ai_verification")
        ai_ver = raw_ai if isinstance(raw_ai, dict) else {}
        raw_soc = item.get("social_profiles")
        social = raw_soc if isinstance(raw_soc, dict) else {}
        raw_dir = item.get("clinical_directories")
        dirs = raw_dir if isinstance(raw_dir, dict) else {}
        raw_tech = item.get("detected_technologies")
        tech = raw_tech if isinstance(raw_tech, dict) else {}
        ehr_list = item.get("detected_ehr") or tech.get("ehr") or []
        reasons_list = item.get("priority_reasons") or []
        service_recs = item.get("service_recommendations") or []
        mx_flag = item.get("email_mx_valid")
        mx_label = "Yes" if mx_flag is True else ("No" if mx_flag is False else "")
        rating_val = item.get("google_rating")
        if rating_val is None:
            rating_val = item.get("rating")
        reviews_val = item.get("google_reviews_count")
        if reviews_val is None:
            reviews_val = item.get("reviews_count")

        _append_safe_row(
            ws,
            [
                item.get("facility_name") or item.get("name") or "",
                item.get("provider_name") or "",
                item.get("specialty") or "General",
                item.get("npi") or "",
                item.get("enumeration_date") or "",
                item.get("domain_registered_date") or "",
                item.get("domain_age_days") if item.get("domain_age_days") is not None else "",
                "Yes" if item.get("is_newly_opened") else "No",
                item.get("primary_phone") or item.get("phone") or "",
                item.get("phone_type") or "unknown",
                item.get("primary_email") or item.get("email") or "",
                mx_label,
                item.get("website_url") or "",
                item.get("website_footprint") or "none",
                item.get("site_status") or "",
                item.get("page_title") or "",
                "Yes" if item.get("booking_cta_found") else "No",
                item.get("address") or "",
                item.get("city") or "",
                item.get("state") or "",
                item.get("postal_code") or "",
                item.get("country") or "US",
                item.get("users_count") or item.get("provider_count") or 1,
                item.get("address_provider_density") or 1,
                item.get("shared_director_count") or 1,
                rating_val,
                reviews_val,
                "; ".join(str(r) for r in reasons_list),
                item.get("lead_score") or "",
                ai_ver.get("confidence") if ai_ver else item.get("verification_confidence") or "",
                "; ".join(str(e) for e in ehr_list),
                item.get("chain_matched") or "",
                item.get("outreach_status") or "new",
                item.get("google_maps_url") or "",
                social.get("linkedin") or item.get("linkedin_url") or "",
                dirs.get("yelp_url") or item.get("yelp_url") or "",
                dirs.get("doximity_url") or item.get("doximity_url") or "",
                item.get("verification_score")
                if item.get("verification_score") is not None
                else "",
                item.get("rcm_opportunity_score")
                if item.get("rcm_opportunity_score") is not None
                else "",
                item.get("ownership_type") or "",
                "; ".join(str(s) for s in service_recs),
            ]
        )

    _autofit_columns(ws)
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output
