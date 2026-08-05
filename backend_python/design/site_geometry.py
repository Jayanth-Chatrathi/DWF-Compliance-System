"""Measure the plot and the building outline from the extraction pipeline's geometry.

Why this module exists
----------------------
`annotations.py` reads what the drawing *says* (SETBACK callouts, AREA= labels). This module
reads what the drawing *is*: the actual plot boundary polygon and the building outline drawn
inside it, from `dxf_semantic.json` -- the first stage of `process_dwg.py`, which until now
never reached the compliance report at all.

That upgrades two rules from "the drawing claims 3 m" to "the drawing measures 3.000 m", which
is not a cosmetic difference: on the sample submission the modal SETBACK callout is 3 m and the
rule passed, while the measured clear distances to the four plot edges are 3.000 / 0.000 /
0.000 / 1.930 m. A callout states design intent for one dimension; it is not the minimum clear
setback, and only the geometry knows the difference.

Why only the plot, and not rooms/doors/egress
---------------------------------------------
The rest of the extraction output is not yet trustworthy enough to carry a pass/fail:

- `cad_model.json`'s DOOR entities are individual primitives of a door *symbol* (median bounding
  box long side 76.6 mm on the sample, 963 of them for a couple of dozen real doors), not
  openings, so a 900 mm door-width rule fails almost all of them for no real reason.
- `building_spatial_model.json` reports 1515 of 2339 door/window entities attributed to no wall,
  and its `spatial_containment` is empty for most rooms, so room->door counts cannot support an
  exit-presence rule.
- The polygonized rooms carry no labels (there is no text in `entity_registry.json` at all, and
  `cad_model.json`'s text positions are all `[0, 0]`), and on the sample none of the 13 tenancy
  labels falls inside any of the 102 room polygons -- the tenancies themselves are not among the
  detected faces.

The plot layer is different: it is a small number of clean closed polylines, and -- crucially --
it can be *reconciled against the municipal certificate*, which independently states the plot
area and dimensions. Geometry is only adopted here when it agrees with that certificate, so a
wrong polygon fails closed to the annotation-derived path rather than silently replacing it.

Units
-----
Every coordinate in `dxf_semantic.json` is millimetres: `dwg/parser.py` scales the raw drawing
by `DWG_ASSUMED_UNIT` on load and records the result as `units.canonical_unit`. Everything this
module returns is metres or square metres, converted once at the boundary, because
`guidelines.models.PlanningRules` is in metres. The single exception is `PlanView.box_mm`, which
stays in the drawing's canonical millimetres and says so in its name: it is not a measurement but
a selector, used to ask which plan view an entity in another artifact is drawn inside, and those
artifacts hold raw millimetre coordinates. Converting it would mean converting back at every use.
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .annotations import clean_text
from .depiction import DepictionAnalysis, analyse_depiction, infer_view_floors, plan_view_boxes

LOGGER = logging.getLogger(__name__)

# Layer names that conventionally carry the site/plot boundary. Used only as a last-resort
# selector when the certificate states neither a plot area nor plot dimensions to match against.
_PLOT_LAYER_TOKENS = ("plot", "site", "boundary")

# A candidate is accepted as *the* plot when its area is within this fraction of the
# certificate's, or its side lengths are within this fraction of the certificate's dimensions.
# 2% absorbs drafting slop without admitting a differently-sized neighbouring plot.
_AREA_TOLERANCE = 0.02
_SIDE_TOLERANCE = 0.02

# A building outline must occupy a plausible share of the plot, and must lie mostly inside it.
# Not *entirely* inside: on the sample the outline deliberately oversails the front boundary
# (the certificate permits a decorative projection) and touches two boundaries outright where
# construction is attached to the neighbour, so strict containment finds nothing at all.
_MIN_FOOTPRINT_SHARE = 0.05
_MAX_FOOTPRINT_SHARE = 0.999
_MIN_INSIDE_SHARE = 0.70

# Ignore polygons smaller than this (mm^2). Drawing furniture and hatch fragments produce
# thousands of sub-square-metre faces that can never be a plot or a building.
_MIN_POLYGON_AREA_MM2 = 1_000.0

_MM2_PER_M2 = 1_000_000.0
_MM_PER_M = 1_000.0

# Below this a point outside the plot is drafting noise on a coincident line, not an
# encroachment. One millimetre at the pipeline's canonical scale, matching the tolerance
# compliance/plot_engine uses to call an edge "built against the boundary".
_ENCROACHMENT_EPSILON_MM = 1.0

# Tenancy labels that name the storey they are drawn on, used to put a floor name to a plan view
# (the floor-plan titles themselves are unplaced -- see depiction.infer_view_floors).
_FLOOR_MARKERS = {
    "SHOP-": "ground",
    "MEZZANINE-": "mezzanine",
    "FLAT-": "first",
    "APARTMENT-": "first",
}


@dataclass
class PlotEdge:
    """One edge of the plot boundary and the building's clear distance from it."""

    index: int
    length_m: float
    clearance_m: float
    # How far the building outline pushes *past* this edge, outside the plot, and over what
    # length of the edge it does so. `clearance_m` is a shapely distance and so can never go
    # below zero: a building that oversails the boundary and one built exactly against it both
    # measure 0.0 and are indistinguishable without these. They are not the same finding -- one
    # may be permitted by a party-wall condition, the other is an encroachment on land that
    # isn't the applicant's.
    encroachment_m: float = 0.0
    encroachment_width_m: float = 0.0

    @property
    def encroaches(self) -> bool:
        return self.encroachment_m > 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PlanView:
    """One drawn storey: its plot copy, the outline inside it, and what that view measures.

    The per-view figures already existed but were spread across three lists ordered three
    different ways -- `view_clearances_m` by plot entity id, `depiction.view_boxes` left to
    right, `built_up_spread_sqm` by area -- so joining "the mezzanine's box" to "the mezzanine's
    clearances" outside this module meant re-deriving an ordering, and getting it wrong silently
    attributes one storey's setback to another. They are joined here, where the pairing that
    produced them is still in hand, and indexed by box so the index matches `depiction.per_view`.
    """

    index: int                                         # index into depiction.view_boxes
    box_mm: List[float] = field(default_factory=list)  # [min_x, min_y, max_x, max_y], drawing units
    floor: str = ""                                    # "" when no label names this view's storey
    plot_entity_id: str = ""
    footprint_entity_id: str = ""
    built_up_sqm: float = 0.0
    clearances_m: List[float] = field(default_factory=list)
    # Set when this view redraws a storey another view already carries; its content belongs to
    # that view's floor rather than to a storey of its own.
    duplicate_of: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SiteGeometry:
    """Measured plot/building geometry, reconciled against the municipal certificate."""

    source: str = ""                                   # the dxf_semantic.json it was read from
    plot_area_sqm: float = 0.0
    plot_side_lengths_m: List[float] = field(default_factory=list)
    plot_polygon_m: List[List[float]] = field(default_factory=list)

    footprint_area_sqm: float = 0.0                    # the outline's own area
    built_up_area_sqm: float = 0.0                     # the part of it inside the plot
    coverage_pct: float = 0.0                          # built_up / plot
    footprint_polygon_m: List[List[float]] = field(default_factory=list)
    # The part of the outline lying outside the plot (footprint - built_up). Non-zero means the
    # building as drawn crosses its own boundary, which is a different and more serious finding
    # than a short setback -- and one that a zero clearance alone cannot express.
    encroachment_area_sqm: float = 0.0

    edges: List[PlotEdge] = field(default_factory=list)

    # How the polygons were chosen, so a reviewer can find them in the drawing.
    plot_layer: str = ""
    plot_entity_id: str = ""
    footprint_layer: str = ""
    footprint_entity_id: str = ""
    match_method: str = ""                             # certificate-area | certificate-dimensions | layer-name
    corroborated: bool = False                         # did the certificate confirm the plot?

    # A submission sheet draws the same plot once per view. Agreement between those views is the
    # cheapest available confidence signal, so the spread is reported rather than hidden.
    view_count: int = 0
    # How many objects the drawing's repeated labels actually represent. The plot copies counted
    # above are one per drawn storey, which is the partition needed to tell "16 BATH labels" from
    # "13 bathrooms" -- see design/depiction.py.
    depiction: DepictionAnalysis = field(default_factory=DepictionAnalysis)
    built_up_spread_sqm: Tuple[float, float] = (0.0, 0.0)
    # Edge clearances for every view, not just the greatest-extent one used for coverage. A
    # setback applies to the whole building, so the binding case is the tightest storey.
    view_clearances_m: List[List[float]] = field(default_factory=list)
    # The same per-view facts joined to the box and storey each belongs to -- see PlanView. This
    # is what lets a consumer work one storey at a time; `view_clearances_m` above stays as it is
    # because `binding_clearances_m` only needs the set, not which storey produced which.
    plan_views: List[PlanView] = field(default_factory=list)

    warnings: List[str] = field(default_factory=list)

    @property
    def min_clearance_m(self) -> float:
        return min((e.clearance_m for e in self.edges), default=0.0)

    def clearances_m(self) -> List[float]:
        """Edge clearances of the view coverage was measured on."""
        return [e.clearance_m for e in self.edges]

    def binding_clearances_m(self, exempt_edges: int = 1) -> List[float]:
        """Clearances (ascending) of the view that constrains the setback most.

        A sheet draws the same plot once per storey, and coverage picks the *largest* built
        extent - which is not necessarily the storey coming closest to a boundary. On the sample
        the greatest-extent view measures 1.93 m to one side while another measures 1.91 m, so
        evaluating only the former would understate the breach.

        `exempt_edges` mirrors the evaluator's frontage allowance: the tightest edge is set aside
        before comparing, since geometry cannot say which edge faces the road. Views are then
        ordered by their remaining clearances, smallest first, and the tightest is returned.
        Comparing the whole sorted list (not just its first element) keeps ties deterministic.
        """
        views = [sorted(v) for v in (self.view_clearances_m or []) if v]
        if not views and self.edges:
            views = [sorted(self.clearances_m())]
        if not views:
            return []
        return min(views, key=lambda v: (v[exempt_edges:] or v, v))

    def encroaching_edges(self) -> List[PlotEdge]:
        """Plot edges the building outline crosses, worst first."""
        return sorted((e for e in self.edges if e.encroaches),
                      key=lambda e: e.encroachment_m, reverse=True)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["edges"] = [e.to_dict() for e in self.edges]
        payload["built_up_spread_sqm"] = list(self.built_up_spread_sqm)
        payload["depiction"] = self.depiction.to_dict()
        payload["plan_views"] = [v.to_dict() for v in self.plan_views]
        return payload


# --------------------------------------------------------------------------- entry point

def read_site_geometry(
    extraction_dir: "Path | str | None",
    *,
    plot_area_sqm: Optional[float] = None,
    plot_dimensions_m: Optional[Sequence[float]] = None,
) -> Optional[SiteGeometry]:
    """Measure the plot and building outline from an extraction job directory.

    `plot_area_sqm` / `plot_dimensions_m` come from the municipal certificate and are what the
    candidate plot polygon is reconciled against. Returns None -- never raises and never guesses
    -- when the directory, the artifact, shapely, or a defensible pair of polygons is missing;
    every caller is expected to fall back to the annotation-derived path in that case.
    """
    if extraction_dir is None:
        return None
    semantic_path = Path(extraction_dir) / "dxf_semantic.json"
    if not semantic_path.exists():
        LOGGER.info("site geometry: no dxf_semantic.json under %s", extraction_dir)
        return None

    try:
        payload = json.loads(semantic_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        LOGGER.warning("site geometry: %s is unreadable (%s)", semantic_path, exc)
        return None

    return build_site_geometry(
        payload,
        source=str(semantic_path),
        plot_area_sqm=plot_area_sqm,
        plot_dimensions_m=plot_dimensions_m,
    )


def build_site_geometry(
    semantic: Dict[str, Any],
    *,
    source: str = "",
    plot_area_sqm: Optional[float] = None,
    plot_dimensions_m: Optional[Sequence[float]] = None,
) -> Optional[SiteGeometry]:
    """Pure form of `read_site_geometry`, taking an already-loaded dxf_semantic payload."""
    try:
        from shapely.geometry import LineString, Polygon
    except ImportError:  # pragma: no cover - shapely is a hard requirement, this is belt & braces
        LOGGER.warning("site geometry: shapely is not installed; skipping geometric measurement")
        return None

    warnings: List[str] = []
    unit = str(((semantic.get("units") or {}).get("canonical_unit") or "")).upper()
    if unit and unit != "MILLIMETERS":
        # Everything below divides by 1000 to reach metres; a different canonical unit would
        # silently scale every measurement, which is worse than declining to measure.
        LOGGER.warning("site geometry: canonical_unit=%r is not MILLIMETERS; skipping", unit)
        return None

    candidates = _polygon_candidates(semantic, Polygon)
    if not candidates:
        return None

    plots = _select_plot_candidates(candidates, plot_area_sqm, plot_dimensions_m)
    if not plots:
        LOGGER.info("site geometry: no plot boundary polygon could be reconciled")
        return None
    match_method, corroborated, plot_candidates = plots

    pairings = _pair_footprints(plot_candidates, candidates)
    if not pairings:
        LOGGER.info("site geometry: plot boundary found (%s) but no building outline inside it", match_method)
        return None

    # The greatest built extent within the plot is what coverage is measured against. Note this
    # is *not* necessarily the ground floor: on the sample sheet the mezzanine outline beats the
    # ground floor by 0.64 m2, and the drawing's floor-plan titles ("GROUND FLOOR PLAN", ...) all
    # live at one coordinate inside an unplaced block, so a view cannot be tied to a storey
    # spatially. Greatest-extent is the right quantity for coverage regardless of which storey
    # produces it - a mezzanine that oversails the ground floor really does cover more plot.
    # Sorting by entity id as the tie-break keeps repeated runs byte-identical.
    pairings.sort(key=lambda p: (-p.inside_area, p.plot["id"], p.footprint["id"]))
    best = pairings[0]
    # Agreement is measured between *views*, so collapse each plot copy to its own best outline
    # first. Comparing every pairing instead would read an unrelated polygon that merely happens
    # to sit inside the plot as a disagreeing view.
    per_view: Dict[str, float] = {}
    best_by_view: Dict[str, _Pairing] = {}
    for pairing in pairings:
        key = pairing.plot["id"]
        if pairing.inside_area > per_view.get(key, 0.0):
            per_view[key] = pairing.inside_area
            best_by_view[key] = pairing
    insides = sorted(per_view.values())

    plot_poly = best.plot["poly"]
    foot_poly = best.footprint["poly"]
    ring = list(plot_poly.exterior.coords)[:-1]

    edges = _measure_edges(plot_poly, foot_poly, LineString)
    # Setback is a property of the building, not of one storey: the binding case is the tightest
    # clearance anywhere on it. Coverage's greatest-extent view is not necessarily that case (on
    # the sample it measures 1.93 m to one side boundary while another view measures 1.91 m), so
    # every view is measured and the evaluator is given all of them.
    view_clearances: List[List[float]] = []
    clearances_by_plot: Dict[str, List[float]] = {}
    for key in sorted(best_by_view):
        pairing = best_by_view[key]
        view_edges = _measure_edges(pairing.plot["poly"], pairing.footprint["poly"], LineString)
        view_clearances.append([e.clearance_m for e in view_edges])
        clearances_by_plot[key] = view_clearances[-1]

    if len(insides) > 1 and (max(insides) - min(insides)) / max(insides) > 0.10:
        warnings.append(
            "The building outline differs by more than 10% between the drawing's views; "
            "the largest built extent was used. Verify the coverage figure against the area table."
        )
    if not corroborated:
        warnings.append(
            "The plot boundary was identified by layer name only - the certificate states neither "
            "a plot area nor plot dimensions to reconcile it against. Verify the measured figures."
        )

    # The plot copies just reconciled are one per drawn storey, which is exactly the partition a
    # label count needs: the sheet writes BATH once per bathroom *per view*, so without knowing
    # where the views are, every count is an upper bound. See design/depiction.py.
    boxes = plan_view_boxes(candidate["poly"] for candidate in plot_candidates)
    depiction = analyse_depiction(_label_placements(semantic), boxes)
    depiction.view_floors = infer_view_floors(depiction.labels, _FLOOR_MARKERS)
    plan_views = _plan_views(boxes, best_by_view, clearances_by_plot, depiction)

    encroachment_area = max(0.0, (foot_poly.area - best.inside_area) / _MM2_PER_M2)
    crossing = [e for e in edges if e.encroaches]
    if crossing:
        worst = max(crossing, key=lambda e: e.encroachment_m)
        warnings.append(
            f"The building outline as drawn extends beyond the plot boundary: "
            f"{encroachment_area:.2f} m² of it lies outside the plot, reaching "
            f"{worst.encroachment_m:g} m past edge {worst.index} over {worst.encroachment_width_m:g} m "
            f"of its length. This is an encroachment, not a zero setback - a building may be "
            f"permitted to sit against a boundary, but not to cross it. Verify the building "
            f"outline against a stamped survey before treating either figure as measured."
        )

    geometry = SiteGeometry(
        source=source,
        plot_area_sqm=round(plot_poly.area / _MM2_PER_M2, 2),
        plot_side_lengths_m=[e.length_m for e in edges],
        plot_polygon_m=_to_metres(ring),
        footprint_area_sqm=round(foot_poly.area / _MM2_PER_M2, 2),
        built_up_area_sqm=round(best.inside_area / _MM2_PER_M2, 2),
        coverage_pct=round(100.0 * best.inside_area / plot_poly.area, 2),
        footprint_polygon_m=_to_metres(list(foot_poly.exterior.coords)[:-1]),
        encroachment_area_sqm=round(encroachment_area, 2),
        edges=edges,
        plot_layer=best.plot["layer"],
        plot_entity_id=best.plot["id"],
        footprint_layer=best.footprint["layer"],
        footprint_entity_id=best.footprint["id"],
        match_method=match_method,
        corroborated=corroborated,
        view_count=len({p.plot["id"] for p in pairings}),
        depiction=depiction,
        built_up_spread_sqm=(round(min(insides) / _MM2_PER_M2, 2), round(max(insides) / _MM2_PER_M2, 2)),
        view_clearances_m=view_clearances,
        plan_views=plan_views,
        warnings=warnings,
    )
    LOGGER.info(
        "site geometry: plot %.2f m2 (%s), built-up %.2f m2, coverage %.1f%%, clearances %s",
        geometry.plot_area_sqm, match_method, geometry.built_up_area_sqm,
        geometry.coverage_pct, geometry.clearances_m(),
    )
    return geometry


# --------------------------------------------------------------------------- selection

@dataclass
class _Pairing:
    plot: Dict[str, Any]
    footprint: Dict[str, Any]
    inside_area: float


def _polygon_candidates(semantic: Dict[str, Any], polygon_cls: Any) -> List[Dict[str, Any]]:
    """Every closed polygon in the drawing, as shapely polygons keyed by layer and entity id."""
    out: List[Dict[str, Any]] = []
    for entity in semantic.get("entities") or []:
        if not isinstance(entity, dict):
            continue
        geometry = entity.get("geometry")
        if not isinstance(geometry, dict):
            continue
        raw = geometry.get("points") or geometry.get("vertices")
        if not isinstance(raw, list):
            continue
        pts = [(float(p[0]), float(p[1])) for p in raw if isinstance(p, (list, tuple)) and len(p) >= 2]
        if len(pts) >= 4 and pts[0] == pts[-1]:
            pts = pts[:-1]
        if len(pts) < 3:
            continue
        try:
            poly = polygon_cls(pts)
            if not poly.is_valid:
                # Self-touching outlines are common in CAD; buffer(0) is shapely's standard repair.
                poly = poly.buffer(0)
            if poly.is_empty or poly.geom_type != "Polygon" or poly.area <= _MIN_POLYGON_AREA_MM2:
                continue
        except Exception:  # a malformed polyline must not abort the whole measurement
            continue
        out.append({
            "poly": poly,
            "layer": str(entity.get("layer") or ""),
            "id": str(entity.get("entity_id") or ""),
        })
    # Deterministic order regardless of how the artifact was serialized.
    out.sort(key=lambda c: (c["id"], c["layer"]))
    return out


def _select_plot_candidates(
    candidates: Sequence[Dict[str, Any]],
    plot_area_sqm: Optional[float],
    plot_dimensions_m: Optional[Sequence[float]],
) -> Optional[Tuple[str, bool, List[Dict[str, Any]]]]:
    """Pick the polygons that are the plot boundary, preferring certificate corroboration.

    Returns (match_method, corroborated, candidates). A submission sheet redraws the plot once
    per view, so this deliberately returns *all* matching copies -- picking between them is the
    footprint pairing's job.
    """
    if plot_area_sqm and plot_area_sqm > 0:
        target = float(plot_area_sqm) * _MM2_PER_M2
        matched = [c for c in candidates if abs(c["poly"].area - target) / target <= _AREA_TOLERANCE]
        if matched:
            return "certificate-area", True, matched

    dims = [float(d) for d in (plot_dimensions_m or []) if isinstance(d, (int, float)) and d > 0]
    if dims:
        matched = [c for c in candidates if _sides_match(c["poly"], dims)]
        if matched:
            return "certificate-dimensions", True, matched

    named = [c for c in candidates if any(tok in c["layer"].lower() for tok in _PLOT_LAYER_TOKENS)]
    if named:
        # Without a certificate figure the only defensible choice is the largest boundary-layer
        # polygon: the plot contains everything drawn on it.
        largest = max(c["poly"].area for c in named)
        return "layer-name", False, [c for c in named if c["poly"].area >= largest * (1 - _AREA_TOLERANCE)]

    return None


def _sides_match(poly: Any, dims: Sequence[float]) -> bool:
    """True when the polygon's side lengths cover every certificate dimension."""
    ring = list(poly.exterior.coords)[:-1]
    if len(ring) < 3:
        return False
    sides = [
        math.dist(ring[i], ring[(i + 1) % len(ring)]) / _MM_PER_M
        for i in range(len(ring))
    ]
    for want in dims:
        if not any(abs(s - want) <= want * _SIDE_TOLERANCE for s in sides):
            return False
    return True


def _pair_footprints(
    plot_candidates: Sequence[Dict[str, Any]],
    candidates: Sequence[Dict[str, Any]],
) -> List[_Pairing]:
    """Every (plot, building outline) pairing worth considering, with the built area inside."""
    plot_ids = {c["id"] for c in plot_candidates}
    pairings: List[_Pairing] = []
    for plot in plot_candidates:
        plot_area = plot["poly"].area
        for cand in candidates:
            if cand["id"] in plot_ids:
                continue
            area = cand["poly"].area
            if not (plot_area * _MIN_FOOTPRINT_SHARE <= area <= plot_area * _MAX_FOOTPRINT_SHARE):
                continue
            try:
                inside = plot["poly"].intersection(cand["poly"]).area
            except Exception:
                continue
            if inside <= 0 or inside / area < _MIN_INSIDE_SHARE:
                continue
            pairings.append(_Pairing(plot=plot, footprint=cand, inside_area=inside))
    return pairings


def _plan_views(
    boxes: Sequence[Tuple[float, float, float, float]],
    best_by_view: Dict[str, _Pairing],
    clearances_by_plot: Dict[str, List[float]],
    depiction: DepictionAnalysis,
) -> List[PlanView]:
    """Join each plan-view box to the pairing, floor and clearances measured on it.

    The join is by box, not by position in either list, because the two orderings genuinely
    differ: `plan_view_boxes` sorts left to right and collapses identical boxes (a sheet draws
    the plot outline and the setting-out layout over each other), while the pairings are keyed by
    plot entity id. Several plot copies can therefore share one box; the greatest built extent
    among them is the one reported, matching how coverage picks its view.
    """
    if not boxes:
        return []

    index_of = {tuple(box): i for i, box in enumerate(boxes)}
    best_for_box: Dict[int, Tuple[str, _Pairing]] = {}
    for plot_id in sorted(best_by_view):
        pairing = best_by_view[plot_id]
        try:
            bounds = tuple(round(float(v), 3) for v in pairing.plot["poly"].bounds)
        except (AttributeError, TypeError, ValueError):
            continue
        index = index_of.get(bounds)
        if index is None:
            continue
        current = best_for_box.get(index)
        if current is None or pairing.inside_area > current[1].inside_area:
            best_for_box[index] = (plot_id, pairing)

    views: List[PlanView] = []
    for index, box in enumerate(boxes):
        view = PlanView(
            index=index,
            box_mm=[float(v) for v in box],
            floor=depiction.view_floors.get(index, ""),
            duplicate_of=depiction.duplicate_views.get(index),
        )
        found = best_for_box.get(index)
        if found is not None:
            plot_id, pairing = found
            view.plot_entity_id = plot_id
            view.footprint_entity_id = str(pairing.footprint["id"])
            view.built_up_sqm = round(pairing.inside_area / _MM2_PER_M2, 2)
            view.clearances_m = list(clearances_by_plot.get(plot_id, []))
        views.append(view)
    return views


def _label_placements(semantic: Dict[str, Any]) -> List[Tuple[str, float, float]]:
    """Every text annotation in the drawing, with the point it is placed at."""
    placements: List[Tuple[str, float, float]] = []
    for entity in semantic.get("entities") or []:
        if not isinstance(entity, dict):
            continue
        text = clean_text(str(entity.get("text_content") or ""))
        if not text:
            continue
        geometry = entity.get("geometry") or {}
        point = geometry.get("insert") or geometry.get("base_point") or geometry.get("centroid")
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        try:
            placements.append((text, float(point[0]), float(point[1])))
        except (TypeError, ValueError):
            continue
    return placements


def _measure_edges(plot_poly: Any, foot_poly: Any, linestring_cls: Any) -> List[PlotEdge]:
    """Length, clear distance and any encroachment past each edge of a plot polygon.

    `edge.distance(foot_poly)` is a magnitude and cannot go negative, so on its own it reports a
    building that crosses the boundary as 0.0 -- identical to one built neatly against it. The
    part of the outline lying outside the plot is measured separately and attributed to whichever
    edge it escaped past, so the two cases can be told apart downstream.
    """
    ring = list(plot_poly.exterior.coords)[:-1]
    outside = foot_poly.difference(plot_poly)
    # Signed area of the ring: positive is counter-clockwise, so the outward normal of a
    # directed edge (dx, dy) is (dy, -dx). A clockwise ring flips it.
    twice_area = sum(
        ring[i][0] * ring[(i + 1) % len(ring)][1] - ring[(i + 1) % len(ring)][0] * ring[i][1]
        for i in range(len(ring))
    )
    orientation = 1.0 if twice_area >= 0 else -1.0

    outside_points: List[Tuple[float, float]] = []
    if not outside.is_empty:
        parts = outside.geoms if hasattr(outside, "geoms") else [outside]
        for part in parts:
            exterior = getattr(part, "exterior", None)
            if exterior is not None:
                outside_points.extend((float(x), float(y)) for x, y in exterior.coords)

    edges: List[PlotEdge] = []
    for i in range(len(ring)):
        ax, ay = ring[i]
        bx, by = ring[(i + 1) % len(ring)]
        edge = linestring_cls([(ax, ay), (bx, by)])
        dx, dy = bx - ax, by - ay
        length = (dx * dx + dy * dy) ** 0.5

        depth = 0.0
        along: List[float] = []
        if length > 0:
            nx, ny = orientation * dy / length, orientation * -dx / length
            for px, py in outside_points:
                # Distance outside this edge's supporting line; a point beyond a *different*
                # edge scores <= 0 here, so each escaping region lands on the edge it crossed.
                signed = (px - ax) * nx + (py - ay) * ny
                if signed > _ENCROACHMENT_EPSILON_MM:
                    depth = max(depth, signed)
                    along.append(((px - ax) * dx + (py - ay) * dy) / length)

        edges.append(PlotEdge(
            index=i,
            length_m=round(edge.length / _MM_PER_M, 3),
            clearance_m=round(edge.distance(foot_poly) / _MM_PER_M, 3),
            encroachment_m=round(depth / _MM_PER_M, 3),
            encroachment_width_m=round((max(along) - min(along)) / _MM_PER_M, 3) if along else 0.0,
        ))
    return edges


def _to_metres(ring: Sequence[Sequence[float]]) -> List[List[float]]:
    return [[round(x / _MM_PER_M, 3), round(y / _MM_PER_M, 3)] for x, y in ring]
