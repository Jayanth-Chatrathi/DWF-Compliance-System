"""Gemini (Google AI Studio) vision backend for reading certificate rasters into rules.

Uses the Generative Language REST API (no extra SDK) with structured JSON output at temperature 0,
so the same image yields the same extraction. Images are normalized to PNG (Gemini does not accept
BMP), and 429s (free-tier rate limits) are retried with exponential backoff.

Key resolution: GOOGLE_API_KEY / GEMINI_API_KEY env vars, GOOGLE_API_KEY_FILE, or a local
googleapi.txt. The key needs Generative Language API access (a standard AI Studio key).
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

import requests
from PIL import Image

LOGGER = logging.getLogger(__name__)

DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

_PROMPT = (
    "You are reading a scanned municipal building certificate from the Government of Sharjah "
    "(UAE), Department of Town Planning & Survey. It may be a 'planning conditions for the plot' "
    "certificate (Arabic: شروط التخطيط للقطعة), a plot/survey certificate, or neither. Read ALL "
    "Arabic and English text carefully and extract the fields; set 'kind' accordingly. "
    "For planning conditions extract: permitted_use (normalized english subset of "
    "commercial/office/residential), permitted_use_text, permitted_floors (ground/mezzanine/first/"
    "...), height_code (e.g. G+M+1), setback_side_m, setback_rear_m, setback_front_note, "
    "parking_mandatory (false if the text says parking is not mandatory), parking_note, "
    "mezzanine_residential_allowed, mezzanine_uses, and conditions (each numbered condition, "
    "translated to concise English). For a plot certificate extract: plot_no (the plot number "
    "labelled رقم القطعة, e.g. 9903 - NOT the survey/ownership fraction), survey_no (the ملك "
    "fraction such as 86/7971), zone, area_sqm, dimensions_m(front,side), owner (english "
    "transliteration), road_width_m (the width of the road the plot fronts onto; roads are "
    "labelled along the plot boundary in the site sketch as طريق or شارع followed by a number in "
    "metres), commercial_corridor_width_m, reference, issued_date. All distances in metres. "
    "If the image is neither certificate, set kind='other' and leave the rest empty. "
    "Return ONE JSON object with these keys (omit any that do not apply): kind "
    "('planning_conditions'|'plot_certificate'|'other'), plot_no, survey_no, "
    "zone (english transliteration, e.g. \"Muzeira'a / Al Rahmaniya\"), area_sqm, "
    "dimensions_m{front,side}, owner, road_width_m, commercial_corridor_width_m, permitted_use[], "
    "permitted_use_text, permitted_floors[], height_code, setback_side_m, setback_rear_m, "
    "setback_front_note, parking_mandatory, parking_note, mezzanine_residential_allowed, "
    "mezzanine_uses[], conditions[], reference, issued_date."
)

# Documented output contract. NOT sent as responseSchema (slow on gemini-3.x); the prompt pins the
# same shape and we validate/normalize the returned JSON ourselves.
_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["planning_conditions", "plot_certificate", "other"]},
        "plot_no": {"type": "string"}, "survey_no": {"type": "string"}, "zone": {"type": "string"},
        "area_sqm": {"type": "number"},
        "dimensions_m": {"type": "object", "properties": {"front": {"type": "number"}, "side": {"type": "number"}}},
        "owner": {"type": "string"}, "road_width_m": {"type": "number"}, "commercial_corridor_width_m": {"type": "number"},
        "permitted_use": {"type": "array", "items": {"type": "string"}}, "permitted_use_text": {"type": "string"},
        "permitted_floors": {"type": "array", "items": {"type": "string"}}, "height_code": {"type": "string"},
        "setback_side_m": {"type": "number"}, "setback_rear_m": {"type": "number"}, "setback_front_note": {"type": "string"},
        "parking_mandatory": {"type": "boolean"}, "parking_note": {"type": "string"},
        "mezzanine_residential_allowed": {"type": "boolean"}, "mezzanine_uses": {"type": "array", "items": {"type": "string"}},
        "conditions": {"type": "array", "items": {"type": "string"}},
        "reference": {"type": "string"}, "issued_date": {"type": "string"},
    },
    "required": ["kind"],
}

_EMPTY = (None, "", [], {})


def _thinking_config(model: str) -> Dict[str, Any]:
    """Minimize 'thinking' latency, using the right knob per model family.

    Gemini 3.x uses thinkingLevel ('low'/'high'); passing 2.5-era thinkingBudget to a 3.x model is
    silently ignored, leaving it at full thinking (100s+ on a structured vision extraction). 2.x uses
    thinkingBudget (0 disables).
    """
    if "gemini-3" in model or "gemini-omni" in model:
        return {"thinkingLevel": "low"}
    return {"thinkingBudget": 0}


class GeminiError(RuntimeError):
    """Raised for auth/rate-limit/response failures."""


def resolve_key() -> str:
    for var in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "GOOGLE_AI_STUDIO_API_KEY"):
        val = os.environ.get(var)
        if val:
            return val.strip()
    candidates = [os.environ.get("GOOGLE_API_KEY_FILE"),
                  os.path.join(os.getcwd(), "googleapi.txt"),
                  os.path.expanduser(r"~/OneDrive/Documents/googleapi.txt")]
    for c in candidates:
        if c and Path(c).exists():
            return Path(c).read_text(encoding="utf-8").strip()
    raise GeminiError("No Google API key. Set GOOGLE_API_KEY / GEMINI_API_KEY, or provide googleapi.txt.")


_MAX_DIM = 2048  # certificates stay legible; keeps upload/latency/tokens down (Gemini rejects BMP)


def _png_b64(image_path: Path) -> str:
    """Load any raster (PNG/BMP/TIFF/JPEG), downscale to <= _MAX_DIM, return base64 PNG."""
    with Image.open(image_path) as im:
        im = im.convert("RGB")
        if max(im.size) > _MAX_DIM:
            im.thumbnail((_MAX_DIM, _MAX_DIM))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _post_with_retry(url: str, body: dict, timeout: int, max_retries: int) -> dict:
    delay = 2.0
    for attempt in range(max_retries):
        try:
            resp = requests.post(url, json=body, timeout=timeout)
        except requests.exceptions.RequestException as exc:
            if attempt < max_retries - 1:
                LOGGER.warning("Gemini request error (%s); retrying in %.0fs", type(exc).__name__, delay)
                time.sleep(delay)
                delay *= 2
                continue
            raise GeminiError(f"Gemini request failed after {max_retries} attempts: {exc}") from exc
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code in (429, 503) and attempt < max_retries - 1:
            LOGGER.warning("Gemini %s (free-tier limit); backing off %.0fs", resp.status_code, delay)
            time.sleep(delay)
            delay *= 2
            continue
        raise GeminiError(f"Gemini HTTP {resp.status_code}: {resp.text[:300]}")
    raise GeminiError("Gemini retries exhausted")


def extract_entry(
    image_path: "Path | str",
    *,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    timeout: int = 90,
    max_retries: int = 2,
) -> Dict[str, Any]:
    """Read one certificate raster. Returns {'kind', 'fields', 'model', 'backend'}.

    'kind' is 'planning_conditions', 'plot_certificate', or 'other' (image is neither).
    """
    api_key = api_key or resolve_key()
    model = model or DEFAULT_MODEL
    body = {
        "contents": [{"parts": [
            {"text": _PROMPT},
            {"inline_data": {"mime_type": "image/png", "data": _png_b64(Path(image_path))}},
        ]}],
        "generationConfig": {
            "temperature": 0,
            # JSON mime type + an explicit key list in the prompt, NOT responseSchema: schema-
            # constrained decoding of a large object is pathologically slow on gemini-3.x-flash-lite
            # (46s vs 3.8s for the same certificate). The shape is documented in _SCHEMA below.
            "responseMimeType": "application/json",
            "thinkingConfig": _thinking_config(model),
        },
    }
    url = _ENDPOINT.format(model=model) + f"?key={api_key}"
    data = _post_with_retry(url, body, timeout, max_retries)

    candidates = data.get("candidates") or []
    if not candidates:
        LOGGER.warning("Gemini returned no candidates for %s (treating as 'other')", Path(image_path).name)
        return {"kind": "other", "fields": {}, "model": model, "backend": "gemini"}
    parts = candidates[0].get("content", {}).get("parts") or []
    text = next((p["text"] for p in parts if "text" in p), None)
    if not text:
        return {"kind": "other", "fields": {}, "model": model, "backend": "gemini"}

    flat = json.loads(text)
    kind = flat.pop("kind", "other")
    fields = {k: v for k, v in flat.items() if v not in _EMPTY}
    return {"kind": kind, "fields": fields, "model": model, "backend": "gemini"}
