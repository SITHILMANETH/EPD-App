"""Red extraction, cleanup, and row segmentation."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any
import cv2
import numpy as np


@dataclass
class RowsResult:
    bounds: list[tuple[int, int]]
    quality: float
    used_fallback: bool


def red_mask(image: np.ndarray, config: dict[str, Any]) -> np.ndarray:
    blurred = cv2.GaussianBlur(image, (3, 3), 0)
    hsv = cv2.cvtColor(blurred, cv2.COLOR_BGR2HSV)
    mask = cv2.bitwise_or(cv2.inRange(hsv, np.array(config["hsv_lower_red_1"]), np.array(config["hsv_upper_red_1"])),
                         cv2.inRange(hsv, np.array(config["hsv_lower_red_2"]), np.array(config["hsv_upper_red_2"])))
    if config.get("adaptive_red_dominance", True):
        # Suppress red-tinted glass and reflections. Illuminated LED segments
        # have a much stronger red channel than both green and blue; an Otsu
        # threshold adapts this separation for each exposure.
        blue, green, red = cv2.split(blurred)
        dominance = np.clip(
            red.astype(np.int16) - np.maximum(green, blue).astype(np.int16), 0, 255
        ).astype(np.uint8)
        otsu_value, dominance_mask = cv2.threshold(
            dominance, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
        )
        minimum = int(config.get("minimum_red_dominance", 28))
        if otsu_value < minimum:
            _, dominance_mask = cv2.threshold(dominance, minimum, 255, cv2.THRESH_BINARY)
        mask = cv2.bitwise_and(mask, dominance_mask)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones(config["morph_close"], np.uint8))
    mask = cv2.dilate(mask, np.ones(config["dilation"], np.uint8), iterations=1)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    clean = np.zeros_like(mask)
    for label in range(1, count):
        if stats[label, cv2.CC_STAT_AREA] >= config["min_component_area"]:
            clean[labels == label] = 255
    return clean


def _runs(active: np.ndarray) -> list[tuple[int, int]]:
    padded = np.pad(active.astype(np.int8), (1, 1))
    changes = np.diff(padded)
    return list(zip(np.where(changes == 1)[0], np.where(changes == -1)[0]))


def find_rows(mask: np.ndarray, config: dict[str, Any]) -> RowsResult:
    """Locate three row bands from a smoothed vertical red-pixel projection."""
    projection = np.count_nonzero(mask, axis=1).astype(np.float32)
    kernel = max(9, mask.shape[0] // 40) | 1
    smooth = cv2.GaussianBlur(projection[:, None], (1, kernel), 0).ravel()
    active = smooth > mask.shape[1] * config["row_projection_min_fraction"]
    runs = [(a, b) for a, b in _runs(active) if b-a > mask.shape[0]*0.05]
    if len(runs) >= 3:
        runs = sorted(sorted(runs, key=lambda r: r[1]-r[0], reverse=True)[:3])
        margin = max(3, mask.shape[0] // 80)
        bounds = [(max(0,a-margin), min(mask.shape[0],b+margin)) for a,b in runs]
        coverage = sum(b-a for a,b in bounds) / mask.shape[0]
        return RowsResult(bounds, min(1.0, 0.7 + 0.3*coverage), False)
    h = mask.shape[0]
    return RowsResult([(int(a*h), int(b*h)) for a,b in config["fallback_rows"]], 0.55, True)
