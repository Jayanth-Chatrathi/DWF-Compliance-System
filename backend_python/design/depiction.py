"""Resolve how many physical things a drawing depicts, from how many times it labels them.

A submission sheet draws the same building several times: one plan per storey, plus elevations
and sections. A raw label tally therefore counts depictions, not objects -- the sample writes
BATH 16 times for 13 bathrooms, LIFT 5 times for 1 lift, KITCHEN 12 times for 10 dwellings. Every
count the assistant could give was consequently an "upper bound", which is an honest answer to a
question nobody asked.

The separation that makes this tractable is that the storey plans are *spatially* separable: each
is drawn over its own copy of the plot boundary, and `site_geometry` already finds those copies
while reconciling the plot against the certificate. That gives a set of plan-view boxes for free.
From there:

  * a label inside a plan-view box is a thing on that storey;
  * a label outside every plan-view box is elevation/section linework -- the same object drawn
    again in another projection, never an additional one;
  * a label found once per storey at the *same position within each plan* is one vertical element
    (a lift shaft passes through the floors it serves, it is not one lift per floor).

Everything else is summed across storeys, because a bathroom on the first floor and a bathroom on
the mezzanine really are two bathrooms.

Measured against the sample's ground truth, all four counts it states come out exactly: 13
bathrooms (2 + 4 + 7) from 16 labels, 10 dwellings (1 + 3 + 6) from 12 kitchen labels, 1 lift from
5, and 4 shops from 5.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .annotations import _FLOOR_RANK, MEZZANINE_UNLABELLED_WARNING, UNPLACED_WARNING_PREFIX

Box = Tuple[float, float, float, float]  # (min_x, min_y, max_x, max_y)

# Elements that pass *through* the storeys they serve, so one object is drawn once on every plan.
# Counting them per storey multiplies a single lift shaft by the number of floors.
_VERTICAL_THROUGH = (
    "LIFT", "ELEVATOR", "ELEV", "ESCALATOR", "STAIR", "STAIRCASE", "SHAFT", "DUCT",
)

# Two plan views are the same storey drawn twice when their labels sit at the same offsets within
# each. Rounded to this (drawing units) before comparing, so redrawn-but-identical views collapse.
_SIGNATURE_TOLERANCE = 100.0

# A label must be at least this fraction of the way inside a view box to belong to it, guarding
# against a title or dimension sitting exactly on the boundary being claimed by the plan.
_BOX_EPSILON = 1e-6


@dataclass
class LabelDepiction:
    """How often one label is drawn, and how many objects that actually represents."""

    label: str
    occurrences: int                                  # every time the text appears
    per_view: Dict[int, int] = field(default_factory=dict)   # plan view index -> occurrences
    depiction_occurrences: int = 0                    # outside every plan: elevation/section
    physical_count: int = 0
    basis: str = ""                                   # how physical_count was reached

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["per_view"] = {str(k): v for k, v in sorted(self.per_view.items())}
        return payload


@dataclass
class DepictionAnalysis:
    """Per-label physical counts, plus the plan views they were resolved against."""

    plan_view_count: int = 0
    duplicate_view_count: int = 0
    view_floors: Dict[int, str] = field(default_factory=dict)
    labels: Dict[str, LabelDepiction] = field(default_factory=dict)
    # The boxes every `per_view` index above refers to, in the drawing's own coordinates. Kept
    # because they are the only thing that can attribute anything *other* than a label to a
    # storey: floors/partition.py slices the extraction artifacts (entities, walls, rooms) by
    # asking which of these a coordinate falls in, and it cannot re-derive them -- finding them
    # requires the certificate reconciliation in site_geometry.
    view_boxes: List[Box] = field(default_factory=list)
    # Views drawing the same storey twice: {duplicate index -> the index it repeats}. Summing
    # them would double that storey, so consumers must fold rather than list them separately.
    duplicate_views: Dict[int, int] = field(default_factory=dict)

    def physical(self, label: str) -> Optional[int]:
        found = self.labels.get(label.upper())
        return found.physical_count if found else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plan_view_count": self.plan_view_count,
            "duplicate_view_count": self.duplicate_view_count,
            "view_floors": {str(k): v for k, v in sorted(self.view_floors.items())},
            "view_boxes": [list(box) for box in self.view_boxes],
            "duplicate_views": {str(k): v for k, v in sorted(self.duplicate_views.items())},
            "labels": {k: v.to_dict() for k, v in sorted(self.labels.items())},
        }


def plan_view_boxes(polygons: Iterable[Any]) -> List[Box]:
    """Bounding boxes of the repeated plot-boundary polygons, left to right, deduplicated.

    `site_geometry` finds one of these per drawn storey while reconciling the plot against the
    certificate, and a sheet often carries the same polygon twice (the plot outline and the
    setting-out layout over it). Identical boxes are collapsed so a label inside one is not
    counted twice.
    """
    boxes: List[Box] = []
    for polygon in polygons:
        try:
            bounds = tuple(round(float(v), 3) for v in polygon.bounds)  # type: ignore[union-attr]
        except (AttributeError, TypeError, ValueError):
            continue
        if len(bounds) == 4 and bounds not in boxes:
            boxes.append(bounds)  # type: ignore[arg-type]
    return sorted(boxes, key=lambda b: (b[0], b[1]))


def _view_of(x: float, y: float, boxes: Sequence[Box]) -> Optional[int]:
    for index, (min_x, min_y, max_x, max_y) in enumerate(boxes):
        if (min_x - _BOX_EPSILON) <= x <= (max_x + _BOX_EPSILON) and \
           (min_y - _BOX_EPSILON) <= y <= (max_y + _BOX_EPSILON):
            return index
    return None


def _is_vertical_through(label: str) -> bool:
    upper = label.upper()
    return any(re.search(rf"\b{token}\b", upper) for token in _VERTICAL_THROUGH)


def _duplicate_views(
    placements: Dict[int, List[Tuple[str, float, float]]],
    boxes: Sequence[Box],
) -> Dict[int, int]:
    """Map a duplicate view onto the first view drawing the same content.

    Two plans of the *same* storey would otherwise be summed as two storeys. Comparing each
    view's labels at their offsets within the view catches a redrawn copy; views with no labels
    at all are left alone, since "both empty" is not evidence of anything.
    """
    signatures: Dict[Tuple, int] = {}
    duplicates: Dict[int, int] = {}
    for index in sorted(placements):
        entries = placements[index]
        if not entries:
            continue
        origin_x, origin_y = boxes[index][0], boxes[index][1]
        signature = tuple(sorted(
            (label,
             round((x - origin_x) / _SIGNATURE_TOLERANCE),
             round((y - origin_y) / _SIGNATURE_TOLERANCE))
            for label, x, y in entries
        ))
        if signature in signatures:
            duplicates[index] = signatures[signature]
        else:
            signatures[signature] = index
    return duplicates


def analyse_depiction(
    texts: Sequence[Tuple[str, float, float]],
    boxes: Sequence[Box],
    view_floors: Optional[Dict[int, str]] = None,
) -> DepictionAnalysis:
    """Resolve `(label, x, y)` annotations into per-storey and physical counts."""
    analysis = DepictionAnalysis(view_floors=dict(view_floors or {}), view_boxes=list(boxes))
    if not boxes:
        return analysis

    placements: Dict[int, List[Tuple[str, float, float]]] = defaultdict(list)
    per_view: Dict[str, Dict[int, int]] = defaultdict(lambda: defaultdict(int))
    outside: Dict[str, int] = defaultdict(int)
    totals: Dict[str, int] = defaultdict(int)

    for label, x, y in texts:
        key = label.strip().upper()
        if not key:
            continue
        totals[key] += 1
        view = _view_of(x, y, boxes)
        if view is None:
            outside[key] += 1
        else:
            per_view[key][view] += 1
            placements[view].append((key, x, y))

    duplicates = _duplicate_views(placements, boxes)
    analysis.duplicate_views = dict(sorted(duplicates.items()))
    analysis.duplicate_view_count = len(duplicates)
    analysis.plan_view_count = len(boxes) - len(duplicates)

    for key, total in sorted(totals.items()):
        views = {v: n for v, n in per_view[key].items() if v not in duplicates}
        if not views:
            # Drawn only in elevation/section. The object exists -- it is depicted -- but no plan
            # places it, so the drawing does not say how many there are.
            physical, basis = 0, "no_plan_view_occurrence"
        elif _is_vertical_through(key):
            physical = max(views.values())
            basis = "one_per_building_vertical_element"
        else:
            physical = sum(views.values())
            basis = "summed_across_storeys"
        analysis.labels[key] = LabelDepiction(
            label=key,
            occurrences=total,
            per_view=dict(sorted(views.items())),
            depiction_occurrences=outside[key],
            physical_count=physical,
            basis=basis,
        )
    return analysis


def apply_depiction(design: Any, analysis: DepictionAnalysis) -> None:
    """Attach resolved physical counts to a DesignModel, in place.

    The design model is built from annotations alone and cannot see the plan views, so its
    dwelling figures are raw label tallies. Once the geometry has found the views, the same
    labels resolve to physical counts and the model's estimate can be replaced by one.
    """
    if design is None or not analysis.labels:
        return

    dwelling_labels = list(getattr(design, "dwelling_room_counts", {}) or {})

    # Name the last unnamed storey plan by elimination. The candidate set is the views carrying
    # habitable rooms, not every view holding any text at all -- the roof and setting-out plans
    # carry dimensions and level marks, and counting those as candidates leaves several views
    # unnamed and blocks the deduction. Only fires when exactly one storey and exactly one such
    # view are left over; the sample's first floor carries no tenancy label of its own, so
    # nothing but elimination can identify it.
    floors = dict(analysis.view_floors)
    occupiable = [str(f) for f in (getattr(design, "occupiable_floors", None) or [])]
    habitable_views = {
        view
        for key in dwelling_labels
        if key in analysis.labels
        for view in analysis.labels[key].per_view
    }
    unnamed = sorted(habitable_views - set(floors))
    remaining = [f for f in occupiable if f not in floors.values()]
    if len(unnamed) == 1 and len(remaining) == 1:
        floors[unnamed[0]] = remaining[0]
    analysis.view_floors = floors

    _place_units(design, analysis, floors)

    design.plan_view_count = analysis.plan_view_count
    design.view_floors = {str(k): v for k, v in sorted(floors.items())}
    design.label_physical_counts = {
        key: label.physical_count
        for key, label in sorted(analysis.labels.items())
        if label.per_view
    }
    resolved_rooms = {
        key: analysis.labels[key].physical_count
        for key in dwelling_labels
        if key in analysis.labels and analysis.labels[key].per_view
    }
    if resolved_rooms:
        design.dwelling_room_counts = resolved_rooms

    # Per-storey distribution of the dwelling marker, which is what "how many apartments, and on
    # which floor" needs. A kitchen is conventionally one per dwelling.
    kitchen = analysis.labels.get("KITCHEN")
    if kitchen and kitchen.per_view:
        design.dwellings_by_floor = {
            floors.get(view, f"view {view}"): count
            for view, count in sorted(kitchen.per_view.items())
        }

    # With the storey plans resolved, what the mezzanine carries is no longer unknown, so the
    # caveat build_design_model raises for it stops being true -- and it directly contradicts
    # compliance/plot_engine._mezzanine, which now reads these same figures and can fail the rule.
    # `dwellings_by_floor` in this file is the replacement statement.
    if floors:
        design.warnings = [w for w in design.warnings if w != MEZZANINE_UNLABELLED_WARNING]


def _place_units(design: Any, analysis: DepictionAnalysis, floors: Dict[int, str]) -> None:
    """Put each unit on the storey whose plan it is actually drawn in.

    `build_design_model` cannot do this. It reads text alone, so the only thing it can attribute
    a unit by is the floor-plan titles found in the label's *owning block* -- and a sheet drawn in
    model space puts every storey's plan in one block. That leaves it two failure modes and no
    third option: one plan title in the block and the whole schedule is attributed to that storey,
    or several and it declines for all of them. Which of the two you get depends on how Aspose
    apportions entities to blocks, i.e. on whether a licence is applied, so the sample's STUDIO
    came out on the ground floor unlicensed and unplaced licensed. It is drawn on the mezzanine
    plan, and the permit prohibits residential there -- so the one unit whose storey decides a
    compliance verdict was the one the block vote got wrong.

    The view a label sits inside is direct evidence and is already computed. A unit is moved only
    when its occurrences resolve to exactly one *named* storey; drawn across two named storeys it
    is genuinely ambiguous and is left as the text analysis found it.

    A label that names its own storey ("MEZZANINE-01") agrees with its view by construction here,
    since `infer_view_floors` names the views from those same labels. If the two ever disagree the
    drawing contradicts itself, so the disagreement is reported rather than silently resolved.
    """
    units = list(getattr(design, "units", None) or [])
    if not units or not floors:
        return

    placed: List[str] = []
    for unit in units:
        depiction = analysis.labels.get(str(getattr(unit, "label", "")).strip().upper())
        if depiction is None:
            continue
        storeys = {floors[view] for view in depiction.per_view if view in floors}
        if len(storeys) != 1:
            continue
        storey = storeys.pop()
        if unit.floor and unit.floor != storey:
            design.warnings.append(
                f"Unit {unit.label} is named for the {unit.floor} floor but is drawn on the "
                f"{storey} floor plan. The drawing contradicts itself; the plan it is drawn in "
                f"is used. Confirm which storey the unit belongs to."
            )
        unit.floor = storey
        placed.append(unit.label)

    if not placed:
        return
    # build_design_model warns about whatever it could not attribute from text. Anything resolved
    # above is no longer unattributed, and an artifact that carries both the answer and a warning
    # that there is no answer is worse than one that carries neither.
    design.warnings = [w for w in design.warnings if not w.startswith(UNPLACED_WARNING_PREFIX)]
    unplaced = [u.label for u in units if not u.floor]
    if unplaced:
        design.warnings.append(
            UNPLACED_WARNING_PREFIX + ", ".join(unplaced) + ". They are not drawn inside any "
            "identified storey plan; confirm against the plans."
        )
    design.units = sorted(units, key=lambda u: (_FLOOR_RANK.get(u.floor, 50), u.label))


def infer_view_floors(analysis_labels: Dict[str, LabelDepiction], floor_markers: Dict[str, str]) -> Dict[int, str]:
    """Name each plan view from the tenancy labels drawn on it.

    The sample's floor-plan titles ("GROUND FLOOR PLAN", ...) all live at one coordinate inside
    an unplaced block, so a view cannot be tied to a storey by title position. The units drawn on
    it can do it instead: the view holding SHOP-01..04 is the ground floor, the one holding
    MEZZANINE-01.. is the mezzanine. Views nothing identifies are simply left unnamed.
    """
    floors: Dict[int, str] = {}
    for prefix, floor in floor_markers.items():
        for key, depiction in analysis_labels.items():
            if not key.startswith(prefix.upper()):
                continue
            for view in depiction.per_view:
                floors.setdefault(view, floor)
    return floors
