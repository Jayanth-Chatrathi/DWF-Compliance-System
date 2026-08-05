"""Plot-planning compliance engine: DesignModel vs municipal PlanningRules.

This is a separate regime from engine.py (which checks interior egress: corridor/door widths,
exits, accessibility). The municipal conditions embedded in the Sharjah plot certificate are
*plot-level* planning rules - permitted use, height envelope, setbacks, mezzanine restriction,
parking, corridor frontage, coverage - so they get their own evaluators here. Both engines emit
the same compliance.models.ComplianceReport shape.

Every evaluation carries an explicit method + confidence + recommendation so the report never
over-claims: text-derived facts (floors, use) are high-confidence; annotation-derived geometry
(setback) is medium and flagged for survey verification; things the drawing does not state
(parking count) are WARNINGs, not silent passes.

Three rules read the *resolved* extraction rather than raw text. `_setback` and `_coverage` take
measured geometry (below); `_mezzanine` takes the per-storey label placement that
`design/depiction.py` derives from the same reconciled plot copies. That last one matters because
the mezzanine clause is a floor-scoped carve-out from a plot-wide permission: the plot permits
residential, the mezzanine does not, and only a per-storey view of what is drawn can tell whether
the carve-out is breached. Reading unit labels alone, this rule could only ever say "use not
labelled" and warn - on a drawing that draws three kitchens and a studio on the mezzanine plan.
Each still falls back to its previous behaviour when the plan views were not resolved.

Two of those rules are no longer annotation-derived when the extraction pipeline's geometry is
available. `design.site_geometry` measures the plot boundary and the building outline out of
`dxf_semantic.json` and reconciles them against the certificate's own plot area/dimensions; when
that succeeds, `_setback` and `_coverage` report measured figures at high confidence and
`_plot_corroboration` records the agreement as a check in its own right. When it does not, every
one of them falls back to exactly the previous behaviour -- so an unreadable or absent extraction
degrades the report's confidence rather than its correctness.

The distinction matters most for setback. On the sample submission the modal SETBACK callout is
3 m and the annotation-derived rule passed, while the measured clear distances to the four plot
edges are 3.000 / 0.000 / 0.000 / 1.930 m: a callout is a stated design dimension, not the
minimum clear setback, and only the geometry can tell them apart.
"""

from __future__ import annotations

from typing import List, Optional

from design.models import DesignModel
from design.site_geometry import SiteGeometry
from guidelines.models import PlanningRules

from .models import ComplianceReport, RuleEvaluation, utc_now_iso

_STATUSES = ("PASSED", "FAILED", "WARNING", "NOT_APPLICABLE")

# Confidence for a figure measured off reconciled plot geometry. Deliberately below 1.0: the
# polygons are the drawing's, not a surveyor's, and which edge fronts the road is inferred.
_MEASURED_CONFIDENCE = 0.85

# A certificate condition permitting construction up to a plot boundary is surfaced in the
# setback recommendation, so a zero measured clearance is read against the right clause. Both a
# proximity word *and* a boundary word are required: on the sample, matching either alone pulls in
# "...(QR Code attached)" and "matches the adjacent building in height, color and architectural
# style", neither of which says anything about building on the boundary.
_ADJACENCY_TOKENS = ("adjacent", "adjoin", "abut", "party wall", "attached to")
_BOUNDARY_TOKENS = ("plot", "boundary", "neighbor", "neighbour", "wall")

# Below this, an edge is coincident with the plot boundary (built against it) rather than set
# back by a small amount. One millimetre at the pipeline's canonical scale - drafting noise is
# far smaller than any real setback, and a genuine gap is metres, not millimetres.
_ON_BOUNDARY_TOLERANCE_M = 0.001


def evaluate_plot_compliance(
    design: DesignModel,
    rules: PlanningRules,
    site: Optional[SiteGeometry] = None,
) -> ComplianceReport:
    """Evaluate a design against the plot's planning conditions.

    `site` is the measured plot geometry from `design.site_geometry`, or None when the
    extraction artifacts were unavailable or could not be reconciled against the certificate.
    """
    # The plot certificate is authoritative for the plot number; adopt it when the design's own
    # candidates corroborate it (the drawing cannot elect its own subject plot -- its title block
    # and the survey's parcel labels routinely disagree; see design/annotations.build_design_model).
    if rules.plot.plot_no and rules.plot.plot_no in (design.plot_no_candidates or [design.plot_no]):
        design.plot_no = rules.plot.plot_no
        design.plot_no_source = "certificate"

    evaluations: List[RuleEvaluation] = [
        _height(design, rules),
        _use(design, rules),
        _mezzanine(design, rules),
        _setback(design, rules, site),
        _parking(design, rules),
        _corridor_frontage(design, rules),
        _coverage(design, rules, site),
        _plot_corroboration(design, rules, site),
    ]
    summary = {
        "total": len(evaluations),
        "passed": sum(1 for e in evaluations if e.status == "PASSED"),
        "failed": sum(1 for e in evaluations if e.status == "FAILED"),
        "warning": sum(1 for e in evaluations if e.status == "WARNING"),
        "not_applicable": sum(1 for e in evaluations if e.status == "NOT_APPLICABLE"),
        "verdict": overall_verdict(evaluations),
    }
    return ComplianceReport(
        source_knowledge_model=design.source_drawing,
        generated_at=utc_now_iso(),
        summary=summary,
        evaluations=evaluations,
    )


def overall_verdict(evaluations: List[RuleEvaluation]) -> str:
    if any(e.status == "FAILED" for e in evaluations):
        return "NON_COMPLIANT"
    if any(e.status == "WARNING" for e in evaluations):
        return "CONDITIONAL"
    return "COMPLIANT"


# --------------------------------------------------------------------------- rules

def _entity(design: DesignModel) -> str:
    return f"plot {design.plot_no}" if design.plot_no else "plot"


def _height(design: DesignModel, rules: PlanningRules) -> RuleEvaluation:
    permitted = list(rules.permitted_floors or [])
    permitted_code = rules.height_code or "n/a"
    design_code = design.height_code or design.height_code_annotated or "n/a"
    extra = [f for f in design.occupiable_floors if permitted and f not in permitted]
    if not permitted:
        status, conf = "WARNING", 0.4
    else:
        status, conf = ("PASSED", 0.9) if not extra else ("FAILED", 0.9)
    return RuleEvaluation(
        rule_id="R-PLOT-HEIGHT",
        rule_name="Building height within permitted envelope",
        status=status,
        entity=_entity(design),
        page_id=None,
        evidence={
            "required": permitted_code,
            "observed": design_code,
            "permitted_floors": permitted,
            "design_floors": design.occupiable_floors,
            "floors_over_limit": extra,
            "method": "DXF floor-label text",
            "recommendation": "" if status == "PASSED" else "Reduce floors to the permitted envelope.",
        },
        confidence=conf,
        provenance={"design": "floor-plan/level labels", "rule": "planning conditions certificate"},
    )


def _use(design: DesignModel, rules: PlanningRules) -> RuleEvaluation:
    permitted = set(rules.permitted_use or [])
    observed = {("residential" if u == "studio" else u) for u in design.uses_present}
    disallowed = sorted(observed - permitted) if permitted else []
    if not permitted:
        status, conf = "WARNING", 0.4
    else:
        status, conf = ("PASSED", 0.8) if not disallowed else ("FAILED", 0.8)
    return RuleEvaluation(
        rule_id="R-PLOT-USE",
        rule_name="Permitted land use",
        status=status,
        entity=_entity(design),
        page_id=None,
        evidence={
            "required": sorted(permitted),
            "observed": sorted(observed),
            "disallowed_uses": disallowed,
            "method": "DXF unit/room labels (studio treated as residential typology)",
            "recommendation": "" if status != "FAILED" else f"Remove non-permitted use(s): {disallowed}.",
        },
        confidence=conf,
        provenance={"design": "unit labels", "rule": "planning conditions - permitted use"},
    )


def _mezzanine(design: DesignModel, rules: PlanningRules) -> RuleEvaluation:
    if "mezzanine" not in design.floors_present:
        return RuleEvaluation(
            rule_id="R-PLOT-MEZZ-USE", rule_name="Mezzanine use restriction",
            status="NOT_APPLICABLE", entity=_entity(design), page_id=None,
            evidence={"reason": "no mezzanine floor in design"}, confidence=0.9, provenance={},
        )
    if rules.mezzanine_residential_allowed is not False:
        return RuleEvaluation(
            rule_id="R-PLOT-MEZZ-USE",
            rule_name="Mezzanine use restriction (no residential)",
            status="NOT_APPLICABLE", entity=_entity(design), page_id=None,
            evidence={
                "required": "unrestricted",
                "observed": "mezzanine present; the conditions restrict its use",
                "method": "planning conditions",
                "recommendation": "No mezzanine use restriction in the conditions.",
            },
            confidence=0.6,
            provenance={"rule": "planning conditions - mezzanine clause"},
        )

    # What the drawing actually puts on the mezzanine. Both figures come from the depiction pass
    # (design/depiction.py), which partitions the sheet's labels by the storey plan they are drawn
    # in -- so they are per-storey counts of objects, not label tallies. Until this rule read them
    # it reported "the mezzanine unit use is not labelled in the drawing" on a drawing that draws
    # three kitchens and a studio there, which is the single condition this certificate carries
    # that a drawing can outright disprove.
    dwellings = int((design.dwellings_by_floor or {}).get("mezzanine", 0) or 0)
    homes = [u.label for u in design.units if u.floor == "mezzanine" and u.kind in ("residential", "studio")]
    # Distinguish "the plans were read and showed nothing" from "the plans were never resolved".
    # Only the first can clear the rule; the second is the old WARNING and must stay one.
    resolved = bool(design.dwellings_by_floor) or bool(design.view_floors)

    if dwellings or homes:
        found = []
        if dwellings:
            # Counted per storey plan, one kitchen per dwelling; a studio's kitchenette is not
            # always labelled KITCHEN, so the two are reported side by side rather than summed.
            found.append(f"{dwellings} dwelling(s) by kitchen count")
        if homes:
            found.append(f"{len(homes)} unit(s) labelled as a home ({', '.join(homes)})")
        status, conf = "FAILED", _MEASURED_CONFIDENCE
        observed = "residential accommodation drawn on the mezzanine plan: " + " and ".join(found)
        note = (
            f"The certificate permits residential use on this plot but expressly withholds it on "
            f"the mezzanine, and the mezzanine plan draws {' and '.join(found)}. This is a direct "
            f"conflict with the mezzanine clause, not a plot-wide use question - the plot-wide "
            f"permission does not reach this floor. Remove the residential accommodation from the "
            f"mezzanine or apply to vary the condition."
        )
    elif resolved:
        status, conf = "PASSED", _MEASURED_CONFIDENCE
        observed = "no dwelling drawn on the mezzanine plan"
        note = ""
    else:
        # No plan views resolved, so nothing can be said about what is drawn where.
        status, conf = "WARNING", 0.4
        observed = "mezzanine units present; use not labelled and the storey plans were not resolved"
        note = (
            "Mezzanine is present and residential use is prohibited on it, but the storey plans "
            "could not be resolved, so what is drawn on the mezzanine is unknown. Verify the "
            "mezzanine is commercial/office only."
        )

    return RuleEvaluation(
        rule_id="R-PLOT-MEZZ-USE",
        rule_name="Mezzanine use restriction (no residential)",
        status=status,
        entity=_entity(design),
        page_id=None,
        evidence={
            "required": "commercial/office only",
            "observed": observed,
            "mezzanine_dwellings": dwellings,
            "mezzanine_home_units": homes,
            "studios_present": design.studios_present,
            "method": "per-storey label placement (design/depiction.py) against the mezzanine clause"
                      if resolved else "DXF labels (storey plans not resolved)",
            "recommendation": note,
        },
        confidence=conf,
        provenance={
            "design": "labels placed inside the mezzanine storey plan",
            "rule": "planning conditions - mezzanine clause",
        },
    )


def _adjacency_conditions(rules: PlanningRules) -> List[str]:
    """Certificate conditions that appear to permit building up to a plot boundary."""
    out: List[str] = []
    for condition in rules.conditions or []:
        text = str(condition).lower()
        if any(t in text for t in _ADJACENCY_TOKENS) and any(t in text for t in _BOUNDARY_TOKENS):
            out.append(str(condition))
    return out


def _setback(design: DesignModel, rules: PlanningRules, site: Optional[SiteGeometry]) -> RuleEvaluation:
    req_vals = [v for v in (rules.setback_side_m, rules.setback_rear_m) if v is not None]
    required = max(req_vals) if req_vals else None
    if site is not None and site.edges and required is not None:
        return _setback_measured(design, rules, site, required)
    return _setback_annotated(design, rules, required, unmeasured_reason=(
        "no plot boundary could be reconciled from the drawing's geometry" if required is not None
        else "the conditions state no setback requirement"
    ))


def _setback_measured(
    design: DesignModel,
    rules: PlanningRules,
    site: SiteGeometry,
    required: float,
) -> RuleEvaluation:
    """Evaluate setback from measured plot-edge clearances.

    Which plot edge fronts the road is not recoverable from geometry alone, and the front is the
    one edge the conditions exempt (they allow a projection there instead of a setback). Rather
    than guess, this exempts the *single most favourable* edge and tests the rest: if the second
    smallest clearance still falls short, the design breaches the setback under every possible
    frontage assignment, which is a conclusion the drawing supports without knowing the road side.

    The clearances come from the view that constrains the building most, not from the one coverage
    was measured on - a setback binds on the tightest storey (see SiteGeometry.binding_clearances_m).

    Breaches are *described* in three groups, because they are not the same finding.

    An edge the building outline **crosses** is an encroachment: the design occupies land outside
    the plot. A clearance alone cannot express this -- it is a distance, so it bottoms out at 0.0
    and reads identically to a building placed neatly against the line (see
    design/site_geometry.PlotEdge.encroachment_m). Conflating them told a reviewer the sample's
    submission was "built hard against the boundary", and offered the certificate's party-wall
    condition as the possible explanation, for an outline that in fact oversails the boundary by
    2.075 m across 18.5 m -- 38.39 m² outside the plot.

    An edge at (effectively) zero clearance but *not* crossed is built hard against the boundary,
    which the certificate may expressly permit - the sample's conditions say "Adjacent to the
    neighboring plot as shown in the statement". An edge that merely falls short of the
    requirement has no such reading. All three count toward the verdict: the exemption is a
    human's call, not this engine's, so nothing is auto-applied. Only the wording distinguishes
    them, so a reviewer is not told that a deliberately attached party wall, a 1.1 m shortfall and
    an encroachment onto the neighbour's land are the same defect.
    """
    clearances = site.binding_clearances_m(exempt_edges=1)
    # The best case for the design: treat the tightest edge as the exempt frontage.
    regulated = clearances[1:] if len(clearances) > 1 else clearances
    breaches = [c for c in regulated if c + 1e-6 < required]
    # Measured on the greatest-extent outline, which is the storey that would cross first.
    encroaching = site.encroaching_edges()
    # A frontage exemption permits a projection over the *street*, not occupation of a
    # neighbouring plot, so an encroachment can never be excused into a PASS by setting the
    # tightest edge aside.
    status = "PASSED" if not breaches and not encroaching else "FAILED"

    # "Built to the boundary" rather than "short of the requirement": below one drawing unit
    # (1 mm at the pipeline's canonical scale) is a deliberate coincident line, not a gap.
    on_boundary = [c for c in breaches if c <= _ON_BOUNDARY_TOLERANCE_M]
    short = [c for c in breaches if c > _ON_BOUNDARY_TOLERANCE_M]

    adjacency = _adjacency_conditions(rules)
    if status == "PASSED":
        recommendation = ""
    else:
        parts: List[str] = []
        if encroaching:
            worst = encroaching[0]
            area = site.encroachment_area_sqm
            parts.append(
                f"the building outline crosses {len(encroaching)} plot edge(s), extending up to "
                f"{worst.encroachment_m:g} m beyond the boundary over {worst.encroachment_width_m:g} m "
                f"of its length" + (f" ({area:g} m² outside the plot)" if area else "")
            )
        if short:
            parts.append(
                f"{len(short)} plot edge(s) fall short of the required {required:g} m "
                f"({', '.join(f'{c:g} m' for c in short)})"
            )
        if on_boundary:
            # An encroaching edge also measures 0 m clear; say which zero this is.
            qualifier = " without crossing it" if encroaching else ""
            parts.append(
                f"{len(on_boundary)} edge(s) are built hard against the boundary (0 m){qualifier}"
            )
        recommendation = (
            "; ".join(parts).capitalize()
            + f". Measured clear distances to the four plot edges: "
            + f"{', '.join(f'{c:g} m' for c in clearances)}. This holds whichever edge is the "
            "road frontage, since only one edge can be exempt. "
        )
        if on_boundary and adjacency:
            recommendation += (
                "The zero-clearance edge(s) may be covered by the certificate condition "
                f"permitting construction adjacent to the neighbouring plot (\"{adjacency[0]}\") - "
                "confirm that before treating them as breaches. "
            )
        if encroaching:
            recommendation += (
                "The encroachment is a separate and more serious finding, and is NOT explained by "
                "a party-wall/adjacency condition: permission to build up to a boundary is not "
                "permission to build across it. "
            )
            front_note = (rules.setback_front_note or "").strip()
            if front_note:
                recommendation += (
                    f"If the crossed edge is the road frontage, the clause governing a projection "
                    f"beyond the plot line is the certificate's front-setback note (\"{front_note}\"), "
                    f"which covers decorative projections and canopies rather than floor area; if it "
                    f"is a side or rear boundary, no condition on this certificate permits it. "
                )
            recommendation += (
                "Confirm the building outline against a stamped survey before acting on this - the "
                "outline is the drawing's own linework, not a surveyed footprint. "
            )
        if short:
            recommendation += "The shortfall(s) above are not explained by that condition."
        elif not adjacency and not encroaching:
            recommendation += "Reduce the building outline to the required setback."

    # Headline "as designed" figure. A deliberately attached boundary is not the number to quote
    # against a setback requirement when a genuine shortfall exists, so the tightest shortfall
    # wins; with no shortfall (only boundary-attached edges) the tightest regulated edge stands.
    observed = min(short) if short else (min(regulated) if regulated else None)

    annotated = design.annotated_setback_m
    if annotated is not None and observed is not None and abs(annotated - observed) > 0.25:
        recommendation = (
            f"The SETBACK callouts read {annotated:g} m but the building measures {observed:g} m "
            "to the nearest regulated boundary - the callout states a design dimension, not the "
            "minimum clear setback. " + recommendation
        ).strip()

    return RuleEvaluation(
        rule_id="R-PLOT-SETBACK",
        rule_name="Minimum setback (side & rear)",
        status=status,
        entity=_entity(design),
        page_id=None,
        evidence={
            "required_m": required,
            "observed_m": observed,
            # Reported separately from observed_m/clearance, which are distances and so cannot
            # go below zero: without these an encroachment is indistinguishable from a building
            # placed exactly on the line.
            "encroachment_area_sqm": site.encroachment_area_sqm,
            "encroaching_edges": [
                {"edge_index": e.index, "beyond_boundary_m": e.encroachment_m,
                 "along_edge_m": e.encroachment_width_m}
                for e in encroaching
            ],
            # Per-edge figures for the view coverage was measured on, so the two rules' numbers
            # can be reconciled; `binding_clearances_m` is the set the verdict actually used.
            "measured_clearances_m": [{"edge_length_m": e.length_m, "clearance_m": e.clearance_m,
                                       "encroachment_m": e.encroachment_m}
                                      for e in site.edges],
            "binding_clearances_m": clearances,
            "regulated_clearances_m": regulated,
            "frontage_exempt_clearance_m": clearances[0] if len(clearances) > 1 else None,
            "edges_short_of_requirement_m": short,
            "edges_built_on_boundary": len(on_boundary),
            "views_measured": site.view_count,
            "annotated_setback_m": annotated,
            "setback_callouts": len(design.setbacks),
            "adjacency_conditions": adjacency,
            "method": "measured clear distance from the plot boundary to the building outline "
                      f"({site.plot_layer!r} layer, reconciled against the certificate by "
                      f"{site.match_method}; tightest of {site.view_count} view(s))",
            "recommendation": recommendation,
        },
        confidence=_MEASURED_CONFIDENCE,
        provenance={
            "design": f"plot boundary {site.plot_entity_id} / building outline {site.footprint_entity_id}",
            "source": site.source,
            "rule": "planning conditions - setback",
        },
    )


def _setback_annotated(
    design: DesignModel,
    rules: PlanningRules,
    required: "float | None",
    unmeasured_reason: str,
) -> RuleEvaluation:
    """Fallback: the modal SETBACK callout, at the medium confidence it deserves."""
    observed = design.annotated_setback_m
    if required is None or observed is None:
        status, conf = "WARNING", 0.4
    else:
        status, conf = ("PASSED", 0.6) if observed + 1e-6 >= required else ("FAILED", 0.6)
    return RuleEvaluation(
        rule_id="R-PLOT-SETBACK",
        rule_name="Minimum setback (side & rear)",
        status=status,
        entity=_entity(design),
        page_id=None,
        evidence={
            "required_m": required,
            "observed_m": observed,
            "setback_callouts": len(design.setbacks),
            "method": "SETBACK callouts on plans (modal as-drawn value)",
            "not_measured_because": unmeasured_reason,
            "recommendation": "Confidence is medium - verify clear setback against the dimensioned/surveyed site plan.",
        },
        confidence=conf,
        provenance={"design": "SETBACK annotations", "rule": "planning conditions - setback"},
    )


def _parking(design: DesignModel, rules: PlanningRules) -> RuleEvaluation:
    mandatory = bool(design.studios_present) or bool(rules.parking_mandatory)
    if not mandatory:
        return RuleEvaluation(
            rule_id="R-PLOT-PARKING", rule_name="Parking provision",
            status="NOT_APPLICABLE", entity=_entity(design), page_id=None,
            evidence={"reason": "parking not mandatory (no studio units)", "rule": rules.parking_note},
            confidence=0.7, provenance={},
        )
    trigger = "studio units present" if design.studios_present else "parking mandatory per conditions"
    return RuleEvaluation(
        rule_id="R-PLOT-PARKING",
        rule_name="Parking provision (mandatory - studios present)",
        status="WARNING",
        entity=_entity(design),
        page_id=None,
        evidence={
            "required": f"Parking mandatory ({trigger}); the conditions waive parking only 'without studios'.",
            "observed": design.parking_annotations or "no parking callouts found",
            "method": "DXF parking callouts (count/adequacy not auto-verified)",
            "recommendation": "Confirm the provided parking count meets the municipal parking calculation.",
        },
        confidence=0.5,
        provenance={"rule": "planning conditions - parking clause"},
    )


def _corridor_frontage(design: DesignModel, rules: PlanningRules) -> RuleEvaluation:
    has_shops = any(u.kind == "commercial" for u in design.units)
    has_corridor = design.commercial_corridor_width_m is not None
    if has_shops and has_corridor:
        status, note = "PASSED", "Commercial shops front the commercial corridor, as permitted."
    else:
        status, note = "NOT_APPLICABLE", "No commercial-corridor frontage to assess."
    return RuleEvaluation(
        rule_id="R-PLOT-CORRIDOR-FRONTAGE",
        rule_name="Commercial frontage on corridor (permission)",
        status=status,
        entity=_entity(design),
        page_id=None,
        evidence={
            "required": "Shops permitted facing the commercial corridor",
            "observed": f"{sum(1 for u in design.units if u.kind == 'commercial')} commercial unit(s); corridor "
                        + (f"{design.commercial_corridor_width_m:g} m" if has_corridor else "not found"),
            "commercial_corridor_width_m": design.commercial_corridor_width_m,
            "commercial_units": [u.label for u in design.units if u.kind == "commercial"],
            "method": "DXF labels",
            "recommendation": note,
        },
        confidence=0.7,
        provenance={"rule": "planning conditions - shops facing commercial corridor"},
    )


def _coverage(design: DesignModel, rules: PlanningRules, site: Optional[SiteGeometry]) -> RuleEvaluation:
    if site is not None and site.plot_area_sqm > 0:
        # Still informational rather than pass/fail: the plot conditions state no coverage limit
        # (it lives in the approved area-requirements manual). What changes is that there is now
        # a measured number to check against that manual instead of "not found in vector text".
        spread_lo, spread_hi = site.built_up_spread_sqm
        return RuleEvaluation(
            rule_id="R-PLOT-COVERAGE",
            rule_name="Built-up coverage (measured, informational)",
            status="WARNING",
            entity=_entity(design),
            page_id=None,
            evidence={
                "observed_pct": site.coverage_pct,
                "built_up_area_sqm": site.built_up_area_sqm,
                "plot_area_sqm": site.plot_area_sqm,
                "annotated_pct": design.built_up_pct,
                "views_measured": site.view_count,
                "built_up_range_sqm": [spread_lo, spread_hi],
                "required": "per approved manual (not in plot conditions)",
                "method": "building outline area within the plot boundary, measured from the "
                          f"{site.footprint_layer!r} layer across {site.view_count} view(s)",
                "recommendation": (
                    f"As-designed coverage measures {site.coverage_pct:g}% "
                    f"({site.built_up_area_sqm:g} m2 of {site.plot_area_sqm:g} m2). Check it "
                    "against the approved area-requirements manual."
                ),
            },
            confidence=_MEASURED_CONFIDENCE,
            provenance={
                "design": f"building outline {site.footprint_entity_id} within plot {site.plot_entity_id}",
                "source": site.source,
            },
        )
    if design.built_up_pct is None:
        return RuleEvaluation(
            rule_id="R-PLOT-COVERAGE", rule_name="Built-up coverage",
            status="NOT_APPLICABLE", entity=_entity(design), page_id=None,
            evidence={
                "reason": "Built-up percentage not found in vector text and no coverage limit is stated in the plot conditions.",
                "note": "Coverage is governed by the approved area-requirements manual; read the fee/area table for the as-designed %.",
                "method": "DXF text",
            },
            confidence=0.5, provenance={},
        )
    return RuleEvaluation(
        rule_id="R-PLOT-COVERAGE",
        rule_name="Built-up coverage (informational)",
        status="WARNING",
        entity=_entity(design),
        page_id=None,
        evidence={
            "observed_pct": design.built_up_pct,
            "required": "per approved manual (not in plot conditions)",
            "method": "DXF text",
            "recommendation": "Check the as-designed built-up % against the approved area-requirements manual.",
        },
        confidence=0.5,
        provenance={},
    )


def _plot_corroboration(
    design: DesignModel,
    rules: PlanningRules,
    site: Optional[SiteGeometry],
) -> RuleEvaluation:
    """Do the drawing and the certificate describe the same plot?

    Everything else in this report assumes they do. That assumption can fail in a way nothing
    else here would catch: a DWG embeds the *neighbouring* plots' certificates as well as its
    own, so the OCR step can pair the design with the wrong one, and a resubmitted drawing can
    carry a superseded certificate. The plot boundary polygon and the certificate's stated area
    and dimensions are fully independent sources, so their agreement is a real check.
    """
    stated_area = rules.plot.area_sqm
    stated_dims = sorted(v for v in (rules.plot.dimensions_m or {}).values() if isinstance(v, (int, float)))

    if site is None:
        return RuleEvaluation(
            rule_id="R-PLOT-AREA-CORROBORATION",
            rule_name="Drawing corroborates the certificate's plot",
            status="WARNING",
            entity=_entity(design),
            page_id=None,
            evidence={
                "required": f"{stated_area:g} m2 per certificate" if stated_area else "plot area per certificate",
                "observed": "no plot boundary polygon could be measured from the drawing",
                "reason": "extraction artifacts absent, or no polygon matched the certificate's plot",
                "method": "geometry vs certificate",
                "recommendation": "Confirm by eye that the drawing and the attached certificate "
                                  "refer to the same plot; the geometric cross-check could not run.",
            },
            confidence=0.4,
            provenance={"rule": "plot certificate - area and dimensions"},
        )

    measured_dims = sorted({round(e.length_m, 2) for e in site.edges})
    if not site.corroborated:
        # The plot was picked by layer name because the certificate stated nothing to match.
        status, conf = "WARNING", 0.5
        note = ("The certificate states neither a plot area nor plot dimensions, so the boundary "
                "was identified by layer name alone and could not be cross-checked.")
    else:
        area_delta = abs(site.plot_area_sqm - float(stated_area)) if stated_area else 0.0
        status, conf = "PASSED", 0.95
        note = (f"The drawing's plot boundary measures {site.plot_area_sqm:g} m2 "
                f"({' x '.join(f'{d:g}' for d in measured_dims)} m), matching the certificate"
                + (f" to within {area_delta:.2f} m2." if stated_area else " dimensions."))

    return RuleEvaluation(
        rule_id="R-PLOT-AREA-CORROBORATION",
        rule_name="Drawing corroborates the certificate's plot",
        status=status,
        entity=_entity(design),
        page_id=None,
        evidence={
            "required": (f"{stated_area:g} m2" if stated_area else "")
                        + (f" ({' x '.join(f'{d:g}' for d in stated_dims)} m)" if stated_dims else "")
                        or "not stated on the certificate",
            "observed": f"{site.plot_area_sqm:g} m2 ({' x '.join(f'{d:g}' for d in measured_dims)} m)",
            "certificate_area_sqm": stated_area,
            "measured_area_sqm": site.plot_area_sqm,
            "certificate_dimensions_m": stated_dims,
            "measured_side_lengths_m": measured_dims,
            "match_method": site.match_method,
            "plot_no": rules.plot.plot_no,
            "method": "plot boundary polygon vs certificate-stated area/dimensions",
            "recommendation": "" if status == "PASSED" else note,
            "note": note,
        },
        confidence=conf,
        provenance={
            "design": f"plot boundary {site.plot_entity_id} on layer {site.plot_layer!r}",
            "source": site.source,
            "rule": "plot certificate - area and dimensions",
        },
    )
