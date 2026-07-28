"""Plot-planning compliance engine: DesignModel vs municipal PlanningRules.

This is a separate regime from engine.py (which checks interior egress: corridor/door widths,
exits, accessibility). The municipal conditions embedded in the Sharjah plot certificate are
*plot-level* planning rules - permitted use, height envelope, setbacks, mezzanine restriction,
parking, corridor frontage, coverage - so they get their own evaluators here. Both engines emit
the same compliance.models.ComplianceReport shape.

Every evaluation carries an explicit method + confidence + recommendation so the report never
over-claims: text-derived facts (floors, use) are high-confidence; annotation-derived geometry
(setback) is medium and flagged for survey verification; things the drawing does not state
(mezzanine use, parking count) are WARNINGs, not silent passes.
"""

from __future__ import annotations

from typing import List

from design.models import DesignModel
from guidelines.models import PlanningRules

from .models import ComplianceReport, RuleEvaluation, utc_now_iso

_STATUSES = ("PASSED", "FAILED", "WARNING", "NOT_APPLICABLE")


def evaluate_plot_compliance(design: DesignModel, rules: PlanningRules) -> ComplianceReport:
    """Evaluate a design against the plot's planning conditions."""
    # The plot certificate is authoritative for the plot number; adopt it when the design's own
    # candidates corroborate it (the frequency heuristic can pick a neighbour plot on busy sheets).
    if rules.plot.plot_no and rules.plot.plot_no in (design.plot_no_candidates or [design.plot_no]):
        design.plot_no = rules.plot.plot_no

    evaluations: List[RuleEvaluation] = [
        _height(design, rules),
        _use(design, rules),
        _mezzanine(design, rules),
        _setback(design, rules),
        _parking(design, rules),
        _corridor_frontage(design, rules),
        _coverage(design, rules),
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
    if rules.mezzanine_residential_allowed is False:
        # The drawing does not label mezzanine unit use; residential is prohibited there.
        status = "WARNING"
        note = (
            "Mezzanine is present and residential use is prohibited on it, but the mezzanine "
            "unit use is not labelled in the drawing. Verify the mezzanine is commercial/office only."
        )
        conf = 0.4
    else:
        status, note, conf = "NOT_APPLICABLE", "No mezzanine use restriction in the conditions.", 0.6
    return RuleEvaluation(
        rule_id="R-PLOT-MEZZ-USE",
        rule_name="Mezzanine use restriction (no residential)",
        status=status,
        entity=_entity(design),
        page_id=None,
        evidence={
            "required": "commercial/office only" if rules.mezzanine_residential_allowed is False else "unrestricted",
            "observed": "mezzanine units present; use not labelled",
            "studios_present": design.studios_present,
            "method": "DXF labels (mezzanine unit use not stated)",
            "recommendation": note,
        },
        confidence=conf,
        provenance={"rule": "planning conditions - mezzanine clause"},
    )


def _setback(design: DesignModel, rules: PlanningRules) -> RuleEvaluation:
    req_vals = [v for v in (rules.setback_side_m, rules.setback_rear_m) if v is not None]
    required = max(req_vals) if req_vals else None
    observed = design.annotated_setback_m
    if required is None:
        status, conf = "WARNING", 0.4
    elif observed is None:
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


def _coverage(design: DesignModel, rules: PlanningRules) -> RuleEvaluation:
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
