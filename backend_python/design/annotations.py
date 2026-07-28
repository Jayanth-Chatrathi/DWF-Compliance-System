"""Turn a drawing's text annotations into a checkable DesignModel (pure, deterministic).

The readable design facts in a plotted architectural drawing live in its MTEXT/TEXT annotations:
floor labels, unit names, AREA= callouts, SETBACK notes, plot no, road/corridor widths. This
module holds that analysis and nothing else -- it takes an already-extracted stream of
`(text, x, y, owner_block)` tuples, so the same logic serves any front end that can produce
annotations. `dwg_reader.py` supplies them from a DWG via Aspose.CAD.

Design philosophy: prefer text-derived facts (high confidence) and never over-claim geometry.
The as-drawn setback is taken as the *modal* value of plausible dimensions found next to
SETBACK callouts (robust to stray nearby numbers), and flagged for survey verification rather
than asserted as a precise measurement.
"""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Sequence, Tuple

from .models import DesignModel, SetbackAnnotation, Unit

LOGGER = logging.getLogger(__name__)

# One annotation: its cleaned text, insertion x/y, and the block that owns it.
Annotation = Tuple[str, float, float, str]

_FMT = re.compile(r"\\[A-Za-z][^;\\]*;")
_CONTEXT = re.compile(r"\b(PLAN|LVL|LEVEL|FLOOR|FLR)\b", re.I)
_HEIGHT_CODE = re.compile(r"G\s*\+\s*M\s*\+\s*(\d+)", re.I)
_AREA = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*SQ", re.I)
_NUMERIC = re.compile(r"^[0-9]{1,4}(?:\.[0-9]+)?$")
_TENANCY = re.compile(
    r"^(SHOP|STUDIO|OFFICE|FLAT|APARTMENT|APT|UNIT|STORE|WAREHOUSE|MEZZANINE)"
    r"[\s\-_]*([0-9]{1,3})?$",
    re.I,
)
_RESID_ROOM = re.compile(r"\b(BED\s*ROOM|BEDROOM|MAJLIS|KITCHEN|LIVING|DINING)\b", re.I)

_FLOOR_PATTERNS = [
    ("basement", re.compile(r"\bBASE?MENT\b", re.I)),
    ("ground", re.compile(r"\bGROUND\b", re.I)),
    ("mezzanine", re.compile(r"\bMEZZ", re.I)),
    ("first", re.compile(r"\bFIRST\b", re.I)),
    ("second", re.compile(r"\bSECOND\b", re.I)),
    ("third", re.compile(r"\bTHIRD\b", re.I)),
    ("fourth", re.compile(r"\bFOURTH\b", re.I)),
    ("roof", re.compile(r"\bROOF\b", re.I)),
]
_FLOOR_RANK = {"basement": -1, "ground": 0, "mezzanine": 1, "first": 2, "second": 3, "third": 4, "fourth": 5, "roof": 99}
_NUMBERED = {"first": 1, "second": 2, "third": 3, "fourth": 4}
_KIND_BY_PREFIX = {
    "SHOP": "commercial", "STORE": "commercial", "WAREHOUSE": "commercial",
    "OFFICE": "office", "STUDIO": "studio",
    "FLAT": "residential", "APARTMENT": "residential", "APT": "residential",
    "MEZZANINE": "mezzanine_unit", "UNIT": "unknown",
}


def clean_text(text: str) -> str:
    """Strip DXF/DWG inline formatting codes down to readable text.

    Handles the codes that arrive verbatim from a raw DWG read: font/colour/alignment runs
    (`\\fVerdana|b0|i0|c0|p34;`, `\\A1;`, `\\pxi-3,l4,t4;`), paragraph breaks, non-breaking
    spaces, over/underline and degree escapes, and MTEXT's grouping braces.
    """
    s = _FMT.sub("", text).replace("\\P", " ").replace("\\~", " ")
    s = s.replace("%%U", "").replace("%%u", "").replace("%%D", "deg").replace("%%d", "deg")
    s = re.sub(r"[{}]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _floors_in(text: str) -> List[str]:
    if not _CONTEXT.search(text):
        return []
    return [name for name, pat in _FLOOR_PATTERNS if pat.search(text)]


def _height_code(occupiable: List[str]) -> str:
    s = set(occupiable)
    parts: List[str] = []
    if "ground" in s:
        parts.append("G")
    if "mezzanine" in s:
        parts.append("M")
    nums = [_NUMBERED[f] for f in s if f in _NUMBERED]
    if nums:
        parts.append(str(max(nums)))
    return "+".join(parts)


def _modal(values: List[float]) -> Optional[float]:
    """Most common value; deterministic tie-break toward the smaller value."""
    if not values:
        return None
    counts = Counter(values)
    top = max(counts.values())
    return min(v for v, c in counts.items() if c == top)


def _nearest(px: float, py: float, points: List[Tuple[float, float, object]]) -> Optional[object]:
    best, best_d = None, None
    for x, y, payload in points:
        d = (x - px) ** 2 + (y - py) ** 2
        if best_d is None or d < best_d:
            best, best_d = payload, d
    return best


def build_design_model(texts: Sequence[Annotation], source_drawing: str) -> DesignModel:
    """Analyse `(text, x, y, block)` annotations into a DesignModel. Pure and order-stable."""
    texts = list(texts)
    model = DesignModel(source_drawing=source_drawing, text_annotation_count=len(texts))

    by_block: Dict[str, List[Tuple[str, float, float]]] = defaultdict(list)
    for txt, x, y, block in texts:
        by_block[block].append((txt, x, y))
    all_texts = [t for t, _, _, _ in texts]

    # ---- plot number: prefer tokens explicitly labelled "PLOT", else most frequent bare token ----
    # A site plan labels the *neighbouring* plots too, as bare numbers next to their boundaries,
    # and there are usually more of those than of the subject plot's own callouts. Ranking any
    # 4-digit token by raw frequency therefore elects a neighbour. An explicit "PLOT 9903"
    # callout is a far stronger signal, so labelled tokens outrank bare ones outright.
    labelled_counts: Dict[str, int] = defaultdict(int)
    bare_counts: Dict[str, int] = defaultdict(int)
    for txt in all_texts:
        is_labelled = "PLOT" in txt.upper()
        if not is_labelled and not _NUMERIC.match(txt.strip()):
            continue
        for tok in re.findall(r"\b(\d{4})\b", txt):
            (labelled_counts if is_labelled else bare_counts)[tok] += 1
    plot_counts = labelled_counts or bare_counts
    ranked = sorted(plot_counts, key=lambda k: (-plot_counts[k], k))
    # Neighbours are labelled too, so frequency alone cannot always elect the subject plot. The
    # certificate is the authority (plot_engine reconciles against this list), so the list is kept
    # wide and inclusive rather than tight -- a plot that never appears here cannot be reconciled.
    if labelled_counts:
        ranked += [t for t in sorted(bare_counts, key=lambda k: (-bare_counts[k], k)) if t not in plot_counts]
    model.plot_no_candidates = ranked[:10]
    model.plot_no = ranked[0] if ranked else ""

    # ---- floors present + height code ----
    floors = set()
    for txt in all_texts:
        floors.update(_floors_in(txt))
    model.floors_present = sorted(floors, key=lambda f: _FLOOR_RANK.get(f, 50))
    model.occupiable_floors = [f for f in model.floors_present if f != "roof"]
    model.height_code = _height_code(model.occupiable_floors)
    for txt in all_texts:
        if m := _HEIGHT_CODE.search(txt):
            model.height_code_annotated = f"G+M+{m.group(1)}"
            break

    # ---- units & areas (paired within each block; floor from block context) ----
    raw_units: List[Unit] = []
    for block, entries in by_block.items():
        bfloors = sorted({f for (t, _, _) in entries for f in _floors_in(t)}, key=lambda f: _FLOOR_RANK.get(f, 50))
        block_floor = bfloors[0] if bfloors else ""
        areas = [(x, y, float(m.group(1))) for (t, x, y) in entries if (m := _AREA.search(t))]
        for t, x, y in entries:
            m = _TENANCY.match(t)
            if not m:
                continue
            area = _nearest(x, y, [(ax, ay, val) for (ax, ay, val) in areas])
            raw_units.append(
                Unit(
                    label=t.upper(),
                    kind=_KIND_BY_PREFIX.get(m.group(1).upper(), "unknown"),
                    floor=block_floor,
                    area_sqm=round(float(area), 2) if area is not None else None,
                )
            )
    # collapse label copies: keep one per label, preferring an entry that has an area and a floor
    best_by_label: Dict[str, Unit] = {}
    for u in raw_units:
        cur = best_by_label.get(u.label)
        if cur is None:
            best_by_label[u.label] = u
            continue
        merged = Unit(
            label=u.label,
            kind=u.kind or cur.kind,
            floor=cur.floor or u.floor,
            area_sqm=cur.area_sqm if cur.area_sqm is not None else u.area_sqm,
        )
        best_by_label[u.label] = merged
    model.units = sorted(best_by_label.values(), key=lambda u: (_FLOOR_RANK.get(u.floor, 50), u.label))
    areas_known = [u.area_sqm for u in model.units if u.area_sqm is not None]
    model.total_unit_area_sqm = round(sum(areas_known), 2) if areas_known else None

    # ---- uses present (drives use / mezzanine / parking rules) ----
    uses = set()
    for u in model.units:
        if u.kind in ("commercial", "office", "residential", "studio"):
            uses.add(u.kind)
    if any(_RESID_ROOM.search(t) for t in all_texts):
        uses.add("residential")
    model.uses_present = sorted(uses)
    model.studios_present = "studio" in uses

    # ---- setbacks: representative (modal) as-drawn value from SETBACK callouts ----
    setbacks: List[SetbackAnnotation] = []
    for block, entries in by_block.items():
        labels = [(x, y) for (t, x, y) in entries if "SETBACK" in t.upper() or "SET BACK" in t.upper()]
        if not labels:
            continue
        numerics = [(x, y, float(t)) for (t, x, y) in entries if _NUMERIC.match(t.strip())]
        for sx, sy in labels:
            val = _nearest(sx, sy, [(x, y, v) for (x, y, v) in numerics])
            value_m = None
            if val is not None:
                value_m = round(val / 1000.0, 3) if val > 50 else round(float(val), 3)
            setbacks.append(SetbackAnnotation(label="SETBACK", value_m=value_m, block=block))
    model.setbacks = setbacks
    plausible = [s.value_m for s in setbacks if s.value_m is not None and 1.0 <= s.value_m <= 6.0]
    model.annotated_setback_m = _modal(plausible)

    # ---- misc facts ----
    for txt in all_texts:
        if model.road_width_m is None and (m := re.search(r"ROAD\D*([0-9]+(?:\.[0-9]+)?)", txt, re.I)):
            model.road_width_m = float(m.group(1))
        if model.commercial_corridor_width_m is None and (
            m := re.search(r"COMMERCIAL\s*(?:PATH|CORRIDOR|PASSAGE)\D*([0-9]+(?:\.[0-9]+)?)", txt, re.I)
        ):
            model.commercial_corridor_width_m = float(m.group(1))
        if model.built_up_pct is None and (m := re.search(r"BUILT[\s\-]*UP.*?([0-9]+(?:\.[0-9]+)?)\s*%", txt, re.I)):
            model.built_up_pct = float(m.group(1))
        if "PARKING" in txt.upper() and txt not in model.parking_annotations:
            model.parking_annotations.append(txt)

    # ---- honest caveats ----
    if model.annotated_setback_m is None and model.setbacks:
        model.warnings.append(
            "SETBACK is annotated but no plausible dimension could be resolved from text; "
            "verify clear setback against the dimensioned site plan."
        )
    if model.built_up_pct is None:
        model.warnings.append("Built-up percentage not found in vector text; read it from the fee/area table or certificate.")
    if "mezzanine" in model.floors_present:
        model.warnings.append("Mezzanine use is not explicitly labelled; verify it is non-residential per the planning conditions.")

    return model
