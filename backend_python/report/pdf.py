"""Render the compliance result to a fixed-template PDF using reportlab (Windows-safe)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from compliance.models import ComplianceReport
from design.models import DesignModel
from guidelines.models import PlanningRules

# palette
_INK = colors.HexColor("#1f2933")
_MUTED = colors.HexColor("#67707a")
_LINE = colors.HexColor("#d5dbe1")
_HEAD_BG = colors.HexColor("#eef2f6")
_VERDICT = {
    "COMPLIANT": colors.HexColor("#1f8b4c"),
    "CONDITIONAL": colors.HexColor("#c77700"),
    "NON_COMPLIANT": colors.HexColor("#c0392b"),
}
_STATUS = {
    "PASSED": colors.HexColor("#1f8b4c"),
    "FAILED": colors.HexColor("#c0392b"),
    "WARNING": colors.HexColor("#c77700"),
    "NOT_APPLICABLE": colors.HexColor("#7a828a"),
}
_ARABIC = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]+")


def _lat(text: Any) -> str:
    """Drop Arabic glyphs (Helvetica cannot render them) and tidy leftover separators."""
    s = _ARABIC.sub("", str(text if text is not None else ""))
    s = re.sub(r"\(\s*\)", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip(" /-–")


def _styles() -> Dict[str, ParagraphStyle]:
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=9, leading=12, textColor=_INK)
    return {
        "h1": ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=18, leading=22),
        "sub": ParagraphStyle("sub", parent=base, fontSize=9.5, textColor=_MUTED),
        "h2": ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=12, leading=15,
                             spaceBefore=12, spaceAfter=5, textColor=_INK),
        "body": base,
        "small": ParagraphStyle("small", parent=base, fontSize=8, leading=10.5, textColor=_MUTED),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8.3, leading=10.8),
        "cellb": ParagraphStyle("cellb", parent=base, fontName="Helvetica-Bold", fontSize=8.3, leading=10.8),
        "th": ParagraphStyle("th", parent=base, fontName="Helvetica-Bold", fontSize=8.3, leading=10.8, textColor=_INK),
        "banner": ParagraphStyle("banner", parent=base, fontName="Helvetica-Bold", fontSize=13,
                                 leading=16, textColor=colors.white),
        "bannersub": ParagraphStyle("bannersub", parent=base, fontSize=8.5, leading=11, textColor=colors.white),
    }


def _length_m(*candidates: Optional[float]) -> str:
    """Render the first available length in metres, preferring earlier (more authoritative) sources."""
    for value in candidates:
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value:
            return f"{value:g} m"
    return "—"


def _first_present(evidence: Dict[str, Any], *keys: str) -> Any:
    """First key that is actually present and non-empty -- `or`-chaining drops a real zero.

    A measured clear setback of 0.000 m (the building built up to the boundary) is exactly the
    finding this table most needs to show, and it is falsy.
    """
    for key in keys:
        value = evidence.get(key)
        if value is None:
            continue
        if isinstance(value, (list, tuple, str, dict)) and len(value) == 0:
            continue
        return value
    return ""


def _rule() -> HRFlowable:
    return HRFlowable(width="100%", thickness=0.8, color=_LINE, spaceBefore=6, spaceAfter=8)


def _kv_table(rows: List[List[Any]], st: Dict[str, ParagraphStyle], widths) -> Table:
    data = [[Paragraph(str(k), st["th"]), Paragraph("" if v is None else str(v), st["cell"])] for k, v in rows]
    t = Table(data, colWidths=widths, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, _LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    return t


def _verdict_banner(verdict: str, summary: Dict[str, Any], st: Dict[str, ParagraphStyle]) -> Table:
    color = _VERDICT.get(verdict, _MUTED)
    label = verdict.replace("_", "-") or "UNKNOWN"
    counts = (f"{summary.get('passed', 0)} passed &nbsp;·&nbsp; {summary.get('failed', 0)} failed "
              f"&nbsp;·&nbsp; {summary.get('warning', 0)} to verify &nbsp;·&nbsp; "
              f"{summary.get('not_applicable', 0)} n/a")
    left = Paragraph(f"OVERALL: {label}", st["banner"])
    right = Paragraph(counts, st["bannersub"])
    t = Table([[left, right]], colWidths=[95 * mm, 83 * mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), color),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("ALIGN", (1, 0), (1, 0), "RIGHT"),
    ]))
    return t


def _findings_table(report: ComplianceReport, st: Dict[str, ParagraphStyle]) -> Table:
    head = [Paragraph(h, st["th"]) for h in ("Check", "Requirement", "As designed", "Status", "Conf.")]
    data = [head]
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), _HEAD_BG),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.4, _LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]
    for i, e in enumerate(report.evaluations, start=1):
        ev = e.evidence or {}
        req = _first_present(ev, "required", "required_m", "reason")
        obs = _first_present(ev, "observed", "observed_m", "observed_pct")
        if isinstance(req, list):
            req = ", ".join(map(str, req))
        if isinstance(obs, list):
            obs = ", ".join(map(str, obs))
        data.append([
            Paragraph(_lat(e.rule_name), st["cellb"]),
            Paragraph(_lat(req), st["cell"]),
            Paragraph(_lat(obs) or "—", st["cell"]),
            Paragraph(e.status.replace("_", " "), st["cellb"]),
            Paragraph(f"{e.confidence:.0%}", st["cell"]),
        ])
        style.append(("TEXTCOLOR", (3, i), (3, i), _STATUS.get(e.status, _INK)))
    t = Table(data, colWidths=[40 * mm, 52 * mm, 44 * mm, 24 * mm, 14 * mm], repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle(style))
    return t


def _recommendations(report: ComplianceReport, st: Dict[str, ParagraphStyle]) -> List[Any]:
    items: List[Any] = []
    for e in report.evaluations:
        if e.status in ("FAILED", "WARNING"):
            rec = (e.evidence or {}).get("recommendation") or ""
            if rec:
                items.append(Paragraph(f"<b>{_lat(e.rule_name)}</b> — {_lat(rec)}", st["cell"]))
                items.append(Spacer(1, 3))
    return items


def _units_table(design: DesignModel, st: Dict[str, ParagraphStyle]) -> Table:
    head = [Paragraph(h, st["th"]) for h in ("Unit", "Use", "Floor", "Area (m²)")]
    data = [head]
    for u in design.units:
        data.append([
            Paragraph(_lat(u.label), st["cell"]),
            Paragraph(u.kind.replace("_", " "), st["cell"]),
            Paragraph(u.floor or "—", st["cell"]),
            Paragraph("—" if u.area_sqm is None else f"{u.area_sqm:g}", st["cell"]),
        ])
    t = Table(data, colWidths=[45 * mm, 45 * mm, 40 * mm, 48 * mm], repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), _HEAD_BG),
        ("GRID", (0, 0), (-1, -1), 0.4, _LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
    ]))
    return t


def _conditions_list(rules: PlanningRules, st: Dict[str, ParagraphStyle]) -> List[Any]:
    out: List[Any] = []
    for i, c in enumerate(rules.conditions, start=1):
        out.append(Paragraph(f"{i}. {_lat(c)}", st["cell"]))
        out.append(Spacer(1, 2))
    return out


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(_MUTED)
    canvas.drawString(16 * mm, 10 * mm,
                      "Automated analysis by the DWG Compliance System — not an official municipal determination.")
    canvas.drawRightString(194 * mm, 10 * mm, f"Page {doc.page}")
    canvas.setStrokeColor(_LINE)
    canvas.line(16 * mm, 13 * mm, 194 * mm, 13 * mm)
    canvas.restoreState()


def _measured_geometry_rows(site: Any) -> List[List[Any]]:
    """Key/value rows for the plot geometry measured off the drawing, or [] when there is none."""
    if site is None:
        return []
    clearances = " / ".join(f"{e.clearance_m:g} m" for e in site.edges) or "—"
    edge_lengths = " / ".join(f"{e.length_m:g} m" for e in site.edges) or "—"
    corroboration = (f"matched the certificate by {site.match_method.replace('-', ' ')}"
                     if site.corroborated else "identified by layer name only — not corroborated")
    return [
        ["Plot boundary (measured)", f"{site.plot_area_sqm:g} m²"],
        ["Plot edges", edge_lengths],
        ["Clear distance to each edge", clearances],
        ["Built-up within plot", f"{site.built_up_area_sqm:g} m² ({site.coverage_pct:g}% coverage)"],
        ["Views measured", f"{site.view_count} — built-up area {site.built_up_spread_sqm[0]:g}–"
                           f"{site.built_up_spread_sqm[1]:g} m² across them"],
        ["Boundary source", f"layer '{site.plot_layer}', {corroboration}"],
    ]


def render_report(
    design: DesignModel,
    rules: PlanningRules,
    report: ComplianceReport,
    out_path: "Path | str",
    *,
    meta: Optional[Dict[str, Any]] = None,
    site: Any = None,
) -> Path:
    meta = meta or {}
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    st = _styles()
    plot = rules.plot
    verdict = str(report.summary.get("verdict", ""))

    doc = SimpleDocTemplate(
        str(out_path), pagesize=A4,
        topMargin=18 * mm, bottomMargin=18 * mm, leftMargin=16 * mm, rightMargin=16 * mm,
        title=f"Design Compliance Report — Plot {plot.plot_no}", author="DWG Compliance System",
    )
    story: List[Any] = []
    story.append(Paragraph("Design Compliance Report", st["h1"]))
    story.append(Paragraph(
        f"Automated municipal planning-conditions check &nbsp;·&nbsp; Plot {_lat(plot.plot_no) or '—'} "
        f"&nbsp;·&nbsp; generated {meta.get('generated_at', report.generated_at)}", st["sub"]))
    story.append(_rule())
    story.append(_verdict_banner(verdict, report.summary, st))
    story.append(Spacer(1, 4))

    story.append(Paragraph("1. Plot &amp; project", st["h2"]))
    story.append(_kv_table([
        ["Plot no", _lat(plot.plot_no)],
        ["Survey no", _lat(plot.survey_no)],
        ["Zone", _lat(plot.zone)],
        ["Plot area", f"{plot.area_sqm:g} m²" if plot.area_sqm else "—"],
        ["Plot dimensions", " × ".join(f"{v:g} m" for v in plot.dimensions_m.values()
                                       if isinstance(v, (int, float))) if plot.dimensions_m else "—"],
        ["Owner", _lat(plot.owner)],
        # The certificate is authoritative for plot facts: a drawing sheet annotates every road it
        # touches (and its neighbours'), so the drawing's own figure is only a fallback.
        ["Adjoining road", _length_m(plot.road_width_m, design.road_width_m)],
        ["Commercial corridor", _length_m(plot.commercial_corridor_width_m, design.commercial_corridor_width_m)],
        ["Source drawing", _lat(meta.get("source_file", design.source_drawing))],
    ], st, widths=[45 * mm, 133 * mm]))

    story.append(Paragraph("2. Compliance findings", st["h2"]))
    story.append(_findings_table(report, st))
    recs = _recommendations(report, st)
    if recs:
        story.append(Spacer(1, 6))
        story.append(Paragraph("Actions &amp; verifications", st["cellb"]))
        story.append(Spacer(1, 3))
        story.extend(recs)

    story.append(Paragraph("3. Design summary (read from the drawing)", st["h2"]))
    story.append(_kv_table([
        ["Floors present", ", ".join(design.floors_present) or "—"],
        ["Height", f"{design.height_code}" + (f" (annotated {design.height_code_annotated})" if design.height_code_annotated else "")],
        ["Uses detected", ", ".join(design.uses_present) or "—"],
        ["Studio units", "yes" if design.studios_present else "no"],
        ["As-drawn setback", f"{design.annotated_setback_m:g} m (modal of {len(design.setbacks)} callouts)" if design.annotated_setback_m else "not resolved"],
        ["Parking callouts", ", ".join(_lat(p) for p in design.parking_annotations) or "—"],
        ["Total labelled area", f"{design.total_unit_area_sqm:g} m²" if design.total_unit_area_sqm else "—"],
        ["Text annotations read", str(design.text_annotation_count)],
    ], st, widths=[45 * mm, 133 * mm]))
    if design.units:
        story.append(Spacer(1, 5))
        story.append(Paragraph("Labelled units (supporting evidence)", st["cellb"]))
        story.append(Spacer(1, 3))
        story.append(_units_table(design, st))

    measured = _measured_geometry_rows(site)
    if measured:
        story.append(Spacer(1, 6))
        story.append(Paragraph("Measured from the drawing's geometry", st["cellb"]))
        story.append(Spacer(1, 3))
        story.append(_kv_table(measured, st, widths=[45 * mm, 133 * mm]))

    story.append(Paragraph("4. Planning conditions — source guidelines", st["h2"]))
    story.append(_kv_table([
        ["Permitted use", ", ".join(rules.permitted_use) or "—"],
        ["Permitted height", _lat(rules.height_code)],
        ["Setback (side)", f"{rules.setback_side_m:g} m" if rules.setback_side_m else "—"],
        ["Setback (rear)", f"{rules.setback_rear_m:g} m" if rules.setback_rear_m else "—"],
        ["Parking", _lat(rules.parking_note)],
        ["Mezzanine", "Commercial/office only — no residential" if rules.mezzanine_residential_allowed is False else "—"],
    ], st, widths=[45 * mm, 133 * mm]))
    if rules.conditions:
        story.append(Spacer(1, 5))
        story.append(Paragraph("Certificate conditions", st["cellb"]))
        story.append(Spacer(1, 3))
        story.extend(_conditions_list(rules, st))

    src = rules.source or {}
    if site is not None:
        method_note = (
            "design facts were read from the same DWG's annotations and dimensions, and the plot "
            "boundary, setback clearances and built-up coverage were <b>measured from the drawing's "
            "own geometry</b> after reconciling the plot outline against the certificate. "
        )
    else:
        method_note = (
            "design facts were read directly from the same DWG's annotations and dimensions. The "
            "plot geometry could not be measured for this job, so setback and coverage are "
            "annotation-derived. "
        )
    story.append(Spacer(1, 8))
    story.append(_rule())
    story.append(Paragraph(
        "<b>Method &amp; disclaimer.</b> Rules were extracted from the plot's municipal certificate, "
        "read from the certificate images embedded in the source DWG "
        f"(source: {_lat(src.get('backend', 'cache'))} backend, language {src.get('language', 'ar')}); "
        + method_note +
        "Findings marked below 70% confidence are annotation-derived and must be verified against the "
        "dimensioned/surveyed drawing; measured findings are taken from the drawing as submitted, not "
        "from a survey. This is an automated engineering aid — <b>not an official "
        "municipal approval or determination</b>.", st["small"]))

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return out_path
