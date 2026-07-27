"""Extract PlanningRules from certificate raster images (content-addressed, pluggable).

Backends
--------
- 'cache'   (default): read committed seed extractions under guidelines/seeded/<sha16>.json,
            plus any runtime cache under `cache_dir/<sha>.json`. Deterministic, no network.
- 'openai' | 'anthropic' | 'tesseract': live vision/OCR — interface is ready but not wired
            (raises NotImplementedError with the exact contract to implement). Results should
            be written to `cache_dir/<sha>.json` so subsequent runs are deterministic.

Each raster resolves to at most one entry of the form:
    {"kind": "planning_conditions" | "plot_certificate", "fields": {...}}
The planning-conditions certificate is required; the plot certificate is optional (enriches
plot facts). See guidelines/seeded/*.json for the field schema.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Dict, List, Optional

from .models import PlanningRules, PlotInfo

LOGGER = logging.getLogger(__name__)

SEED_DIR = Path(__file__).parent / "seeded"
_SUPPORTED_BACKENDS = ("cache", "gemini", "openai", "anthropic", "tesseract")


class GuidelineExtractionError(RuntimeError):
    """Raised when no planning-conditions certificate can be resolved."""


_FLOAT_KEYS = {"area_sqm", "road_width_m", "commercial_corridor_width_m", "setback_side_m", "setback_rear_m"}
_BOOL_KEYS = {"parking_mandatory", "mezzanine_residential_allowed"}


def _to_float(v: object) -> Optional[float]:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").strip().split()[0])
    except (ValueError, IndexError):
        return None


def _to_bool(v: object) -> Optional[bool]:
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("true", "yes", "1")
    return None


def _coerce_fields(fields: dict) -> dict:
    """Normalize types from any backend (a schema-less LLM may return numbers as strings)."""
    out = dict(fields)
    for k in _FLOAT_KEYS:
        if k in out:
            out[k] = _to_float(out[k])
    for k in _BOOL_KEYS:
        if k in out:
            out[k] = _to_bool(out[k])
    dm = out.get("dimensions_m")
    if isinstance(dm, dict):
        out["dimensions_m"] = {k: val for k, val in ((k, _to_float(v)) for k, v in dm.items()) if val is not None}
    return out


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _load_entry(sha: str, cache_dir: Optional[Path], use_seeds: bool = True) -> Optional[dict]:
    if cache_dir:
        runtime = Path(cache_dir) / f"{sha}.json"
        if runtime.exists():
            return json.loads(runtime.read_text(encoding="utf-8"))
    if use_seeds:
        seed = SEED_DIR / f"{sha[:16]}.json"
        if seed.exists():
            return json.loads(seed.read_text(encoding="utf-8"))
    return None


def _cache_entry(image: Path, entry: dict, cache_dir: Optional[Path]) -> None:
    """Persist a live-extracted entry (including 'other' negatives) so re-runs make no API calls."""
    if not cache_dir:
        return
    sha = _sha256(image)
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    (Path(cache_dir) / f"{sha}.json").write_text(
        json.dumps({"image_sha256": sha, **entry}, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _live_extract(image: Path, backend: str, cache_dir: Optional[Path]) -> Optional[dict]:
    if backend == "gemini":
        from .gemini import extract_entry
        entry = extract_entry(image)
        _cache_entry(image, entry, cache_dir)
        return entry
    raise NotImplementedError(
        f"Live '{backend}' guideline extraction is not wired yet. Use backend='gemini' (implemented via "
        f"guidelines/gemini.py), or implement '{backend}' here to read {image.name} and return "
        "{'kind': ..., 'fields': {...}} matching guidelines/seeded/*.json."
    )


def extract_planning_rules(
    rasters: List[Path],
    *,
    backend: str = "cache",
    cache_dir: Optional[Path] = None,
) -> PlanningRules:
    """Resolve the plot's PlanningRules from its certificate rasters."""
    if backend not in _SUPPORTED_BACKENDS:
        raise GuidelineExtractionError(f"Unknown backend {backend!r}; expected one of {_SUPPORTED_BACKENDS}")

    # Live backends ignore committed seeds (they should actually run), but still reuse the runtime
    # cache so repeated runs make no API calls. The offline 'cache' backend uses the seeds.
    use_seeds = backend == "cache"
    rasters = list(rasters)
    found: Dict[str, dict] = {}
    images_used: List[dict] = []
    for raster in rasters:
        raster = Path(raster)
        sha = _sha256(raster)
        entry = _load_entry(sha, cache_dir, use_seeds)
        if entry is None and backend != "cache":
            entry = _live_extract(raster, backend, cache_dir)
        if not entry:
            continue
        kind = entry.get("kind")
        if kind in ("planning_conditions", "plot_certificate"):
            found[kind] = _coerce_fields(entry.get("fields", {}))
            images_used.append({"file": raster.name, "sha256": sha, "kind": kind})
            LOGGER.info("Recognized %s certificate: %s", kind, raster.name)
        if "planning_conditions" in found and "plot_certificate" in found:
            break  # both certs found — stop early (saves API calls on live backends)

    if "planning_conditions" not in found:
        raise GuidelineExtractionError(
            f"No planning-conditions certificate recognized among {len(rasters)} guideline raster(s). "
            "A source .dwg usually carries only low-resolution OLE cert previews, not OCR-able rasters "
            "— supply the plotted .dwf (or a high-res cert image) via --guidelines / guidelines_path, "
            "run with --backend gemini, or seed guidelines/seeded/<sha16>.json."
        )

    return _build_rules(found, backend, images_used)


def _build_rules(found: Dict[str, dict], backend: str, images_used: List[dict]) -> PlanningRules:
    pc = found["planning_conditions"]
    pf = found.get("plot_certificate", {})

    plot = PlotInfo(
        plot_no=pf.get("plot_no") or pc.get("plot_no", ""),
        survey_no=pf.get("survey_no", ""),
        zone=pf.get("zone") or pc.get("zone", ""),
        area_sqm=pf.get("area_sqm"),
        dimensions_m=pf.get("dimensions_m", {}) or {},
        owner=pf.get("owner", ""),
        road_width_m=pf.get("road_width_m"),
        commercial_corridor_width_m=pf.get("commercial_corridor_width_m"),
        scale=pf.get("scale", ""),
        issued_date=pf.get("issued_date", ""),
        reference=pf.get("reference", ""),
    )

    return PlanningRules(
        plot=plot,
        permitted_use=list(pc.get("permitted_use", [])),
        permitted_use_text=pc.get("permitted_use_text", ""),
        permitted_floors=list(pc.get("permitted_floors", [])),
        height_code=pc.get("height_code", ""),
        setback_side_m=pc.get("setback_side_m"),
        setback_rear_m=pc.get("setback_rear_m"),
        setback_front_note=pc.get("setback_front_note", ""),
        parking_mandatory=pc.get("parking_mandatory"),
        parking_note=pc.get("parking_note", ""),
        mezzanine_residential_allowed=pc.get("mezzanine_residential_allowed"),
        mezzanine_uses=list(pc.get("mezzanine_uses", [])),
        conditions=list(pc.get("conditions", [])),
        validity_months=pc.get("validity_months"),
        source={
            "backend": backend,
            "language": pc.get("language", "ar"),
            "images": images_used,
            "extracted_at": pc.get("extracted_at", ""),
        },
    )
