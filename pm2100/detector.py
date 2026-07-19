"""Display localization and perspective correction."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import cv2
import numpy as np


@dataclass
class DisplayDetection:
    crop: np.ndarray
    corners: np.ndarray
    automatic: bool


def normalized_roi(image: np.ndarray, roi: list[float]) -> tuple[int, int, int, int]:
    """Convert normalized [x1,y1,x2,y2] into clipped pixel coordinates."""
    h, w = image.shape[:2]
    x1, y1, x2, y2 = roi
    return (max(0, int(x1*w)), max(0, int(y1*h)), min(w, int(x2*w)), min(h, int(y2*h)))


def order_points(points: np.ndarray) -> np.ndarray:
    pts = points.reshape(4, 2).astype(np.float32)
    sums, diffs = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(sums)], pts[np.argmin(diffs)], pts[np.argmax(sums)], pts[np.argmax(diffs)]], dtype=np.float32)


def four_point_transform(image: np.ndarray, points: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    src = order_points(points)
    width, height = size
    dst = np.array([[0,0],[width-1,0],[width-1,height-1],[0,height-1]], np.float32)
    return cv2.warpPerspective(image, cv2.getPerspectiveTransform(src, dst), (width, height))


def _display_from_leds(image: np.ndarray) -> np.ndarray | None:
    """Estimate the display from bright red LED segments across camera layouts."""
    h, w = image.shape[:2]
    blurred = cv2.GaussianBlur(image, (5, 5), 0)
    blue, green, red = cv2.split(blurred)
    dominance = np.clip(
        red.astype(np.int16) - np.maximum(green, blue).astype(np.int16), 0, 255
    ).astype(np.uint8)
    _, mask = cv2.threshold(dominance, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    minimum_area = max(60, int(h * w * 0.000015))
    boxes: list[tuple[int, int, int, int]] = []
    for index in range(1, count):
        x, y, cw, ch, area = stats[index]
        center_x, center_y = (x + cw / 2) / w, (y + ch / 2) / h
        if (area >= minimum_area and 0.12 <= center_x <= 0.88 and
                0.10 <= center_y <= 0.62 and ch >= h * 0.012):
            boxes.append((x, y, cw, ch))
    if len(boxes) < 3:
        return None
    left = min(x for x, _, _, _ in boxes)
    top = min(y for _, y, _, _ in boxes)
    right = max(x + cw for x, _, cw, _ in boxes)
    bottom = max(y + ch for _, y, _, ch in boxes)
    span_w, span_h = right - left, bottom - top
    if span_w < w * 0.15 or span_h < h * 0.12:
        return None
    pad_x, pad_y = int(span_w * 0.18), int(span_h * 0.10)
    left, right = max(0, left - pad_x), min(w - 1, right + pad_x)
    top, bottom = max(0, top - pad_y), min(h - 1, bottom + pad_y)
    return np.array([[left, top], [right, top], [right, bottom], [left, bottom]], np.float32)


def detect_display(image: np.ndarray, config: dict[str, Any]) -> DisplayDetection:
    """Find a dark rectangular display, falling back to configured normalized ROI."""
    h, w = image.shape[:2]
    scale = min(1.0, 1200.0 / max(h, w))
    small = cv2.resize(image, None, fx=scale, fy=scale) if scale < 1 else image.copy()
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (7, 7), 0)
    _, dark = cv2.threshold(gray, 90, 255, cv2.THRESH_BINARY_INV)
    contours, _ = cv2.findContours(dark, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates: list[tuple[float, np.ndarray]] = []
    image_area = small.shape[0] * small.shape[1]
    for contour in contours:
        area = cv2.contourArea(contour)
        if not 0.03 * image_area <= area <= 0.45 * image_area:
            continue
        perimeter = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.025 * perimeter, True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            x, y, cw, ch = cv2.boundingRect(approx)
            aspect = cw / max(ch, 1)
            if 0.5 <= aspect <= 1.5:
                candidates.append((area, approx.astype(np.float32) / scale))
    if candidates:
        corners = max(candidates, key=lambda item: item[0])[1]
        crop = four_point_transform(image, corners, tuple(config["display_size"]))
        return DisplayDetection(crop, corners, True)
    if config.get("led_display_detection", False):
        led_corners = _display_from_leds(image)
        if led_corners is not None:
            crop = four_point_transform(image, led_corners, tuple(config["display_size"]))
            return DisplayDetection(crop, led_corners, True)
    x1, y1, x2, y2 = normalized_roi(image, config["display_roi"])
    if x2 <= x1 or y2 <= y1:
        raise ValueError("Configured display ROI is empty")
    corners = np.array([[x1,y1],[x2,y1],[x2,y2],[x1,y2]], np.float32)
    return DisplayDetection(image[y1:y2, x1:x2].copy(), corners, False)
