"""Business-rule validation for cumulative kWh readings."""
from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Any


@dataclass
class ValidationResult:
    valid: bool
    warnings: list[str]
    score: float


def validate_reading(raw: str, value: float | None, previous: float | None, config: dict[str, Any]) -> ValidationResult:
    warnings: list[str] = []
    if "?" in raw:
        warnings.append("Unknown digit(s) in OCR output")
    if not re.fullmatch(r"\d+(?:\.\d+)?", raw):
        warnings.append("Malformed numeric format")
    digit_count = sum(c.isdigit() for c in raw)
    expected_counts = config.get("expected_digit_counts")
    expected = config.get("expected_digit_count")
    if expected_counts is not None and digit_count not in expected_counts:
        warnings.append(f"Expected one of {expected_counts} digits, found {digit_count}")
    elif expected_counts is None and expected is not None and digit_count != expected:
        warnings.append(f"Expected {expected} digits, found {digit_count}")
    if value is not None:
        if not config["value_min"] <= value <= config["value_max"]:
            warnings.append("Reading outside configured range")
        if previous is not None and value < previous:
            warnings.append("Reading is lower than previous cumulative reading")
        if previous is not None and value-previous > config["max_increase"]:
            warnings.append("Increase exceeds configured maximum")
    valid = value is not None and not warnings
    return ValidationResult(valid, warnings, max(0.0, 1.0-0.2*len(warnings)))
