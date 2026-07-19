"""Excel log for every image submitted to the meter reader."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook


HEADERS = [
    "Timestamp (UTC)", "Image name", "Reading (kWh)", "Status", "Confidence",
    "kWh indicator active", "Warnings", "Image ID",
]


def _new_workbook() -> Workbook:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Meter Readings"
    sheet.append(HEADERS)
    sheet.freeze_panes = "A2"
    widths = {"A": 24, "B": 30, "C": 18, "D": 18, "E": 14, "F": 24, "G": 45, "H": 18}
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    return workbook


def record_excel(
    result: dict[str, Any], image_name: str, image_id: str, workbook_path: Path
) -> None:
    """Insert or update an image result, identified by its content hash."""
    workbook_path.parent.mkdir(parents=True, exist_ok=True)
    workbook = load_workbook(workbook_path) if workbook_path.exists() else _new_workbook()
    sheet = workbook.active

    # Upgrade workbooks made by the earlier successful-results-only version.
    existing_headers = [cell.value for cell in sheet[1]]
    for header in HEADERS:
        if header not in existing_headers:
            sheet.cell(1, len(existing_headers) + 1, header)
            existing_headers.append(header)
    columns = {cell.value: cell.column for cell in sheet[1]}

    target_row = sheet.max_row + 1
    id_column = columns["Image ID"]
    for row in range(2, sheet.max_row + 1):
        if sheet.cell(row, id_column).value == image_id:
            target_row = row
            break

    values = {
        "Timestamp (UTC)": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "Image name": image_name,
        "Reading (kWh)": result.get("reading_kwh"),
        "Status": result.get("status") or ("Captured" if result.get("success") else "Retake required"),
        "Confidence": result.get("confidence", 0.0),
        "kWh indicator active": result.get("kwh_indicator_active"),
        "Warnings": " | ".join(result.get("warnings", [])),
        "Image ID": image_id,
    }
    for header, value in values.items():
        sheet.cell(target_row, columns[header], value)

    sheet.auto_filter.ref = f"A1:{sheet.cell(1, sheet.max_column).column_letter}{sheet.max_row}"
    sheet.column_dimensions[sheet.cell(1, columns["Image ID"]).column_letter].hidden = True
    workbook.save(workbook_path)


def read_excel_rows(workbook_path: Path) -> list[dict[str, Any]]:
    """Return workbook rows for display in the app."""
    if not workbook_path.exists():
        return []
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    sheet = workbook.active
    rows = list(sheet.iter_rows(values_only=True))
    workbook.close()
    if not rows:
        return []
    headers = list(rows[0])
    return [dict(zip(headers, row)) for row in rows[1:]]


# Kept for callers using the original function name.
def append_excel(result: dict[str, Any], image_name: str, workbook_path: Path) -> None:
    record_excel(result, image_name, "", workbook_path)
