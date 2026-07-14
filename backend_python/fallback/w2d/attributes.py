"""Attribute-record detection for Phase 14 W2D state machine.

Examines raw decoded records for structural patterns that indicate
state-change events in the W2D stream.

No Autodesk documentation is assumed.
All detections are evidence-based and labelled with a confidence level.
"""

from __future__ import annotations

import re
import struct
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


class AttributeType(str, Enum):
    LAYER_CHANGE          = "LAYER_CHANGE"
    COLOR_CHANGE          = "COLOR_CHANGE"
    LINE_STYLE_CHANGE     = "LINE_STYLE_CHANGE"
    TRANSFORM_CHANGE      = "TRANSFORM_CHANGE"
    VISIBILITY_CHANGE     = "VISIBILITY_CHANGE"
    FILL_COLOR_CHANGE     = "FILL_COLOR_CHANGE"
    FONT_DEFINITION       = "FONT_DEFINITION"
    RESOURCE_BLOCK        = "RESOURCE_BLOCK"
    HEADER_EXTENSION      = "HEADER_EXTENSION"
    ATTRIBUTE_UNKNOWN     = "ATTRIBUTE_UNKNOWN"
    GEOMETRY              = "GEOMETRY"


# ── compiled patterns ────────────────────────────────────────────────────────

_PAREN_EXPR_RE   = re.compile(rb"\(([A-Za-z][A-Za-z0-9_]*)\s+")
_FONT_EXT_RE     = re.compile(rb"\(FontExtension\s+")
_UNITS_RE        = re.compile(rb"\(Units\s+'([^']*)'\s+")
_EMBED_RE        = re.compile(rb"\(Embed\s+'([^']*)'\s+'([^']*)'\s+'([^']*)'")
_LAYER_NAME_RE   = re.compile(
    r"^[A-Z][A-Z0-9_\-]{1,20}$"         # AIA/ISO layer naming convention
    r"|^[a-zA-Z][a-zA-Z0-9_\-]{1,30}$", # generic
    re.IGNORECASE,
)
# AutoCAD color table: u8 index (0–255) or 0x00RRGGBB u32
_RGB_RE          = re.compile(rb"^[\x00\x01][\x00-\xff][\x00-\xff][\x00-\xff]$")


def detect_attribute(
    record: Dict[str, Any],
    payload: bytes,
) -> Tuple[AttributeType, Dict[str, Any], List[str]]:
    """Classify a record as an attribute/state event or GEOMETRY.

    Args:
        record: decoded record dict
        payload: the bytes of the payload (already decoded from hex)

    Returns:
        (AttributeType, state_updates_dict, evidence_list)
    """
    rtype = record.get("type", "UNKNOWN")
    length = record.get("payload_length", len(payload))

    # Geometry types are already typed by the decoder
    if rtype in ("LINE", "POLYLINE", "TEXT", "POINT"):
        return AttributeType.GEOMETRY, {}, [f"decoder_typed_{rtype.lower()}"]

    # ── resource / definition blocks ──────────────────────────────────────
    if length > 32:
        result, updates, evidence = _try_resource_block(payload)
        if result != AttributeType.ATTRIBUTE_UNKNOWN:
            return result, updates, evidence

    # ── small state-change records ────────────────────────────────────────
    if length == 4:
        result, updates, evidence = _try_4byte_attribute(payload)
        if result != AttributeType.ATTRIBUTE_UNKNOWN:
            return result, updates, evidence

    if length == 8:
        result, updates, evidence = _try_8byte_attribute(payload)
        if result != AttributeType.ATTRIBUTE_UNKNOWN:
            return result, updates, evidence

    if length in (1, 2):
        return AttributeType.ATTRIBUTE_UNKNOWN, {}, ["tiny_payload_style_candidate"]

    return AttributeType.ATTRIBUTE_UNKNOWN, {}, [f"unclassified_unknown_{length}b"]


# ── resource block parsing ────────────────────────────────────────────────────

def _try_resource_block(
    payload: bytes,
) -> Tuple[AttributeType, Dict[str, Any], List[str]]:
    updates: Dict[str, Any] = {}
    evidence: List[str] = []

    # Font definition block
    if _FONT_EXT_RE.search(payload):
        fonts = re.findall(rb"'([^']{3,})'", payload)
        font_names = [f.decode("ascii", errors="ignore") for f in fonts[:3]]
        evidence.append(f"font_extension_block:{font_names[:1]}")
        return AttributeType.FONT_DEFINITION, {"font_names": font_names}, evidence

    # Units / coordinate system header extension
    m = _UNITS_RE.search(payload)
    if m:
        units_str = m.group(1).decode("ascii", errors="ignore")
        updates["units"] = units_str or None
        evidence.append(f"units_declaration:{units_str!r}")
        # Also try to extract Embed (source application / filename)
        em = _EMBED_RE.search(payload)
        if em:
            mime    = em.group(1).decode("ascii", errors="ignore")
            app_str = em.group(2).decode("ascii", errors="ignore")
            file_str = em.group(3).decode("ascii", errors="ignore")
            updates["source_application"] = app_str[:80] if app_str else None
            updates["source_filename"]    = file_str[:120] if file_str else None
            evidence.append(f"embed_source:{app_str[:40]!r}")
        return AttributeType.HEADER_EXTENSION, updates, evidence

    # Generic parenthesized expression block
    top_keywords = [m.group(1).decode("ascii", errors="ignore")
                    for m in _PAREN_EXPR_RE.finditer(payload)]
    if top_keywords:
        evidence.append(f"paren_block_keywords:{top_keywords[:4]}")
        # Scan for layer-name-like quoted strings
        quoted = re.findall(rb"'([A-Z][A-Z0-9_\-]{1,30})'", payload)
        layer_candidates = [q.decode("ascii", errors="ignore") for q in quoted
                            if _LAYER_NAME_RE.match(q.decode("ascii", errors="ignore"))]
        if layer_candidates:
            updates["layer"] = layer_candidates[0]
            evidence.append(f"layer_candidate_in_paren_block:{layer_candidates[0]!r}")
            return AttributeType.LAYER_CHANGE, updates, evidence
        return AttributeType.RESOURCE_BLOCK, updates, evidence

    return AttributeType.ATTRIBUTE_UNKNOWN, {}, []


# ── small payload patterns ────────────────────────────────────────────────────

def _try_4byte_attribute(
    payload: bytes,
) -> Tuple[AttributeType, Dict[str, Any], List[str]]:
    # All-zero → likely padding / reset
    if payload == b"\x00\x00\x00\x00":
        return AttributeType.ATTRIBUTE_UNKNOWN, {}, ["zero_4byte_padding"]

    # Possible RGBA color: check if bytes are plausible color components
    b0, b1, b2, b3 = payload
    if b3 == 0 and b0 < 4 and b1 < 256 and b2 < 256:
        # Little-endian ARGB pattern
        hex_color = f"#{b0:02X}{b1:02X}{b2:02X}"
        return AttributeType.COLOR_CHANGE, {"color": hex_color}, [f"4byte_argb_candidate:{hex_color}"]

    # Single-byte ASCII style code + padding
    if b1 == 0 and b2 == 0 and b3 == 0 and 0x20 <= b0 <= 0x7E:
        char = chr(b0)
        return AttributeType.ATTRIBUTE_UNKNOWN, {}, [f"4byte_single_ascii:{char!r}"]

    # i16 coordinate pair: values in ±32768 range with typical drawing magnitudes
    x = struct.unpack_from("<h", payload, 0)[0]
    y = struct.unpack_from("<h", payload, 2)[0]
    if abs(x) > 200 or abs(y) > 200:
        # Likely a 2D delta offset, not a style code
        return AttributeType.ATTRIBUTE_UNKNOWN, {}, ["4byte_int16_pair_delta"]

    return AttributeType.ATTRIBUTE_UNKNOWN, {}, ["4byte_unclassified"]


def _try_8byte_attribute(
    payload: bytes,
) -> Tuple[AttributeType, Dict[str, Any], List[str]]:
    # 8-byte ARGB + extra = possible color + style combo
    if payload[4:] == b"\x00\x00\x00\x00":
        return _try_4byte_attribute(payload[:4])

    # Line-style index: 2-byte value with rest zero/flags
    if payload[2:] in (b"\x00\x00\x00\x00\x00\x00", b"\x01\x00\x00\x00\x00\x00"):
        style_idx = struct.unpack_from("<H", payload, 0)[0]
        return AttributeType.LINE_STYLE_CHANGE, {}, [f"8byte_style_index_candidate:{style_idx}"]

    return AttributeType.ATTRIBUTE_UNKNOWN, {}, ["8byte_unclassified"]


# ── header text extraction ────────────────────────────────────────────────────

def extract_header_state(header_ascii: str) -> Dict[str, Any]:
    """Parse the W2D text header string for state fields."""
    updates: Dict[str, Any] = {}

    m = re.search(r"\(W2D V([^\)]+)\)", header_ascii)
    if m:
        updates["w2d_version"] = m.group(1)

    m = re.search(r"\(Units\s+'([^']*)'", header_ascii)
    if m:
        updates["units"] = m.group(1) or None

    m = re.search(r"\(Embed\s+'([^']*)'\s+'([^']*)'\s+'([^']*)'", header_ascii)
    if m:
        updates["source_application"] = m.group(2)[:80] if m.group(2) else None
        updates["source_filename"]     = m.group(3)[:120] if m.group(3) else None

    return updates
