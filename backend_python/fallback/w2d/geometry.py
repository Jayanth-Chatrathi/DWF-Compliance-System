"""Heuristic geometry extraction from candidate W2D record payloads."""

from __future__ import annotations

import math
import re
import struct
from typing import Dict, List, Tuple

from .models import GeometryPrimitive, GeometryPrimitiveType, W2DRecord


ASCII_RE = re.compile(rb"[\x20-\x7e]{4,}")
UTF16_RE = re.compile(rb"(?:[\x20-\x7e]\x00){4,}")


def extract_coordinate_candidates(payload: bytes) -> Dict[str, List[List[float]]]:
    candidates: Dict[str, List[List[float]]] = {
        "double_le": _scan_coordinate_pairs(payload, 8, "<d"),
        "float_le": _scan_coordinate_pairs(payload, 4, "<f"),
    }
    return candidates


def extract_text_candidates(payload: bytes) -> Dict[str, List[str]]:
    ascii_strings = [match.group(0).decode("ascii", errors="ignore") for match in ASCII_RE.finditer(payload)]
    utf16_strings: List[str] = []
    for match in UTF16_RE.finditer(payload):
        try:
            utf16_strings.append(match.group(0).decode("utf-16-le"))
        except UnicodeDecodeError:
            continue
    return {
        "ascii": ascii_strings[:10],
        "utf16": utf16_strings[:10],
    }


def primitive_from_record(record: W2DRecord) -> GeometryPrimitive:
    coordinate_candidates = extract_coordinate_candidates(record.payload_bytes)
    text_candidates = extract_text_candidates(record.payload_bytes)

    chosen_coordinates, encoding = _select_coordinates(coordinate_candidates)
    primitive_type = GeometryPrimitiveType.UNKNOWN
    if text_candidates["ascii"] or text_candidates["utf16"]:
        if not chosen_coordinates:
            primitive_type = GeometryPrimitiveType.TEXT
    elif len(chosen_coordinates) == 2 and record.payload_length in {16, 24, 32, 40}:
        primitive_type = GeometryPrimitiveType.LINE
    elif len(chosen_coordinates) > 2 and record.payload_length >= 24:
        primitive_type = GeometryPrimitiveType.POLYLINE

    return GeometryPrimitive(
        type=primitive_type,
        coordinates=chosen_coordinates,
        attributes={
            "coordinate_candidates": coordinate_candidates,
            "text_candidates": text_candidates,
            "selected_coordinate_encoding": encoding,
            "heuristic": "reverse_engineered_candidate",
        },
    )


def _select_coordinates(candidates: Dict[str, List[List[float]]]) -> Tuple[List[List[float]], str]:
    best_encoding = "none"
    best_values: List[List[float]] = []
    for encoding in ("double_le", "float_le"):
        values = candidates.get(encoding, [])
        if len(values) > len(best_values):
            best_encoding = encoding
            best_values = values
    return best_values, best_encoding


def _scan_coordinate_pairs(payload: bytes, width: int, fmt: str) -> List[List[float]]:
    pairs: List[List[float]] = []
    pair_size = width * 2
    if len(payload) < pair_size:
        return pairs

    for offset in range(0, len(payload) - pair_size + 1, pair_size):
        try:
            x = struct.unpack_from(fmt, payload, offset)[0]
            y = struct.unpack_from(fmt, payload, offset + width)[0]
        except struct.error:
            break
        if _is_plausible_number(x) and _is_plausible_number(y):
            pairs.append([round(float(x), 6), round(float(y), 6)])
        else:
            if pairs:
                break
    return pairs[:32]


def _is_plausible_number(value: float) -> bool:
    return math.isfinite(value) and abs(value) <= 1_000_000_000 and value == value