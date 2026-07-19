from pathlib import Path

from pm2100.excel_export import read_excel_rows, record_excel


def test_records_success_and_failure(tmp_path: Path) -> None:
    workbook = tmp_path / "readings.xlsx"
    record_excel(
        {"success": True, "reading_kwh": 123.456, "confidence": 0.9, "warnings": []},
        "clear.jpg", "clear-id", workbook,
    )
    record_excel(
        {"success": False, "reading_kwh": None, "confidence": 0.1, "warnings": ["blurred"]},
        "blurred.jpg", "blurred-id", workbook,
    )

    rows = read_excel_rows(workbook)
    assert [row["Status"] for row in rows] == ["Captured", "Retake required"]


def test_same_image_updates_existing_row(tmp_path: Path) -> None:
    workbook = tmp_path / "readings.xlsx"
    record_excel({"success": False, "warnings": []}, "first.jpg", "same-id", workbook)
    record_excel(
        {"success": True, "reading_kwh": 42.0, "confidence": 1.0, "warnings": []},
        "renamed.jpg", "same-id", workbook,
    )

    rows = read_excel_rows(workbook)
    assert len(rows) == 1
    assert rows[0]["Image name"] == "renamed.jpg"
    assert rows[0]["Reading (kWh)"] == 42.0


def test_manual_status_is_preserved(tmp_path: Path) -> None:
    workbook = tmp_path / "readings.xlsx"
    record_excel(
        {"success": True, "reading_kwh": 12.3, "status": "Manually verified", "warnings": []},
        "meter.jpg", "meter-id", workbook,
    )
    assert read_excel_rows(workbook)[0]["Status"] == "Manually verified"
