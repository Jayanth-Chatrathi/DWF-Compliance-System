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

The same principle governs the two things a unit label needs and cannot state itself -- its
area and its storey. Both are read from neighbouring text, and both decline to answer rather
than guess: an AREA callout is paired with a unit only when each is the other's nearest
(`_mutual_nearest`), and a storey is adopted only from a plan title that unambiguously names
one (`_plan_floors_in`) or from the label's own name. Either can come back empty, which the
model reports as unlabelled/unspecified with a warning. Both rules replace earlier ones that
always produced an answer: nearest-callout-wins handed two units a neighbour's area, and
lowest-floor-mentioned-in-the-block put every unit on the ground floor.
"""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Sequence, Tuple

from .models import DesignModel, LevelAnnotation, SetbackAnnotation, Unit

LOGGER = logging.getLogger(__name__)

# One annotation: its cleaned text, insertion x/y, and the block that owns it.
Annotation = Tuple[str, float, float, str]

_FMT = re.compile(r"\\[A-Za-z][^;\\]*;")
_CONTEXT = re.compile(r"\b(PLAN|LVL|LEVEL|FLOOR|FLR)\b", re.I)
# Which floors *exist* is read from any floor-ish text (above); which floor a given unit label
# sits on is read from plan titles only (below). See _plan_floors_in for why they differ.
_PLAN_TITLE = re.compile(r"\bPLAN\b", re.I)
# A height code as the sheet prints it, with the mezzanine optional. Matching only `G+M+n` read
# one of the sample's two and missed the other: the title block prints "PROPOSED :- (G+1)
# BUILDING" while the section prints "PROPOSED:- G + M + 1". They disagree about whether the
# building has a mezzanine - the drawing contradicts itself, and the one the old pattern could
# not see is the wrong one. Every match is collected so the disagreement is reportable instead of
# being resolved by which text happened to come first.
_HEIGHT_CODE = re.compile(r"\bG\s*\+\s*(M\s*\+\s*)?(\d+)", re.I)
_AREA = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*SQ", re.I)
_NUMERIC = re.compile(r"^[0-9]{1,4}(?:\.[0-9]+)?$")
_TENANCY = re.compile(
    r"^(SHOP|STUDIO|OFFICE|FLAT|APARTMENT|APT|UNIT|STORE|WAREHOUSE|MEZZANINE)"
    r"[\s\-_]*([0-9]{1,3})?$",
    re.I,
)
_RESID_ROOM = re.compile(r"\b(BED\s*ROOM|BEDROOM|MAJLIS|KITCHEN|LIVING|DINING)\b", re.I)

# Opening of the warning raised for units this module cannot attribute to a storey from text.
# `design/depiction.py` rewrites it once the plan views have placed them, so the constant is
# shared rather than the string being matched twice and left to drift.
UNPLACED_WARNING_PREFIX = "No single floor-plan title identifies the storey of: "

# Likewise for the mezzanine caveat below: true of text analysis, but not once the storey plans
# have been resolved and compliance/plot_engine._mezzanine has read what is drawn on them.
MEZZANINE_UNLABELLED_WARNING = (
    "Mezzanine use is not explicitly labelled; verify it is non-residential per the planning conditions."
)

# Rooms that indicate a *dwelling*, counted so the absence of FLAT-nn labels stops reading as the
# absence of homes. A kitchen is the conventional one-per-dwelling marker; the rest corroborate.
_DWELLING_ROOMS = ("KITCHEN", "BEDROOM", "MAJLIS", "LIVING", "DINING", "HALL")

# A levels datum as the sheet writes it: "LVL(+)14.40M", "+ 14.40 M PL", "FFL(+)7.65M",
# "RCC(+)11.35M", "+ 14.10M SSL". The leading "+" is required - it is what marks a datum, and
# without it "FOOTPATH(2.95M)", "PARKING(5.40M)" and "COMMERCIAL PATH 3M WDE" all read as levels.
# The prefix/suffix says what the level *is*, which is the whole difficulty in "how tall is the
# building": the topmost finished floor (FFL +11.45) is not the height, the apex (PL +14.40) is.
_LEVEL = re.compile(
    r"(LVL|FFL|SSL|RCC|PL)?\s*\(?\+\)?\s*([0-9]+(?:\.[0-9]+)?)\s*M\b\s*(FFL|SSL|PL)?", re.I
)
_LEVEL_KIND = {
    "FFL": "finished floor level",
    "SSL": "structural slab level",
    "PL": "parapet/apex level",
    "RCC": "concrete slab level",
    "LVL": "level",
}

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


def _plan_floors_in(text: str) -> List[str]:
    """Floors named by a plan *title* ("GROUND FLOOR PLAN"), ignoring level datums.

    Separate from `_floors_in` because the two answer different questions. "MEZZ LVL" and
    "FIRST FLR LVL" prove those storeys exist (so `_floors_in` must keep matching them, or the
    height code loses its upper floors), but they are elevation markers on a section, not a
    statement about which storey a set of unit labels belongs to. A sheet drawn in model space
    puts every section's datum stack in the same block as the plans, so admitting them into
    per-unit attribution is what made the old rule pick the lowest of four floors for
    everything -- see `build_design_model`.
    """
    if not _PLAN_TITLE.search(text):
        return []
    return [name for name, pat in _FLOOR_PATTERNS if pat.search(text)]


def _floor_named_by_label(label: str) -> str:
    """The storey a tenancy label names itself ("MEZZANINE-01"), if any.

    Stronger than any surrounding context: a unit that states its own floor is not a guess.
    """
    for name, pattern in _FLOOR_PATTERNS:
        if name != "roof" and pattern.search(label):
            return name
    return ""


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


def _modal_number(texts: Sequence[str], pattern: str) -> Optional[float]:
    """Most common number matched by `pattern` across `texts`; None if nothing matches.

    Order-free by construction, which is the point: see the misc-facts block in
    `build_design_model` for what taking the first match instead cost.
    """
    return _modal([float(m.group(1)) for t in texts if (m := re.search(pattern, t, re.I))])


def _nearest(px: float, py: float, points: List[Tuple[float, float, object]]) -> Optional[object]:
    best, best_d = None, None
    for x, y, payload in points:
        d = (x - px) ** 2 + (y - py) ** 2
        if best_d is None or d < best_d:
            best, best_d = payload, d
    return best


def _nearest_index(px: float, py: float, points: Sequence[Tuple[float, float]]) -> Optional[int]:
    """Index of the closest point. Ties keep the earlier index, so results are order-stable."""
    best, best_d = None, None
    for i, (x, y) in enumerate(points):
        d = (x - px) ** 2 + (y - py) ** 2
        if best_d is None or d < best_d:
            best, best_d = i, d
    return best


def _mutual_nearest(
    anchors: Sequence[Tuple[float, float]],
    candidates: Sequence[Tuple[float, float]],
) -> Dict[int, int]:
    """Pair anchors to candidates, keeping only matches where each is the other's nearest.

    A plain nearest-candidate lookup is many-to-one and unbounded, which silently invents
    values rather than declining to answer. On the sample sheet one "AREA=50.91SQ.M" callout
    was claimed both by SHOP-01 (0.9 away, its own callout) and by STORE (12.0 away, which has
    no callout anywhere), one was claimed by three labels over 100 units away in the elevation
    views, and five service-space callouts went unused -- 8 callouts for 10 labelled units
    means two units could only ever be handed a neighbour's figure.

    Requiring the match to be mutual makes each callout answer to exactly one label, and leaves
    a label that has no callout of its own unpaired. Reporting no area is correct; inheriting
    the unit next door's is not. It is also unit-free, which matters because this module reads
    raw drawing coordinates whose real-world scale is not resolvable (see dwg/parser.py) -- an
    absolute distance cutoff would need a unit this pipeline does not have.
    """
    nearest_candidate = {i: _nearest_index(x, y, candidates) for i, (x, y) in enumerate(anchors)}
    nearest_anchor = {j: _nearest_index(x, y, anchors) for j, (x, y) in enumerate(candidates)}
    return {
        i: j
        for i, j in nearest_candidate.items()
        if j is not None and nearest_anchor.get(j) == i
    }


def build_design_model(texts: Sequence[Annotation], source_drawing: str) -> DesignModel:
    """Analyse `(text, x, y, block)` annotations into a DesignModel. Pure and order-stable."""
    texts = list(texts)
    model = DesignModel(source_drawing=source_drawing, text_annotation_count=len(texts))

    by_block: Dict[str, List[Tuple[str, float, float]]] = defaultdict(list)
    for txt, x, y, block in texts:
        by_block[block].append((txt, x, y))
    all_texts = [t for t, _, _, _ in texts]

    # ---- plot number ----
    # A site plan prints two kinds of 4-digit plot token, and they answer different questions:
    #
    #   "---PLOT 9901 ---"   a *survey parcel label*, drawn once per boundary edge that parcel
    #                        touches. The subject plot carries one of these too, so this set is
    #                        the neighbourhood -- and its frequencies record only how much
    #                        boundary each parcel shares, nothing about which plot is the subject.
    #   "PLOT 9904" / "9904" the *title block*: the drawing's own claim about what it governs.
    #
    # Ranking every token by raw frequency conflated the two and elected the parcel with the most
    # boundary. On the sample that is 9901 (8 edge labels) while the subject 9903 is labelled once
    # -- frequency was actively anti-correlated with the answer, and it put the right plot last.
    #
    # So frequency no longer elects anything. The title block is the drawing's self-identification
    # and is used as the provisional value; the parcel labels are kept whole as candidates so the
    # certificate (the only authority -- see compliance/plot_engine) can reconcile against them.
    parcel_counts: Dict[str, int] = defaultdict(int)
    titled_counts: Dict[str, int] = defaultdict(int)
    bare_counts: Dict[str, int] = defaultdict(int)
    for txt in all_texts:
        is_labelled = "PLOT" in txt.upper()
        if not is_labelled and not _NUMERIC.match(txt.strip()):
            continue
        if is_labelled:
            # Dashes wrap a parcel label because it is drawn *along* a boundary line
            # ("----PLOT 9901 ----"); the title block writes the number plainly.
            bucket = parcel_counts if "--" in txt else titled_counts
        else:
            bucket = bare_counts
        for tok in re.findall(r"\b(\d{4})\b", txt):
            bucket[tok] += 1

    def _ranked(counts: Dict[str, int]) -> List[str]:
        return sorted(counts, key=lambda k: (-counts[k], k))

    model.plot_no_parcel_labels = sorted(parcel_counts)
    # An explicit but undashed "PLOT 9904" is the drawing stating its own subject; a bare
    # repeated number is the same claim with the word omitted, so it is the weaker fallback.
    ranked_titled, ranked_bare = _ranked(titled_counts), _ranked(bare_counts)
    self_identified = ranked_titled or ranked_bare
    model.plot_no_title_block = self_identified[0] if self_identified else ""

    # Candidates: the drawing's self-identification first, then every parcel on the survey.
    # Kept wide and inclusive rather than tight -- a plot that never appears here cannot be
    # reconciled against the certificate at all.
    candidates: List[str] = []
    for tok in ranked_titled + ranked_bare + sorted(parcel_counts):
        if tok not in candidates:
            candidates.append(tok)
    model.plot_no_candidates = candidates[:10]
    if model.plot_no_title_block:
        model.plot_no = model.plot_no_title_block
        model.plot_no_source = "title_block"
    elif candidates:
        model.plot_no = candidates[0]
        model.plot_no_source = "parcel_label"
    if model.plot_no and len(candidates) > 1:
        surveyed = ", ".join(model.plot_no_parcel_labels) or "none"
        model.warnings.append(
            f"Plot number is not established by the drawing alone: the drawing identifies itself "
            f"as {model.plot_no_title_block or '(no title-block number)'}, while the survey labels "
            f"parcels {surveyed}. The subject plot is whichever the municipal certificate names; "
            f"treat {model.plot_no} as provisional until reconciled."
        )

    # ---- floors present + height code ----
    floors = set()
    for txt in all_texts:
        floors.update(_floors_in(txt))
    model.floors_present = sorted(floors, key=lambda f: _FLOOR_RANK.get(f, 50))
    model.occupiable_floors = [f for f in model.floors_present if f != "roof"]
    model.height_code = _height_code(model.occupiable_floors)
    annotated: List[str] = []
    for txt in all_texts:
        for m in _HEIGHT_CODE.finditer(txt):
            code = f"G+M+{m.group(2)}" if m.group(1) else f"G+{m.group(2)}"
            if code not in annotated:
                annotated.append(code)
    model.height_codes_annotated = annotated
    model.height_code_annotated = annotated[0] if annotated else ""
    if len(annotated) > 1:
        model.warnings.append(
            "The drawing prints more than one height code (" + ", ".join(annotated) + "). They "
            "disagree about the storeys built, so at least one sheet is wrong; the floor plans "
            f"themselves draw {', '.join(model.occupiable_floors) or 'no occupiable floor'}. "
            "Resolve against the certificate before relying on either."
        )

    # ---- units & areas (area paired by mutual nearest; floor from the block's plan title) ----
    raw_units: List[Unit] = []
    for block, entries in by_block.items():
        # Attribution comes from plan titles only (see _plan_floors_in), and only when the block
        # titles exactly one occupiable plan. The old rule took the lowest of *every* floor word
        # in the block, which is unanswerable on a sheet whose plans and sections share one
        # block: the sample's model space names ground, mezzanine, first and roof, so all ten
        # units -- MEZZANINE-01..04 included -- were attributed to the ground floor. Two titled
        # plans in one block is genuinely ambiguous from text alone, so it resolves to unknown
        # and is warned about below rather than guessed at.
        plan_floors = sorted(
            {f for (t, _, _) in entries for f in _plan_floors_in(t) if f != "roof"},
            key=lambda f: _FLOOR_RANK.get(f, 50),
        )
        block_floor = plan_floors[0] if len(plan_floors) == 1 else ""

        areas = [(x, y, float(m.group(1))) for (t, x, y) in entries if (m := _AREA.search(t))]
        labels = [(t, x, y, m) for (t, x, y) in entries if (m := _TENANCY.match(t))]
        paired = _mutual_nearest(
            [(x, y) for (_, x, y, _) in labels],
            [(x, y) for (x, y, _) in areas],
        )
        for index, (t, x, y, m) in enumerate(labels):
            area_index = paired.get(index)
            area = areas[area_index][2] if area_index is not None else None
            raw_units.append(
                Unit(
                    label=t.upper(),
                    kind=_KIND_BY_PREFIX.get(m.group(1).upper(), "unknown"),
                    floor=_floor_named_by_label(t) or block_floor,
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

    # ---- dwelling evidence: rooms that mean homes, even where no unit is labelled ----
    # A drawing can lay out flats room by room without ever writing FLAT-01, and this one does:
    # its first floor carries BEDROOM/KITCHEN/HALL and not a single tenancy label. Reporting only
    # `units` then says the building has no homes in it, which is the opposite of what it draws.
    room_counts: Dict[str, int] = {}
    for txt in all_texts:
        token = txt.strip().upper()
        for room in _DWELLING_ROOMS:
            if token == room or token.startswith(room + "-"):
                room_counts[room] = room_counts.get(room, 0) + 1
                break
    model.dwelling_room_counts = dict(sorted(room_counts.items()))
    labelled_homes = [u for u in model.units if u.kind in ("residential", "studio")]
    # Not "no labelled homes at all": the sample labels exactly one (STUDIO) and leaves ten flats
    # unlabelled, so requiring zero would suppress the warning on the very drawing that needs it.
    # More kitchens than labelled dwellings is the signal that homes are going unrecorded.
    if room_counts.get("KITCHEN", 0) > len(labelled_homes):
        model.warnings.append(
            f"The drawing lays out dwellings room by room ("
            + ", ".join(f"{k} x{v}" for k, v in model.dwelling_room_counts.items())
            + f") but labels only {len(labelled_homes)} of them as a numbered unit, so the unit "
            "schedule under-reports the homes in it. Do not read the schedule as the building "
            "having none. A kitchen is one per dwelling, so the kitchen count is the best "
            "available estimate - but it counts label occurrences across every view, so it is an "
            "upper bound, not the dwelling count."
        )

    # ---- levels & overall height ----
    levels: List[LevelAnnotation] = []
    seen_levels: set = set()
    for txt in all_texts:
        for m in _LEVEL.finditer(txt):
            marker = (m.group(1) or m.group(3) or "").upper()
            value = round(float(m.group(2)), 3)
            key = (value, marker)
            if key in seen_levels:
                continue
            seen_levels.add(key)
            levels.append(LevelAnnotation(
                value_m=value, marker=marker, kind=_LEVEL_KIND.get(marker, "level"), text=txt.strip()
            ))
    model.levels = sorted(levels, key=lambda l: (l.value_m, l.marker))
    if levels:
        model.building_height_m = max(l.value_m for l in levels)
        floor_levels = [l.value_m for l in levels if l.marker == "FFL"]
        model.top_floor_level_m = max(floor_levels) if floor_levels else None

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
    # Road and corridor widths are taken as the *modal* label, the same way the setback is, and
    # for the same reason: a site plan labels each boundary it draws, so a corner plot carries one
    # label per abutting road. The sample draws "----ROAD 30.00----" six times, "----ROAD
    # 24.00----" once and "----ROAD 18.00----" once. Taking the first match made the answer depend
    # on the order Aspose happened to yield annotations in -- which is not stable across a
    # licensed and an unlicensed parse: the same drawing read 30 m one way and 24 m the other,
    # and only 30 agrees with the certificate. Modal is order-free and picks the boundary the
    # plot most abuts. `built_up_pct` stays first-match: it comes from the fee/area table, where
    # it is printed once, and there is nothing to take a mode over.
    model.road_width_m = _modal_number(all_texts, r"ROAD\D*([0-9]+(?:\.[0-9]+)?)")
    model.commercial_corridor_width_m = _modal_number(
        all_texts, r"COMMERCIAL\s*(?:PATH|CORRIDOR|PASSAGE)\D*([0-9]+(?:\.[0-9]+)?)"
    )
    for txt in all_texts:
        if model.built_up_pct is None and (m := re.search(r"BUILT[\s\-]*UP.*?([0-9]+(?:\.[0-9]+)?)\s*%", txt, re.I)):
            model.built_up_pct = float(m.group(1))
        if "PARKING" in txt.upper() and txt not in model.parking_annotations:
            model.parking_annotations.append(txt)

    # ---- honest caveats ----
    unpriced = [u.label for u in model.units if u.area_sqm is None]
    if unpriced:
        model.warnings.append(
            "No AREA callout of their own could be matched to: " + ", ".join(unpriced) + ". "
            "Their area is reported as unlabelled rather than taking the nearest unit's figure; "
            "read it from the drawing's area table."
        )
    unplaced = [u.label for u in model.units if not u.floor]
    if unplaced:
        model.warnings.append(
            UNPLACED_WARNING_PREFIX + ", ".join(unplaced) + ". "
            "Their floor is left unspecified rather than guessed; confirm against the plans."
        )
    if model.annotated_setback_m is None and model.setbacks:
        model.warnings.append(
            "SETBACK is annotated but no plausible dimension could be resolved from text; "
            "verify clear setback against the dimensioned site plan."
        )
    if model.built_up_pct is None:
        model.warnings.append("Built-up percentage not found in vector text; read it from the fee/area table or certificate.")
    if "mezzanine" in model.floors_present:
        model.warnings.append(MEZZANINE_UNLABELLED_WARNING)

    return model
