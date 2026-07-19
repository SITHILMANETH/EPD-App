"""Connected-digit extraction and deterministic seven-segment recognition."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any
import cv2
import numpy as np

SEGMENT_DIGITS: dict[tuple[int, ...], str] = {
    (1,1,1,1,1,1,0): "0", (0,1,1,0,0,0,0): "1",
    (1,1,0,1,1,0,1): "2", (1,1,1,1,0,0,1): "3",
    (0,1,1,0,0,1,1): "4", (1,0,1,1,0,1,1): "5",
    (1,0,1,1,1,1,1): "6", (1,1,1,0,0,0,0): "7",
    (1,1,1,1,1,1,1): "8", (1,1,1,1,0,1,1): "9",
}


@dataclass
class Glyph:
    text: str
    box: tuple[int, int, int, int]
    confidence: float
    normalized: np.ndarray
    ratios: list[float]


def tuple_to_digit(state: tuple[int, ...]) -> str:
    return SEGMENT_DIGITS.get(state, "?")


def recognize_digit(mask: np.ndarray, config: dict[str, Any]) -> tuple[str, float, list[float], np.ndarray]:
    normalized = cv2.resize(mask, (100, 180), interpolation=cv2.INTER_NEAREST)
    ratios: list[float] = []
    for x1,y1,x2,y2 in config["segment_regions"]:
        region = normalized[int(y1*180):int(y2*180), int(x1*100):int(x2*100)]
        ratios.append(float(np.count_nonzero(region)) / max(1, region.size))
    threshold = float(config["segment_on_threshold"])
    if config.get("adaptive_segment_threshold", False):
        # Seven-segment cells normally form two clear populations (lit/unlit).
        # Put the threshold at the largest gap instead of relying on one value
        # for every camera, exposure and display row.
        ordered = sorted(ratios)
        gaps = [ordered[i + 1] - ordered[i] for i in range(6)]
        split = int(np.argmax(gaps))
        adaptive = (ordered[split] + ordered[split + 1]) / 2.0
        lo, hi = config.get("adaptive_threshold_range", [0.18, 0.72])
        threshold = float(np.clip(adaptive, lo, hi))
    state = tuple(int(r >= threshold) for r in ratios)
    digit = tuple_to_digit(state)
    margins = [min(1.0, abs(r-threshold) / max(threshold, 1-threshold)) for r in ratios]
    confidence = float(np.mean(margins))
    if digit == "?":
        # Glare can make one lit segment much weaker than the other six. Rank
        # all templates by whether their weakest ON sample still exceeds their
        # strongest OFF sample; this is exposure-independent.
        ranked: list[tuple[float, str]] = []
        for known, value in SEGMENT_DIGITS.items():
            on = [ratio for ratio, active in zip(ratios, known) if active]
            off = [ratio for ratio, active in zip(ratios, known) if not active]
            separation = min(on) - max(off) if off else min(on) - min(ratios) * 0.5
            ranked.append((separation, value))
        separation, ranked_digit = max(ranked)
        if separation >= config.get("minimum_segment_separation", 0.035):
            digit = ranked_digit
            confidence = min(0.9, 0.45 + separation * 2.0)
            return digit, confidence, ratios, normalized
        # Permit a single segment-state error, but report reduced confidence.
        distances = [(sum(a != b for a,b in zip(state, known)), value) for known,value in SEGMENT_DIGITS.items()]
        distance, nearest = min(distances)
        if distance == 1 and confidence >= 0.35:
            digit, confidence = nearest, confidence * 0.55
        else:
            confidence *= 0.25
    return digit, confidence, ratios, normalized


def fixed_digit_boxes(mask: np.ndarray, columns: list[list[float]]) -> list[tuple[int,int,int,int]]:
    """Return calibrated digit cells, tightened vertically around lit pixels."""
    height, width = mask.shape
    boxes: list[tuple[int,int,int,int]] = []
    for left_fraction, right_fraction in columns:
        left, right = int(left_fraction * width), int(right_fraction * width)
        cell = mask[:, left:right]
        # Ignore the bottom strip while finding horizontal digit bounds so a
        # decimal dot is not accidentally treated as part of the glyph.
        core = cell[:max(1, int(height * 0.82)), :]
        core_points = cv2.findNonZero(core)
        points = cv2.findNonZero(cell)
        if points is None:
            # Fixed layouts may contain unused leading cells (for example a
            # one-digit first row). Empty cells are not unknown digits.
            continue
        if core_points is not None:
            local_x, _, local_w, _ = cv2.boundingRect(core_points)
        else:
            local_x, local_w = 0, right-left
        horizontal_pad = max(2, int((right-left) * 0.025))
        local_left = max(0, local_x-horizontal_pad)
        local_right = min(right-left, local_x+local_w+horizontal_pad)
        glyph_points = cv2.findNonZero(cell[:, local_left:local_right])
        _, y, _, h = cv2.boundingRect(glyph_points)
        pad_y = max(2, int(height * 0.025))
        top, bottom = max(0, y-pad_y), min(height, y+h+pad_y)
        boxes.append((left+local_left, top, max(1, local_right-local_left), bottom-top))
    return boxes


def find_decimal_components(mask: np.ndarray, min_area: int) -> list[tuple[int,int,int,int]]:
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    boxes = []
    for i in range(1, count):
        x,y,w,h,area = stats[i]
        if min_area <= area and h <= mask.shape[0]*0.22 and w <= mask.shape[1]*0.15 and y+h > mask.shape[0]*0.65:
            boxes.append((x,y,w,h))
    return boxes


def find_digit_boxes(mask: np.ndarray, config: dict[str, Any]) -> list[tuple[int,int,int,int]]:
    """Find digit columns by projection, with component merging as fallback."""
    row_h, row_w = mask.shape
    projection = np.count_nonzero(mask, axis=0).astype(np.float32)
    smooth_width = max(3, row_h // 50) | 1
    smooth = cv2.GaussianBlur(projection[None, :], (smooth_width, 1), 0).ravel()
    active = smooth > row_h * 0.035
    changes = np.diff(np.pad(active.astype(np.int8), (1, 1)))
    runs = list(zip(np.where(changes == 1)[0], np.where(changes == -1)[0]))
    boxes: list[tuple[int,int,int,int]] = []
    expanded_runs: list[tuple[int, int]] = []
    target_width = row_h * 0.82
    for left, right in runs:
        width = right-left
        count = max(1, int(round(width/target_width)))
        if count == 1:
            expanded_runs.append((left, right))
            continue
        cuts = [left]
        for index in range(1, count):
            nominal = int(left + width*index/count)
            radius = max(5, int(width/count*0.18))
            lo, hi = max(cuts[-1]+5, nominal-radius), min(right-5, nominal+radius)
            cuts.append(lo + int(np.argmin(projection[lo:hi])))
        cuts.append(right)
        expanded_runs.extend(zip(cuts[:-1], cuts[1:]))
    for left, right in expanded_runs:
        if right-left < row_h*0.16:  # excludes decimal dots and noise
            continue
        points = cv2.findNonZero(mask[:, left:right])
        if points is None:
            continue
        x,y,w,h = cv2.boundingRect(points)
        x += left
        aspect = w/max(h,1)
        if h >= row_h*config["digit_min_height_fraction"] and config["digit_aspect_range"][0] <= aspect <= config["digit_aspect_range"][1]:
            boxes.append((x,y,w,h))
    if boxes:
        return sorted(boxes)

    kernel_w = max(3, int(row_h * config["digit_merge_gap_fraction"]))
    merged = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((max(3,row_h//18), kernel_w), np.uint8))
    merged = cv2.dilate(merged, np.ones((max(3,row_h//12), 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(merged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for contour in contours:
        x,y,w,h = cv2.boundingRect(contour)
        aspect = w/max(h,1)
        if h >= row_h*config["digit_min_height_fraction"] and config["digit_aspect_range"][0] <= aspect <= config["digit_aspect_range"][1]:
            boxes.append((x,y,w,h))
    return sorted(boxes)


def recognize_row(mask: np.ndarray, config: dict[str, Any], row_index: int | None = None) -> tuple[str, list[Glyph], float]:
    fixed = config.get("fixed_digit_columns", [])
    boxes = fixed_digit_boxes(mask, fixed[row_index]) if row_index is not None and row_index < len(fixed) else find_digit_boxes(mask, config)
    decimals = find_decimal_components(mask, config["min_component_area"])
    glyphs: list[Glyph] = []
    pieces: list[str] = []
    decimal_confidence = 1.0
    for index, (x,y,w,h) in enumerate(boxes):
        pad = 0 if fixed else max(2, int(h*0.08))
        crop = mask[max(0,y-pad):min(mask.shape[0],y+h+pad), max(0,x-pad):min(mask.shape[1],x+w+pad)]
        if fixed and w / max(h, 1) < config.get("one_max_aspect", 0.32):
            norm = cv2.resize(crop, (100, 180), interpolation=cv2.INTER_NEAREST)
            digit, confidence, ratios = "1", 0.95, [0.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0]
        else:
            digit, confidence, ratios, norm = recognize_digit(crop, config)
        pieces.append(digit)
        glyphs.append(Glyph(digit, (x,y,w,h), confidence, norm, ratios))
        right = x+w
        next_x = boxes[index+1][0] if index+1 < len(boxes) else mask.shape[1]
        candidates = [d for d in decimals if right-h*0.15 <= d[0] <= next_x and d[1] > y+h*0.65]
        if candidates:
            pieces.append(".")
            decimal_confidence = min(1.0, max(d[2]*d[3] for d in candidates)/(h*h*0.01))
    forced_decimal = config.get("decimal_after_by_row", {}).get(str(row_index))
    if forced_decimal is not None and "." not in pieces and 0 < int(forced_decimal) <= len(pieces):
        pieces.insert(int(forced_decimal), ".")
        decimal_confidence = 0.8
    return "".join(pieces), glyphs, decimal_confidence
