"""Command-line entry point for PM2100 seven-segment meter reading."""
from __future__ import annotations
import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
import cv2
import numpy as np

from pm2100.detector import detect_display, four_point_transform, normalized_roi
from pm2100.preprocessing import red_mask, find_rows
from pm2100.reading_parser import parse_reading
from pm2100.seven_segment import recognize_row
from pm2100.validation import validate_reading


ROOT = Path(__file__).resolve().parent
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}
RETAKE_MESSAGE = "Retake photo: kWh value could not be captured clearly."


def assess_image_quality(image: np.ndarray, config: dict[str, Any]) -> tuple[bool, dict[str, float], list[str]]:
    """Reject severely blurred or overexposed source photographs."""
    scale = min(1.0, 1000.0 / max(image.shape[:2]))
    preview = cv2.resize(image, None, fx=scale, fy=scale) if scale < 1 else image
    gray = cv2.cvtColor(preview, cv2.COLOR_BGR2GRAY)
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    overexposed_fraction = float(np.mean(gray >= 250))
    warnings: list[str] = []
    if blur_score < config.get("minimum_blur_score", 40.0):
        warnings.append("Photo is too blurred; hold the camera steady and tap the display to focus")
    if overexposed_fraction > config.get("maximum_overexposed_fraction", 0.55):
        warnings.append("Photo is overexposed; turn off flash and avoid direct glare")
    metrics = {
        "blur_score": round(blur_score, 1),
        "overexposed_fraction": round(overexposed_fraction, 3),
    }
    return not warnings, metrics, warnings


def load_config(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def write_image(path: Path, image: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), image):
        raise OSError(f"Could not write debug image: {path}")


def check_indicator(image: np.ndarray, config: dict[str, Any]) -> tuple[bool | None, float]:
    if not config.get("check_kwh_indicator", False):
        manual = config.get("kwh_indicator_manual")
        return (bool(manual), 1.0) if manual is not None else (None, 0.0)
    x1,y1,x2,y2 = normalized_roi(image, config["kwh_indicator_roi"])
    region = image[y1:y2, x1:x2]
    if region.size == 0:
        return None, 0.0
    mask = red_mask(region, config)
    ratio = float(np.count_nonzero(mask))/mask.size
    return ratio > 0.01, min(1.0, ratio/0.04)


def append_csv(result: dict[str, Any], image_path: Path, output: Path) -> None:
    csv_path = output / "readings.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not csv_path.exists()
    with csv_path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if new_file:
            writer.writerow(["timestamp","image_name","reading_kwh","confidence","kwh_indicator_active","warnings"])
        writer.writerow([datetime.now(timezone.utc).isoformat(), image_path.name, result["reading_kwh"], result["confidence"], result["kwh_indicator_active"], " | ".join(result["warnings"])])


def process(image_path: Path, config: dict[str, Any], output: Path, previous: float | None,
            calibrate: bool, separate_debug: bool = False) -> dict[str, Any]:
    image = cv2.imread(str(image_path))
    if image is None:
        raise FileNotFoundError(f"Cannot load image: {image_path}")
    quality_ok, quality_metrics, quality_warnings = assess_image_quality(image, config)
    debug = output / "debug" / image_path.stem if separate_debug else output / "debug"
    detection = detect_display(image, config)
    write_image(debug / "01_detected_display_crop.jpg", detection.crop)
    corrected = four_point_transform(image, detection.corners, tuple(config["display_size"]))
    write_image(debug / "02_perspective_corrected.jpg", corrected)
    mask = red_mask(corrected, config)
    write_image(debug / "03_red_mask.png", mask)
    row_result = find_rows(mask, config)
    raw_rows: list[str] = []
    glyph_confidences: list[float] = []
    decimal_confidences: list[float] = []
    annotated = corrected.copy()
    calibration = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)
    normalized_index = 0
    for row_index, (top, bottom) in enumerate(row_result.bounds, 1):
        row_mask = mask[top:bottom]
        write_image(debug / f"04_row_{row_index}.png", row_mask)
        text, glyphs, decimal_conf = recognize_row(row_mask, config, row_index - 1)
        raw_rows.append(text)
        decimal_confidences.append(decimal_conf)
        boxed = cv2.cvtColor(row_mask, cv2.COLOR_GRAY2BGR)
        for glyph in glyphs:
            x,y,w,h = glyph.box
            color = (0,255,0) if glyph.text != "?" else (0,0,255)
            cv2.rectangle(boxed, (x,y), (x+w,y+h), color, 2)
            cv2.rectangle(annotated, (x,top+y), (x+w,top+y+h), color, 2)
            cv2.putText(annotated, glyph.text, (x, max(15,top+y-5)), cv2.FONT_HERSHEY_SIMPLEX, .6, color, 2)
            glyph_confidences.append(glyph.confidence)
            safe_label = glyph.text if glyph.text.isdigit() else "unknown"
            write_image(debug / f"06_digit_{normalized_index:02d}_{safe_label}.png", glyph.normalized)
            if calibrate:
                for rx1,ry1,rx2,ry2 in config["segment_regions"]:
                    cv2.rectangle(glyph.normalized, (int(rx1*100),int(ry1*180)), (int(rx2*100),int(ry2*180)), 128, 1)
                write_image(debug / f"calibration_digit_{normalized_index:02d}.png", glyph.normalized)
            normalized_index += 1
        cv2.line(calibration, (0,top), (mask.shape[1]-1,top), (255,255,0), 2)
        cv2.line(calibration, (0,bottom-1), (mask.shape[1]-1,bottom-1), (255,255,0), 2)
        write_image(debug / f"05_row_{row_index}_boxes.jpg", boxed)
    write_image(debug / "07_final_annotated.jpg", annotated)
    if calibrate:
        write_image(debug / "calibration_mask_rows.png", calibration)
        roi_preview = image.copy()
        cv2.polylines(roi_preview, [detection.corners.astype(np.int32)], True, (0,255,255), max(2,image.shape[1]//500))
        write_image(debug / "calibration_roi.jpg", roi_preview)
    raw, value = parse_reading(raw_rows)
    validation = validate_reading(raw, value, previous, config)
    indicator, indicator_conf = check_indicator(image, config)
    warnings = quality_warnings + list(validation.warnings)
    if indicator is not True:
        warnings.append("kWh indicator could not be confirmed" if indicator is None else "kWh indicator is not active")
    total_digits = sum(c.isdigit() or c == "?" for c in raw)
    recognized_fraction = sum(c.isdigit() for c in raw)/max(1,total_digits)
    segment_quality = float(np.mean(glyph_confidences)) if glyph_confidences else 0.0
    decimal_quality = float(np.mean(decimal_confidences)) if "." in raw and decimal_confidences else (0.7 if "." not in raw else 0.0)
    confidence = 0.40*segment_quality + 0.25*recognized_fraction + 0.15*row_result.quality + 0.10*decimal_quality + 0.10*validation.score
    confidence = round(float(confidence), 3)
    success = quality_ok and validation.valid and indicator is not False and confidence >= config["minimum_confidence"]
    if confidence < config["minimum_confidence"]:
        warnings.append("Confidence below configured minimum")
    result = {"success": success, "reading_kwh": value if success else None, "raw_rows": raw_rows,
              "kwh_indicator_active": indicator, "confidence": confidence, "warnings": warnings,
              "quality": quality_metrics,
              "message": "kWh reading captured." if success else RETAKE_MESSAGE}
    if success:
        append_csv(result, image_path, output)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Read cumulative kWh from a PM2100 photograph")
    parser.add_argument("--image", required=True, type=Path,
                        help="Image file or folder containing meter images")
    parser.add_argument("--previous-reading", type=float)
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    parser.add_argument("--output", type=Path, default=ROOT.parent / "output")
    parser.add_argument("--calibrate", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.image.is_dir():
        image_paths = sorted(path for path in args.image.iterdir()
                             if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS)
    else:
        image_paths = [args.image]
    results: list[dict[str, Any]] = []
    try:
        config = load_config(args.config)
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        print(json.dumps({"success": False, "message": RETAKE_MESSAGE, "warnings": [str(exc)]}, indent=2))
        return 2
    for image_path in image_paths:
        try:
            item = process(image_path, config, args.output, args.previous_reading,
                           args.calibrate, separate_debug=len(image_paths) > 1)
        except (FileNotFoundError, ValueError, OSError, cv2.error) as exc:
            item = {"success": False, "reading_kwh": None, "raw_rows": [],
                    "kwh_indicator_active": None, "confidence": 0.0,
                    "warnings": [str(exc)], "message": RETAKE_MESSAGE}
        item["image_name"] = image_path.name
        results.append(item)
    if args.image.is_dir():
        captured = sum(item["success"] for item in results)
        result = {"success": bool(results) and captured == len(results),
                  "processed": len(results), "captured": captured,
                  "retake_required": len(results) - captured, "results": results}
        if not results:
            result["message"] = "No supported image files were found."
    else:
        result = results[0]
    print(json.dumps(result, indent=2))
    return 0 if result["success"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
