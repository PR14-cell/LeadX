import io

import openpyxl
from fastapi.testclient import TestClient


def test_excel_export_workflow_and_structure(practice_client: TestClient):
    # 1. Create practice
    p_resp = practice_client.post(
        "/api/v1/entities/practices",
        json={
            "practice_name": "Pacific Neurology Associates",
            "website_url": "https://pacificneuro.example.com",
            "main_phone": "206-555-0188",
            "specialty_ids": [],
        },
    )
    assert p_resp.status_code == 201
    practice_id = p_resp.json()["id"]

    # 2. Add location
    practice_client.post(
        "/api/v1/entities/locations",
        json={
            "practice_id": practice_id,
            "facility_name": "Pacific Neuro - Seattle Main",
            "address_line_1": "1100 9th Ave",
            "city": "Seattle",
            "state": "WA",
            "zip_code": "98101",
        },
    )

    # 3. Add provider and affiliate
    prov_resp = practice_client.post(
        "/api/v1/entities/providers",
        json={
            "npi": "1888999000",
            "credentials": "MD",
            "primary_specialty": "Neurology",
            "person": {"first_name": "Gregory", "last_name": "House"},
        },
    )
    prov_id = prov_resp.json()["id"]
    practice_client.post(
        f"/api/v1/entities/providers/{prov_id}/affiliations",
        json={"practice_id": practice_id, "role": "Department Chair", "is_primary": True},
    )

    # 4. Trigger GET Excel export
    export_resp = practice_client.get("/api/v1/exports/leads/excel")
    assert export_resp.status_code == 200
    assert (
        export_resp.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert "Healthcare_Lead_Intelligence_Export.xlsx" in export_resp.headers["content-disposition"]

    # 5. Read Excel workbook from response bytes
    wb = openpyxl.load_workbook(io.BytesIO(export_resp.content))
    sheet_names = wb.sheetnames
    assert "Leads Overview" in sheet_names
    assert "Provider Roster" in sheet_names
    assert "Facilities" in sheet_names

    # Check Overview Sheet
    ws_overview = wb["Leads Overview"]
    assert ws_overview.max_row >= 2
    row_values = [cell.value for cell in ws_overview[2]]
    assert "Pacific Neurology Associates" in row_values

    # Check Provider Roster
    ws_prov = wb["Provider Roster"]
    assert ws_prov.max_row >= 2
    prov_row = [cell.value for cell in ws_prov[2]]
    assert "Gregory House" in prov_row
    assert "1888999000" in prov_row

    # Check Facilities
    ws_fac = wb["Facilities"]
    assert ws_fac.max_row >= 2
    fac_row = [cell.value for cell in ws_fac[2]]
    assert "Pacific Neuro - Seattle Main" in fac_row
    assert "Seattle" in fac_row
    assert "WA" in fac_row

    # 6. Trigger POST Excel export with specific practice ID
    post_export = practice_client.post(
        "/api/v1/exports/leads/excel",
        json=[practice_id],
    )
    assert post_export.status_code == 200
    wb_selected = openpyxl.load_workbook(io.BytesIO(post_export.content))
    assert wb_selected["Leads Overview"].max_row == 2

