"""Reconstruct a cumulative reading from display rows."""
from __future__ import annotations
import re


def concatenate_rows(rows: list[str]) -> str:
    """Concatenate rows in display order, preserving one decimal point."""
    cleaned = [re.sub(r"[^0-9?.]", "", row.replace(" ", "")) for row in rows]
    return "".join(cleaned)


def parse_reading(rows: list[str]) -> tuple[str, float | None]:
    raw = concatenate_rows(rows)
    if "?" in raw or not re.fullmatch(r"\d+(?:\.\d+)?", raw):
        return raw, None
    try:
        return raw, float(raw)
    except ValueError:
        return raw, None
