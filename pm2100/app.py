"""Minimal drag-and-drop PM2100 meter-reading app."""
from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile

import streamlit as st

from pm2100.excel_export import read_excel_rows, record_excel
from pm2100.main import RETAKE_MESSAGE, ROOT, load_config, process


OUTPUT = ROOT.parent / "output"
WORKBOOK = OUTPUT / "meter_readings.xlsx"

st.set_page_config(page_title="Panel Meter Reader", page_icon="⚡", layout="centered")
st.title("⚡ Panel Meter Reader")
st.caption("Drop panel photos below. Every image and its reading status is saved automatically to Excel.")

uploads = st.file_uploader(
    "Drop electrical panel images here",
    type=["jpg", "jpeg", "png", "bmp", "tif", "tiff"],
    accept_multiple_files=True,
)

if "processed_uploads" not in st.session_state:
    st.session_state.processed_uploads = {}

if uploads:
    config = load_config(ROOT / "config.json")
    for upload in uploads:
        data = upload.getvalue()
        fingerprint = hashlib.sha256(data).hexdigest()
        st.image(data, caption=upload.name, width=420)

        if fingerprint not in st.session_state.processed_uploads:
            suffix = Path(upload.name).suffix.lower()
            temporary_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temporary:
                    temporary.write(data)
                    temporary_path = Path(temporary.name)
                result = process(temporary_path, config, OUTPUT, None, False, separate_debug=True)
                result["image_name"] = Path(upload.name).name
            except Exception as exc:
                result = {
                    "success": False, "reading_kwh": None, "confidence": 0.0,
                    "warnings": [str(exc)], "message": RETAKE_MESSAGE,
                    "image_name": Path(upload.name).name,
                }
            finally:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)

            # Every image is logged. Re-dropping identical image content updates
            # its existing row instead of creating a duplicate.
            try:
                record_excel(result, result["image_name"], fingerprint[:16], WORKBOOK)
            except PermissionError:
                result["warnings"].append("Excel file is open; close it and add this image again")
            st.session_state.processed_uploads[fingerprint] = result

        result = st.session_state.processed_uploads[fingerprint]
        if result["success"]:
            st.success(f"Captured: {result['reading_kwh']:.3f} kWh")
            st.write(f"Confidence: {result['confidence']:.1%}")
        else:
            st.error(RETAKE_MESSAGE)
            if result.get("warnings"):
                st.caption("Reason: " + " | ".join(result["warnings"]))
        st.divider()

rows = read_excel_rows(WORKBOOK)
if rows:
    st.subheader("Excel log")
    visible_rows = [{key: value for key, value in row.items() if key != "Image ID"} for row in rows]
    st.dataframe(visible_rows, use_container_width=True, hide_index=True)

if WORKBOOK.exists():
    with WORKBOOK.open("rb") as workbook_file:
        st.download_button(
            "Download Excel file",
            data=workbook_file.read(),
            file_name="meter_readings.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
