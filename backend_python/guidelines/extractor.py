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
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional

from envvars import getenv

from .models import PlanningRules, PlotInfo

LOGGER = logging.getLogger(__name__)

SEED_DIR = Path(__file__).parent / "seeded"
_SUPPORTED_BACKENDS = ("cache", "gemini", "openai", "anthropic", "tesseract")
_DEFAULT_OCR_WORKERS = 4  # a DWG embeds at most a handful of certificates; no need for more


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
    rasters = [Path(r) for r in rasters]

    # Hashing/cache lookups are cheap and local; only the live extraction calls (network I/O) are
    # worth parallelizing. Resolve cache hits first, then fire off the misses concurrently — each
    # certificate is independent (see _select_plot_certificate for why all must still be collected
    # before any is chosen), so there is no correctness reason to read them one at a time.
    shas = [_sha256(raster) for raster in rasters]
    entries: List[Optional[dict]] = [_load_entry(sha, cache_dir, use_seeds) for sha in shas]

    if backend != "cache":
        pending = [i for i, entry in enumerate(entries) if entry is None]
        if pending:
            workers = min(len(pending), int(getenv("DWG_OCR_WORKERS", "") or _DEFAULT_OCR_WORKERS))
            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                results = pool.map(lambda i: _live_extract(rasters[i], backend, cache_dir), pending)
                for i, entry in zip(pending, results):
                    entries[i] = entry

    # Every certificate is collected before any is chosen. A DWG routinely embeds the certificates
    # of the *neighbouring* plots as well as the subject plot's, so "first plot certificate seen"
    # is not good enough — see _select_plot_certificate. Iterating in original raster order (not
    # completion order) keeps the "first match wins" tiebreakers deterministic.
    candidates: List[dict] = []
    for raster, sha, entry in zip(rasters, shas, entries):
        if not entry:
            continue
        kind = entry.get("kind")
        if kind in ("planning_conditions", "plot_certificate"):
            candidates.append({
                "kind": kind,
                "fields": _coerce_fields(entry.get("fields", {})),
                "image": {"file": raster.name, "sha256": sha, "kind": kind},
            })
            LOGGER.info("Recognized %s certificate: %s", kind, raster.name)

    conditions = [c for c in candidates if c["kind"] == "planning_conditions"]
    if not conditions:
        raise GuidelineExtractionError(
            f"No planning-conditions certificate recognized among {len(rasters)} raster(s) embedded "
            "in the drawing. Run with --backend gemini to read them live, or seed "
            "guidelines/seeded/<sha16>.json. If the drawing genuinely embeds no certificate, the "
            "planning conditions must be supplied out of band."
        )

    pc = conditions[0]
    found: Dict[str, dict] = {"planning_conditions": pc["fields"]}
    images_used: List[dict] = [pc["image"]]

    plot_cert = _select_plot_certificate(candidates, pc["fields"].get("plot_no"))
    if plot_cert is not None:
        found["plot_certificate"] = plot_cert["fields"]
        images_used.append(plot_cert["image"])

    return _build_rules(found, backend, images_used)


def _select_plot_certificate(candidates: List[dict], conditions_plot_no: Optional[object]) -> Optional[dict]:
    """Pick the plot certificate that belongs to the same plot as the planning conditions.

    The planning-conditions certificate names the subject plot, so it is the tiebreaker: a drawing
    that embeds several plot certificates (its own plus its neighbours') would otherwise contribute
    another plot's area, owner and survey number to the report.
    """
    plots = [c for c in candidates if c["kind"] == "plot_certificate"]
    if not plots:
        return None
    wanted = str(conditions_plot_no or "").strip()
    if wanted:
        for cand in plots:
            if str(cand["fields"].get("plot_no", "")).strip() == wanted:
                return cand
        LOGGER.warning(
            "No plot certificate matches planning-conditions plot %s (saw %s); "
            "continuing without plot-certificate enrichment to avoid mixing plots.",
            wanted, [str(c["fields"].get("plot_no", "?")) for c in plots],
        )
        return None
    return plots[0]


_LATIN = re.compile(r"[A-Za-z]")


def _prefer_latin(*values: object) -> str:
    """First value containing Latin letters, else the first non-empty one.

    The two certificates often carry the same field in different scripts (the plot certificate
    names the zone in Arabic, the planning conditions transliterate it). The PDF renderer uses a
    Latin-only font and drops Arabic glyphs, so an Arabic-only value would render as a blank row
    even though a perfectly good transliteration was extracted from the other certificate.
    """
    candidates = [str(v).strip() for v in values if v is not None and str(v).strip()]
    for value in candidates:
        if _LATIN.search(value):
            return value
    return candidates[0] if candidates else ""


def _build_rules(found: Dict[str, dict], backend: str, images_used: List[dict]) -> PlanningRules:
    pc = found["planning_conditions"]
    pf = found.get("plot_certificate", {})

    plot = PlotInfo(
        plot_no=pf.get("plot_no") or pc.get("plot_no", ""),
        survey_no=pf.get("survey_no", ""),
        zone=_prefer_latin(pf.get("zone"), pc.get("zone")),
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
