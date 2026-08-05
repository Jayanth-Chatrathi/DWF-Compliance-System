"""Split a finished job's artifacts into one directory per drawn storey.

What a storey is here
---------------------
A submission sheet draws the same building several times: one plan per storey, plus elevations
and sections. `design/site_geometry.py` already finds those plans while reconciling the plot
against the municipal certificate -- each is drawn over its own copy of the plot boundary -- and
`design/depiction.py` already names some of them from the tenancy labels drawn on them
("SHOP-01" is on the ground floor plan). This module reuses that result rather than deriving a
second, disagreeing one: a floor is a plan-view box, and everything drawn inside it belongs to
that floor.

That gives three kinds of entry, all of which are listed:

  * a **storey**, when a label named the view ("ground", "mezzanine", ...);
  * a **plan view** nothing named, kept as `view-NN` rather than dropped -- the drawing does
    place things inside it, and hiding it would silently lose them;
  * **unassigned**, everything falling in no plan view at all. This is not a leftover bin to
    ignore: it holds the elevation and section linework, the title block, and -- until
    `cad_model.json`'s text positions are fixed -- every one of its text labels, which all sit
    at [0, 0]. A count that looks short on every floor is usually accounted for here.

Attribution rule
----------------
One representative point per item (an insertion point, a bounding-box centre, a midpoint), tested
for containment. An item is *not* attributed to a view it merely overlaps: sheet-level linework
drawn around everything would otherwise land on whichever plan happens to contain the middle of
the sheet, so an item whose own extent is larger than the view box in **both** axes is left
unassigned. A wall spanning the full width of a plan is unaffected -- it is only wide, not tall.

Nothing here re-measures or re-classifies anything. Every value in a floor's files is copied
from the whole-job artifact it came from, so a figure that is wrong on a floor is wrong upstream,
and the floor slice is evidence about where. The one thing this module computes is which floor an
item belongs to.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from design.annotations import _FLOOR_RANK

LOGGER = logging.getLogger(__name__)

Box = Tuple[float, float, float, float]      # (min_x, min_y, max_x, max_y), drawing units (mm)
Point = Tuple[float, float]
Extent = Optional[Tuple[float, float]]       # (width, height) of the item's own bounding box

FLOORS_DIRNAME = "floors"
INDEX_FILENAME = "index.json"

# The files written into each floor directory. Keys are the artifact names the API exposes;
# values are the filenames on disk.
FLOOR_ARTIFACTS: Dict[str, str] = {
    "summary": "summary.json",
    "dxf_semantic": "dxf_semantic.json",
    "cad_model": "cad_model.json",
    "labels": "labels.json",
    "units": "units.json",
    "rooms": "rooms.json",
    "compliance": "compliance.json",
}

UNASSIGNED_KEY = "unassigned"

# A floor directory name has to be safe to put in a URL path segment and to join onto a
# filesystem path. Floor names come from a fixed vocabulary today, but they originate in drawing
# text, so they are sanitised on the way out and validated again on the way in (see the API's
# floor lookup) rather than trusted because of where they came from.
_SAFE_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

# Ranks that order the picker: named storeys bottom-up on the real scale, then unnamed views in
# drawing order, then the unassigned bucket last.
_UNNAMED_VIEW_RANK_BASE = 100.0
_UNASSIGNED_RANK = 1000.0

# Pair lists (wall-to-wall relationships, opening candidates) are quadratic in the number of
# walls and have reached 12 million entries on a real drawing. A floor slice is meant to be small
# enough to open; past this many pairs the list is truncated and the file says so.
_MAX_PAIR_ENTRIES = 50_000

# Tolerance on the box test, in drawing units (mm). A label placed exactly on the plot boundary
# should belong to the plan it titles rather than falling out of every view on a float compare.
_BOX_EPSILON = 1e-6


# --------------------------------------------------------------------------- floors

@dataclass
class _Floor:
    """One entry in the picker: a storey, an unnamed plan view, or the unassigned bucket."""

    key: str
    name: str
    kind: str                                       # storey | view | unassigned
    rank: float
    # The storey word the rest of the pipeline uses ("ground", "mezzanine"), empty for a view
    # nothing named. Held separately from `key` because the key is a sanitised path segment and
    # the two must not be assumed interchangeable -- design.json and the compliance report are
    # keyed by this word, not by the directory name.
    floor_name: str = ""
    view_indices: List[int] = field(default_factory=list)
    boxes: List[Box] = field(default_factory=list)
    clearances_m: List[List[float]] = field(default_factory=list)
    built_up_sqm: List[float] = field(default_factory=list)
    duplicate_views: List[int] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


def _safe_key(name: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(name).strip().lower()).strip("-")
    if not slug or not _SAFE_KEY.match(slug):
        return fallback
    # A storey the drawing happened to call "unassigned" would otherwise collide with the bucket
    # and silently merge two unrelated sets of entities into one directory.
    return f"{slug}-storey" if slug == UNASSIGNED_KEY else slug


def _display_name(floor: str) -> str:
    word = floor.replace("-", " ").strip()
    if word.lower() in {"roof", "basement"}:
        return word.title()
    return f"{word.title()} floor"


def _plan_views(site: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The drawn plan views, from `site_geometry.json`.

    Prefers the joined `plan_views` written by `design/site_geometry.py`, falling back to
    rebuilding them from the depiction block for a job whose site geometry predates it -- the two
    carry the same boxes in the same order, the fallback just has no per-view measurements.
    """
    views = site.get("plan_views")
    if isinstance(views, list) and views:
        return [v for v in views if isinstance(v, dict)]

    depiction = site.get("depiction") or {}
    boxes = depiction.get("view_boxes") or []
    floors = depiction.get("view_floors") or {}
    duplicates = depiction.get("duplicate_views") or {}
    rebuilt: List[Dict[str, Any]] = []
    for index, box in enumerate(boxes):
        rebuilt.append({
            "index": index,
            "box_mm": box,
            "floor": floors.get(str(index), ""),
            "duplicate_of": duplicates.get(str(index)),
        })
    return rebuilt


def _floor_names(views: Sequence[Dict[str, Any]], design: Dict[str, Any]) -> Dict[int, str]:
    """Which storey each view draws, preferring `design.json` over `site_geometry.json`.

    They disagree by construction and design.json is the later word: site_geometry.json is
    written in `measure_site_node`, *before* `apply_depiction` runs the elimination step that
    names the last unnamed storey by process of elimination. On the sample that step is what
    identifies the first floor, which carries no tenancy label of its own -- reading site
    geometry alone leaves that storey unnamed and its contents in a `view-NN` bucket.
    """
    names: Dict[int, str] = {}
    for view in views:
        floor = str(view.get("floor") or "").strip()
        if floor:
            names[int(view.get("index", -1))] = floor

    for raw_index, floor in (design.get("view_floors") or {}).items():
        try:
            index = int(raw_index)
        except (TypeError, ValueError):
            continue
        if str(floor or "").strip():
            names[index] = str(floor).strip()
    return names


def _build_floors(views: Sequence[Dict[str, Any]], design: Dict[str, Any]) -> List[_Floor]:
    """Group the plan views into the floors the picker offers, duplicates folded in."""
    names = _floor_names(views, design)
    by_index = {int(v.get("index", i)): v for i, v in enumerate(views)}

    def _resolve(index: int, _seen: Optional[set] = None) -> int:
        """Follow a duplicate view to the view it repeats, so both land on one floor."""
        seen = _seen or set()
        view = by_index.get(index)
        target = view.get("duplicate_of") if view else None
        if target is None or index in seen:
            return index
        seen.add(index)
        try:
            return _resolve(int(target), seen)
        except (TypeError, ValueError):
            return index

    floors: Dict[str, _Floor] = {}
    for index in sorted(by_index):
        view = by_index[index]
        anchor = _resolve(index)
        floor_name = names.get(anchor) or names.get(index) or ""
        if floor_name:
            key = _safe_key(floor_name, f"view-{anchor:02d}")
            name, kind = _display_name(floor_name), "storey"
            rank = float(_FLOOR_RANK.get(floor_name.lower(), 50))
        else:
            key = f"view-{anchor:02d}"
            name, kind = f"Plan view {anchor + 1} (storey not named)", "view"
            rank = _UNNAMED_VIEW_RANK_BASE + anchor

        floor = floors.get(key)
        if floor is None:
            floor = _Floor(key=key, name=name, kind=kind, rank=rank,
                           floor_name=floor_name.lower() if floor_name else "")
            floors[key] = floor
        floor.view_indices.append(index)
        box = _as_box(view.get("box_mm"))
        if box is not None:
            floor.boxes.append(box)
        clearances = [float(c) for c in (view.get("clearances_m") or []) if isinstance(c, (int, float))]
        if clearances:
            floor.clearances_m.append(clearances)
        if isinstance(view.get("built_up_sqm"), (int, float)) and view["built_up_sqm"]:
            floor.built_up_sqm.append(float(view["built_up_sqm"]))
        if index != anchor:
            floor.duplicate_views.append(index)

    ordered = sorted(floors.values(), key=lambda f: (f.rank, f.key))
    for floor in ordered:
        if floor.duplicate_views:
            floor.notes.append(
                f"View(s) {', '.join(str(v) for v in sorted(floor.duplicate_views))} redraw this "
                f"storey and are folded in here; counting them separately would double it."
            )
        if len(floor.view_indices) > 1 and not floor.duplicate_views:
            floor.notes.append(
                f"{len(floor.view_indices)} plan views are named for this storey; their contents "
                f"are combined."
            )

    ordered.append(_Floor(
        key=UNASSIGNED_KEY,
        name="Outside every plan view",
        kind="unassigned",
        rank=_UNASSIGNED_RANK,
        notes=[
            "Elevation and section linework, the title block, and anything the drawing places "
            "outside every storey plan. Entities with no usable coordinate land here too - "
            "cad_model.json's text labels are all positioned at [0, 0], so every one of them "
            "appears in this bucket rather than on a floor.",
        ],
    ))
    return ordered


# --------------------------------------------------------------------------- attribution

class _Assigner:
    """Maps a representative point to the floor whose plan view contains it."""

    def __init__(self, floors: Sequence[_Floor]) -> None:
        self._boxes: List[Tuple[str, Box]] = [
            (floor.key, box) for floor in floors for box in floor.boxes
        ]

    def key_for(self, point: Optional[Point], extent: Extent = None) -> str:
        if point is None:
            return UNASSIGNED_KEY
        x, y = point
        for key, (min_x, min_y, max_x, max_y) in self._boxes:
            if not ((min_x - _BOX_EPSILON) <= x <= (max_x + _BOX_EPSILON)
                    and (min_y - _BOX_EPSILON) <= y <= (max_y + _BOX_EPSILON)):
                continue
            # Sheet-level linework drawn around every view is not "in" the view its centre
            # happens to fall in. Only a genuinely bigger-in-both-axes item is rejected, so a
            # wall running the full width of a plan still counts as being on that plan.
            if extent is not None:
                width, height = extent
                if width > (max_x - min_x) and height > (max_y - min_y):
                    continue
            return key
        return UNASSIGNED_KEY

    def partition(
        self,
        items: Iterable[Any],
        locate: Callable[[Any], Tuple[Optional[Point], Extent]],
    ) -> Dict[str, List[Any]]:
        out: Dict[str, List[Any]] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                point, extent = locate(item)
            except (TypeError, ValueError):
                point, extent = None, None
            out.setdefault(self.key_for(point, extent), []).append(item)
        return out


def _as_box(raw: Any) -> Optional[Box]:
    if not isinstance(raw, (list, tuple)) or len(raw) < 4:
        return None
    try:
        min_x, min_y, max_x, max_y = (float(v) for v in raw[:4])
    except (TypeError, ValueError):
        return None
    return (min(min_x, max_x), min(min_y, max_y), max(min_x, max_x), max(min_y, max_y))


def _point(raw: Any) -> Optional[Point]:
    if not isinstance(raw, (list, tuple)) or len(raw) < 2:
        return None
    try:
        return (float(raw[0]), float(raw[1]))
    except (TypeError, ValueError):
        return None


def _placed_point(raw: Any) -> Optional[Point]:
    """A bare position, unless it is the artifacts' "no position recorded" sentinel.

    Exactly [0, 0] is what both artifacts emit when they have no coordinate for something, not a
    coordinate: every `text_labels` entry in `cad_model.json` carries it (a known upstream gap),
    as do circles and blocks whose bounding box is null, and a block *definition* in
    `dxf_semantic.json` carries it as a base point because it is a definition, not a placement.
    Nothing in a real submission is drawn at the origin -- the sample's own geometry starts
    around 530 000 mm -- but a drawing whose plot happens to sit near it would otherwise have
    thousands of unplaced entities attributed to whichever storey plan covers the origin, which
    is a far worse answer than "this one has no position", and a much harder one to notice.
    """
    point = _point(raw)
    if point is None or point == (0.0, 0.0):
        return None
    return point


def _points_extent(raw: Any) -> Optional[Tuple[Point, Tuple[float, float]]]:
    """Centre and size of a point list, ignoring any third ordinate."""
    if not isinstance(raw, (list, tuple)):
        return None
    xs: List[float] = []
    ys: List[float] = []
    for item in raw:
        point = _point(item)
        if point is not None:
            xs.append(point[0])
            ys.append(point[1])
    if not xs:
        return None
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    return ((min_x + max_x) / 2.0, (min_y + max_y) / 2.0), (max_x - min_x, max_y - min_y)


def _bbox_locate(raw: Any) -> Optional[Tuple[Point, Tuple[float, float]]]:
    """Centre and size of a `{min_x, min_y, max_x, max_y}` bounding box."""
    if not isinstance(raw, dict):
        return None
    try:
        min_x, min_y = float(raw["min_x"]), float(raw["min_y"])
        max_x, max_y = float(raw["max_x"]), float(raw["max_y"])
    except (KeyError, TypeError, ValueError):
        return None
    return ((min_x + max_x) / 2.0, (min_y + max_y) / 2.0), (abs(max_x - min_x), abs(max_y - min_y))


def _locate_semantic(entity: Dict[str, Any]) -> Tuple[Optional[Point], Extent]:
    """Where a `dxf_semantic.json` entity is drawn.

    The artifact stores a different geometry shape per entity type (an insert point for text and
    blocks, a centre and radius for arcs, a point list for polylines), so each is reduced to the
    one point that best stands for it.
    """
    geometry = entity.get("geometry")
    if not isinstance(geometry, dict):
        return None, None

    for key in ("points", "vertices", "control_points", "fit_points"):
        found = _points_extent(geometry.get(key))
        if found is not None:
            return found

    start, end = _point(geometry.get("start")), _point(geometry.get("end"))
    if start is not None and end is not None:
        return (((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0),
                (abs(end[0] - start[0]), abs(end[1] - start[1])))

    centre = _point(geometry.get("center"))
    if centre is not None:
        try:
            radius = abs(float(geometry.get("radius") or 0.0))
        except (TypeError, ValueError):
            radius = 0.0
        return centre, (radius * 2.0, radius * 2.0)

    for key in ("insert", "base_point", "centroid", "text_midpoint", "defpoint"):
        point = _placed_point(geometry.get(key))
        if point is not None:
            return point, None
    return None, None


def _locate_cad(entity: Dict[str, Any]) -> Tuple[Optional[Point], Extent]:
    """Where a `cad_model.json` entity is drawn.

    Note the known upstream gap this exposes rather than papers over: every TEXT entity in this
    artifact is positioned at [0, 0], so text labels cannot be attributed to a floor from here.
    They are reported in the unassigned bucket, and `labels.json` carries the real per-floor text
    from `dxf_semantic.json`, which does hold their insertion points.
    """
    found = _bbox_locate(entity.get("bounding_box"))
    if found is not None:
        return found

    found = _points_extent(entity.get("boundary_points"))
    if found is not None:
        return found

    start, end = _point(entity.get("start")), _point(entity.get("end"))
    if start is not None and end is not None:
        return (((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0),
                (abs(end[0] - start[0]), abs(end[1] - start[1])))

    geometry = entity.get("geometry")
    if isinstance(geometry, dict):
        found = _bbox_locate(geometry.get("bounding_box"))
        if found is not None:
            return found
        centre = _placed_point(geometry.get("center"))
        if centre is not None:
            try:
                size = (abs(float(geometry.get("width") or 0.0)), abs(float(geometry.get("height") or 0.0)))
            except (TypeError, ValueError):
                size = None
            return centre, size

    for key in ("position", "center", "centroid", "insert"):
        point = _placed_point(entity.get(key))
        if point is not None:
            return point, None
    return None, None


# --------------------------------------------------------------------------- slices

def _floor_header(floor: _Floor, omitted: Optional[List[str]] = None) -> Dict[str, Any]:
    """The block every sliced file carries, so a file read on its own says what it is."""
    header: Dict[str, Any] = {
        "key": floor.key,
        "name": floor.name,
        "kind": floor.kind,
        "view_indices": sorted(floor.view_indices),
        "boxes_mm": [list(box) for box in floor.boxes],
        "note": "A slice of the whole-job artifact of the same name, filtered to this floor. "
                "No value here is recomputed.",
    }
    if omitted:
        header["omitted"] = omitted
    return header


def _semantic_slice(floor: _Floor, source: Dict[str, Any], entities: List[Dict[str, Any]]) -> Dict[str, Any]:
    present = {str(e.get("layer") or "") for e in entities}
    layers = [l for l in (source.get("layers") or []) if isinstance(l, dict) and str(l.get("name") or "") in present]
    return {
        "_floor": _floor_header(floor),
        "source_file": source.get("source_file"),
        "units": source.get("units"),
        "layer_count": len(layers),
        "layers": layers,
        "entity_count": len(entities),
        "entities": entities,
        # Whole-drawing parse warnings, not per-floor: repeated on each slice because a floor
        # read on its own should not look cleaner than the parse actually was.
        "warnings": source.get("warnings") or [],
        "errors": source.get("errors") or [],
    }


_CAD_ENTITY_LISTS = (
    "walls", "doors", "windows", "rooms", "symbols", "text_labels", "arcs", "circles",
    "blocks", "hatches", "leaders", "unknown_entities", "room_candidates",
)

# `{list name}` -> the `{name}_count` field the whole-job artifact reports alongside it.
_CAD_COUNT_FIELDS = {
    "walls": "wall_count", "doors": "door_count", "windows": "window_count",
    "rooms": "room_count", "symbols": "symbol_count", "text_labels": "text_label_count",
    "arcs": "arc_count", "circles": "circle_count", "blocks": "block_count",
    "hatches": "hatch_count", "leaders": "leader_count", "unknown_entities": "unknown_count",
}


def _cad_slice(
    floor: _Floor,
    source: Dict[str, Any],
    document: Dict[str, Any],
    per_list: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """One document of `cad_model.json`, filtered to this floor's entities.

    The derived sections are filtered by the entity ids that survived rather than by geometry of
    their own, which is what keeps them consistent with the lists above them: a relationship
    between two walls belongs to this floor exactly when both of its walls do.
    """
    entity_ids = {
        str(e.get("entity_id"))
        for name in _CAD_ENTITY_LISTS
        for e in per_list.get(name, [])
        if e.get("entity_id")
    }
    omitted: List[str] = []
    document_count = source.get("document_count")
    if isinstance(document_count, int) and document_count > 1:
        omitted.append(
            f"This job's cad_model.json holds {document_count} documents; only the first is "
            f"sliced, because the plan-view boxes were measured from it."
        )

    def _pairs(items: Any, key_a: str, key_b: str) -> List[Dict[str, Any]]:
        kept = [
            p for p in (items or [])
            if isinstance(p, dict)
            and str(p.get(key_a)) in entity_ids and str(p.get(key_b)) in entity_ids
        ]
        if len(kept) > _MAX_PAIR_ENTRIES:
            omitted.append(
                f"{len(kept)} pairs matched this floor; the first {_MAX_PAIR_ENTRIES} are kept "
                f"so the file stays openable."
            )
            return kept[:_MAX_PAIR_ENTRIES]
        return kept

    topology = document.get("topology") or {}
    sliced_topology = {
        "wall_relationships": _pairs(topology.get("wall_relationships"), "entity_id_a", "entity_id_b"),
        "opening_candidates": _pairs(topology.get("opening_candidates"), "entity_id_a", "entity_id_b"),
    }
    for key in ("connected_wall_count", "parallel_wall_count", "perpendicular_wall_count"):
        if key in topology:
            # Whole-drawing totals, kept under their original names but marked, because a
            # per-floor recount is not what the pipeline computed and inventing one here would
            # be a second, disagreeing answer to a question the artifact already answers.
            sliced_topology[f"{key}_whole_drawing"] = topology[key]

    sliced: Dict[str, Any] = {"source_file": document.get("source_file")}
    for name in _CAD_ENTITY_LISTS:
        sliced[name] = per_list.get(name, [])
    for name, count_field in _CAD_COUNT_FIELDS.items():
        sliced[count_field] = len(per_list.get(name, []))
    sliced["entity_count"] = sum(len(per_list.get(name, [])) for name in _CAD_ENTITY_LISTS)

    type_counts: Dict[str, int] = {}
    for name in _CAD_ENTITY_LISTS:
        for entity in per_list.get(name, []):
            key = str(entity.get("type") or entity.get("cad_type") or name.upper())
            type_counts[key] = type_counts.get(key, 0) + 1
    sliced["type_counts"] = dict(sorted(type_counts.items()))

    present_layers = {str(e.get("layer") or "") for name in _CAD_ENTITY_LISTS for e in per_list.get(name, [])}
    layer_table = document.get("layer_table") or {}
    sliced["layer_table"] = {k: v for k, v in layer_table.items() if k in present_layers}

    sliced["line_groups"] = [
        g for g in (document.get("line_groups") or [])
        if isinstance(g, dict) and entity_ids.intersection(str(i) for i in (g.get("entity_ids") or []))
    ]
    sliced["evidence_records"] = [
        r for r in (document.get("evidence_records") or [])
        if isinstance(r, dict) and str(r.get("entity_id")) in entity_ids
    ]
    sliced["topology"] = sliced_topology
    sliced["warnings"] = document.get("warnings") or []

    return {
        "_floor": _floor_header(floor, omitted),
        "document_count": 1,
        "total_entities": sliced["entity_count"],
        "global_type_counts": sliced["type_counts"],
        "source_folder": source.get("source_folder", ""),
        "documents": [sliced],
        "warnings": source.get("warnings") or [],
    }


def _labels_slice(
    floor: _Floor,
    placements: List[Dict[str, Any]],
    depiction: Dict[str, Any],
) -> Dict[str, Any]:
    """Every text annotation drawn on this floor, with what the label resolved to overall.

    This is the artifact for auditing the depiction logic (16 BATH labels -> 13 bathrooms): the
    per-floor occurrences are what the physical count was summed from, so a count that looks
    wrong can be checked against the labels that produced it, floor by floor.
    """
    counts: Dict[str, int] = {}
    for placement in placements:
        key = str(placement.get("text") or "").strip().upper()
        if key:
            counts[key] = counts.get(key, 0) + 1

    known = depiction.get("labels") or {}
    views = set(floor.view_indices)
    labels = []
    for text, occurrences in sorted(counts.items()):
        resolved = known.get(text) or {}
        per_view = resolved.get("per_view") or {}
        labels.append({
            "label": text,
            "occurrences_on_this_floor": occurrences,
            "occurrences_in_drawing": resolved.get("occurrences"),
            "per_view": {k: v for k, v in per_view.items() if _int_or_none(k) in views},
            "physical_count_whole_building": resolved.get("physical_count"),
            "basis": resolved.get("basis", ""),
        })

    return {
        "_floor": _floor_header(floor),
        "label_count": len(labels),
        "placement_count": len(placements),
        "labels": labels,
        "placements": placements,
    }


def _int_or_none(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _units_slice(floor: _Floor, design: Dict[str, Any], floor_name: str) -> Dict[str, Any]:
    """The unit schedule for this storey, straight out of `design.json`."""
    units = [
        u for u in (design.get("units") or [])
        if isinstance(u, dict) and str(u.get("floor") or "").lower() == floor_name
    ]
    areas = [u.get("area_sqm") for u in units if isinstance(u.get("area_sqm"), (int, float))]
    payload: Dict[str, Any] = {
        "_floor": _floor_header(floor),
        "floor": floor_name,
        "unit_count": len(units),
        "units": units,
        "unit_area_sqm": round(sum(areas), 2) if areas else 0.0,
        "units_missing_area": [u.get("label") for u in units if not isinstance(u.get("area_sqm"), (int, float))],
        "dwellings": (design.get("dwellings_by_floor") or {}).get(floor_name),
        # Whole-building figures, for the comparison the floor view is usually opened to make.
        "whole_building": {
            "floors_present": design.get("floors_present") or [],
            "total_unit_area_sqm": design.get("total_unit_area_sqm"),
            "dwellings_by_floor": design.get("dwellings_by_floor") or {},
        },
        "warnings": [w for w in (design.get("warnings") or []) if floor_name and floor_name in str(w).lower()],
    }
    if not floor_name:
        payload["note"] = (
            "No storey name was resolved for this plan view, and the unit schedule is keyed by "
            "storey name - so no unit can be attributed here. The labels drawn inside this view "
            "are in labels.json."
        )
    return payload


def _rooms_slice(
    floor: _Floor,
    spatial: Dict[str, Any],
    debug: Dict[str, Any],
    assigner: _Assigner,
) -> Dict[str, Any]:
    """Detected rooms, wall edges and openings on this floor.

    Openings carry no coordinate of their own -- they are matched to a wall, not placed -- so
    each is attributed to the floor of the wall it was matched to. An opening whose wall is not
    on any floor, and every `unmatched_opening` (which by definition has no wall), stays in the
    unassigned bucket rather than being guessed onto a storey.
    """
    rooms = [
        r for r in (spatial.get("rooms") or [])
        if isinstance(r, dict) and assigner.key_for(_point(r.get("centroid"))) == floor.key
    ]
    room_ids = {str(r.get("id")) for r in rooms}

    network = spatial.get("wall_network") or {}
    edges = []
    wall_floor: Dict[str, str] = {}
    for edge in (network.get("edges") or []):
        if not isinstance(edge, dict):
            continue
        start, end = _point(edge.get("start")), _point(edge.get("end"))
        if start is None or end is None:
            key = UNASSIGNED_KEY
        else:
            key = assigner.key_for(
                ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0),
                (abs(end[0] - start[0]), abs(end[1] - start[1])),
            )
        wall_floor.setdefault(str(edge.get("wall_id")), key)
        if key == floor.key:
            edges.append(edge)

    node_ids = {str(e.get("start_node")) for e in edges} | {str(e.get("end_node")) for e in edges}
    nodes = [n for n in (network.get("nodes") or []) if isinstance(n, dict) and str(n.get("id")) in node_ids]

    openings = [
        o for o in (spatial.get("openings") or [])
        if isinstance(o, dict) and wall_floor.get(str(o.get("wall_id")), UNASSIGNED_KEY) == floor.key
    ]
    unmatched = spatial.get("unmatched_openings") or [] if floor.key == UNASSIGNED_KEY else []

    polygons = (debug.get("relationships") or {}).get("room_polygons") or {}
    return {
        "_floor": _floor_header(floor),
        "room_count": len(rooms),
        "rooms": rooms,
        "room_polygons": {k: v for k, v in polygons.items() if k in room_ids} if isinstance(polygons, dict) else {},
        "wall_edge_count": len(edges),
        "wall_edges": edges,
        "wall_nodes": nodes,
        "opening_count": len(openings),
        "openings": openings,
        "unmatched_openings": unmatched,
        "spatial_containment": [
            c for c in (spatial.get("spatial_containment") or [])
            if isinstance(c, dict) and str(c.get("room_id")) in room_ids
        ],
        "whole_building_summary": spatial.get("summary") or {},
        "warnings": spatial.get("warnings") or [],
    }


def _compliance_slice(floor: _Floor, report: Dict[str, Any], floor_name: str) -> Dict[str, Any]:
    """The report's findings that speak about this storey.

    Matched by the storey's name appearing in the evaluation, with the fields it matched on
    recorded -- a rule is attributed to a floor because it says so, and the slice shows where it
    said it rather than asking anyone to take the attribution on trust. Rules that name no storey
    (plot area, coverage) are plot-level and appear on no floor; the whole-job
    `compliance_report.json` remains the complete list.
    """
    evaluations: List[Dict[str, Any]] = []
    if floor_name:
        pattern = re.compile(rf"\b{re.escape(floor_name)}\b", re.I)
        for evaluation in (report.get("evaluations") or []):
            if not isinstance(evaluation, dict):
                continue
            matched = sorted({
                key for key, value in (evaluation.get("evidence") or {}).items()
                if pattern.search(json.dumps(value, ensure_ascii=False))
            })
            if pattern.search(str(evaluation.get("rule_name") or "")):
                matched.append("rule_name")
            if not matched:
                continue
            evaluations.append({**evaluation, "matched_this_floor_on": matched})

    return {
        "_floor": _floor_header(floor),
        "floor": floor_name,
        "evaluation_count": len(evaluations),
        "evaluations": evaluations,
        "whole_report_summary": report.get("summary") or {},
        "generated_at": report.get("generated_at"),
        "note": "Findings that name this storey. A rule stated at plot level (area, coverage, "
                "setback) applies to the whole submission and is not repeated per floor - see "
                "compliance_report.json for the complete list.",
    }


def _summary_slice(
    floor: _Floor,
    floor_name: str,
    counts: Dict[str, int],
    site: Dict[str, Any],
) -> Dict[str, Any]:
    return {
        "_floor": _floor_header(floor),
        "floor": floor_name,
        "kind": floor.kind,
        "view_indices": sorted(floor.view_indices),
        "duplicate_views_folded_in": sorted(floor.duplicate_views),
        "boxes_mm": [list(box) for box in floor.boxes],
        "clearances_m": floor.clearances_m,
        "built_up_sqm": floor.built_up_sqm,
        "counts": counts,
        "notes": floor.notes,
        "plot": {
            "plot_area_sqm": site.get("plot_area_sqm"),
            "match_method": site.get("match_method"),
            "corroborated": site.get("corroborated"),
        },
    }


# --------------------------------------------------------------------------- entry point

def build_floor_artifacts(job_dir: "Path | str", *, job_id: Optional[str] = None) -> Dict[str, Any]:
    """Write `{job_dir}/floors/` and return the index that describes it.

    Never raises for missing or unreadable inputs and never guesses a storey: with no
    `site_geometry.json` (the plot geometry did not reconcile against the certificate, so there
    are no plan views to slice by) the index records `available: false` with the reason, and the
    UI reports that instead of showing an empty picker.
    """
    job_path = Path(job_dir)
    floors_dir = job_path / FLOORS_DIRNAME
    resolved_job_id = job_id or job_path.name

    site = _read_json(job_path / "site_geometry.json")
    if site is None:
        return _write_index(floors_dir, resolved_job_id, [], reason=(
            "This run has no measured plot geometry (site_geometry.json), so the drawing's "
            "storey plans were never located. Floors are identified from the plot boundary "
            "copies the compliance flow reconciles against the municipal certificate - without "
            "that, there is nothing to slice by."
        ))

    design = _read_json(job_path / "design.json") or {}
    views = _plan_views(site)
    if not views:
        return _write_index(floors_dir, resolved_job_id, [], reason=(
            "Plot geometry was measured but no plan-view boxes were recorded for this run. "
            "Re-run the job to produce them."
        ))

    floors = _build_floors(views, design)
    assigner = _Assigner(floors)

    semantic = _read_json(job_path / "dxf_semantic.json") or {}
    cad = _read_json(job_path / "cad_model.json") or {}
    spatial = _read_json(job_path / "building_spatial_model.json") or {}
    debug = _read_json(job_path / "spatial_debug.json") or {}
    report = _read_json(job_path / "compliance_report.json") or {}

    semantic_by_floor = assigner.partition(semantic.get("entities") or [], _locate_semantic)
    placements_by_floor = _placements_by_floor(semantic_by_floor)

    document = ((cad.get("documents") or [{}])[0]) or {}
    cad_by_list: Dict[str, Dict[str, List[Dict[str, Any]]]] = {
        name: assigner.partition(document.get(name) or [], _locate_cad)
        for name in _CAD_ENTITY_LISTS
    }

    entries: List[Dict[str, Any]] = []
    for floor in floors:
        floor_dir = floors_dir / floor.key
        floor_name = floor.floor_name

        semantic_entities = semantic_by_floor.get(floor.key, [])
        per_list = {name: cad_by_list[name].get(floor.key, []) for name in _CAD_ENTITY_LISTS}
        placements = placements_by_floor.get(floor.key, [])
        rooms = _rooms_slice(floor, spatial, debug, assigner)
        units = _units_slice(floor, design, floor_name)
        compliance = _compliance_slice(floor, report, floor_name)

        counts = {
            "semantic_entities": len(semantic_entities),
            "cad_entities": sum(len(v) for v in per_list.values()),
            "text_placements": len(placements),
            "rooms": rooms["room_count"],
            "openings": rooms["opening_count"],
            "units": units["unit_count"],
            "compliance_findings": compliance["evaluation_count"],
        }

        payloads = {
            "summary": _summary_slice(floor, floor_name, counts, site),
            "dxf_semantic": _semantic_slice(floor, semantic, semantic_entities),
            "cad_model": _cad_slice(floor, cad, document, per_list),
            "labels": _labels_slice(floor, placements, site.get("depiction") or {}),
            "units": units,
            "rooms": rooms,
            "compliance": compliance,
        }

        files = []
        for artifact, filename in FLOOR_ARTIFACTS.items():
            path = floor_dir / filename
            _write_json(path, payloads[artifact])
            files.append({
                "artifact": artifact,
                "filename": filename,
                "size_bytes": path.stat().st_size,
            })

        entries.append({
            "key": floor.key,
            "name": floor.name,
            "kind": floor.kind,
            "rank": floor.rank,
            "view_indices": sorted(floor.view_indices),
            "boxes_mm": [list(box) for box in floor.boxes],
            "clearances_m": floor.clearances_m,
            "notes": floor.notes,
            "counts": counts,
            "files": files,
        })

    LOGGER.info("floors: %d floor(s) written for job %s (%s)", len(entries), resolved_job_id,
                ", ".join(e["key"] for e in entries))
    return _write_index(floors_dir, resolved_job_id, entries, reason="")


def _placements_by_floor(semantic_by_floor: Dict[str, List[Dict[str, Any]]]) -> Dict[str, List[Dict[str, Any]]]:
    """Text annotations, per floor, reduced to what a label audit needs."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for key, entities in semantic_by_floor.items():
        placements = []
        for entity in entities:
            text = str(entity.get("text_content") or "").strip()
            if not text:
                continue
            point, _ = _locate_semantic(entity)
            placements.append({
                "text": text,
                "entity_id": entity.get("entity_id"),
                "type": entity.get("type"),
                "layer": entity.get("layer"),
                "position": [point[0], point[1]] if point else None,
            })
        out[key] = sorted(placements, key=lambda p: (str(p["text"]), str(p["entity_id"])))
    return out


def _write_index(
    floors_dir: Path,
    job_id: str,
    floors: List[Dict[str, Any]],
    *,
    reason: str,
) -> Dict[str, Any]:
    index = {
        "job_id": job_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "available": bool(floors),
        "reason": reason,
        "floor_count": len(floors),
        "artifacts": dict(FLOOR_ARTIFACTS),
        "floors": floors,
    }
    _write_json(floors_dir / INDEX_FILENAME, index)
    return index


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        LOGGER.warning("floors: %s is unreadable (%s)", path, exc)
        return None
    return payload if isinstance(payload, dict) else None


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
