"""Convert DWF job artifacts into natural-language chunks ready for embedding."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from design.annotations import clean_text


@dataclass
class Chunk:
    text: str
    metadata: Dict[str, Any] = field(default_factory=dict)


# Above this a drawing's text is prose - a copyright block, a general-notes list - not a label.
# The three that exceed it on the sample are 75% of the inventory's characters between them, and
# mixing them into the label list buries 218 short labels in one wall of legal boilerplate.
_MAX_LABEL_CHARS = 120


def _stated(value: Any) -> bool:
    """Is this evidence field actually populated?

    Deliberately not a truthiness test: `0.0` is a real measurement — a building standing on
    the plot boundary is the finding most worth quoting — and the same falsy-zero slip has
    already dropped one from the PDF once (see report/pdf.py). Only None and an empty
    string/list count as absent.
    """
    if value is None:
        return False
    if isinstance(value, (str, list, tuple)):
        return len(value) > 0
    return True


def _readable(value: Any) -> str:
    """Render an evidence value as prose, so a list reads as a phrase rather than as repr."""
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return str(value)


class JobChunker:
    def __init__(self, job_id: str, job_dir: Path) -> None:
        self.job_id = job_id
        self.job_dir = job_dir

    def chunk(self) -> List[Chunk]:
        adjacency = self._load_adjacency()
        chunks: List[Chunk] = []
        chunks.extend(self._chunk_knowledge_model(adjacency))
        chunks.extend(self._chunk_rules())
        chunks.extend(self._chunk_compliance())
        chunks.extend(self._chunk_design())
        chunks.extend(self._chunk_cad_model())
        chunks.extend(self._units_chunk())
        chunks.extend(self._chunk_spatial_model())
        chunks.extend(self._chunk_room_spatial())
        return chunks

    # ── helpers ───────────────────────────────────────────────────────────────

    def _load(self, filename: str) -> Optional[Dict[str, Any]]:
        path = self.job_dir / filename
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    def _meta(self, chunk_type: str, **kwargs: Any) -> Dict[str, Any]:
        base: Dict[str, Any] = {
            "job_id": self.job_id,
            "chunk_type": chunk_type,
            "page_id": "",
            "entity_id": "",
            "rule_id": "",
            "status": "",
        }
        base.update({k: (v if v is not None else "") for k, v in kwargs.items()})
        return base

    def _load_adjacency(self) -> Dict[str, List[str]]:
        data = self._load("knowledge_graph.json")
        adj: Dict[str, List[str]] = defaultdict(list)
        if not data:
            return adj
        for edge in data.get("edges", []):
            if edge.get("type") != "ADJACENT_TO":
                continue
            src = edge.get("from", "")
            dst = edge.get("to", "")
            if src and dst:
                adj[src].append(dst)
                adj[dst].append(src)
        return adj

    # ── building_knowledge_model.json ─────────────────────────────────────────

    def _chunk_knowledge_model(self, adjacency: Dict[str, List[str]]) -> List[Chunk]:
        data = self._load("building_knowledge_model.json")
        if not data:
            return []

        chunks: List[Chunk] = []
        pages = data.get("building", {}).get("pages", [])
        total_rooms = sum(len(p.get("rooms", [])) for p in pages)

        # "Rooms" here are polygonized faces of the wall graph, with no label attached to any of
        # them (see design/site_geometry.py: none of the sample's tenancy labels falls inside any
        # detected face). Calling them "detected rooms" in the one chunk that is always retrieved
        # is what let the assistant answer "the building has 102 rooms" - and then 30 - as though
        # it were a room schedule. The count is real; what it counts is not a named room.
        chunks.append(Chunk(
            text=(
                f"Project {self.job_id}: building plan with {len(pages)} page(s) "
                f"and {total_rooms} candidate room polygon(s) detected geometrically. "
                f"These are unlabelled enclosed faces of the wall network, not a schedule of "
                f"named rooms, and they include non-room spaces; the drawing's named spaces are "
                f"in the [design_summary] and [unit] chunks."
            ),
            metadata=self._meta("project"),
        ))

        for page in pages:
            page_id = str(page.get("id") or "unknown")
            page_name = str(page.get("name") or page_id)
            rooms = page.get("rooms", [])
            entity_count = page.get("provenance", {}).get("page_entity_count", 0)

            chunks.append(Chunk(
                text=(
                    f"Page {page_id} ('{page_name}'): contains {len(rooms)} candidate room "
                    f"polygon(s) (unlabelled geometric faces, not named rooms) "
                    f"and approximately {entity_count} entities."
                ),
                metadata=self._meta("page", page_id=page_id),
            ))

            for room in rooms:
                chunks.append(self._room_chunk(room, page_id, adjacency))

        return chunks

    def _room_chunk(self, room: Dict[str, Any], page_id: str, adjacency: Dict[str, List[str]]) -> Chunk:
        rid = str(room.get("id") or "unknown")
        name = str(room.get("name") or rid)
        area_mm2 = float(room.get("area") or 0)
        area_m2 = area_mm2 / 1_000_000
        centroid = room.get("centroid") or [0.0, 0.0]
        cx = float(centroid[0]) if len(centroid) >= 1 else 0.0
        cy = float(centroid[1]) if len(centroid) >= 2 else 0.0
        wall_ids = room.get("wall_ids") or []
        door_ids = room.get("door_ids") or []
        window_ids = room.get("window_ids") or []
        dim_texts = room.get("dimension_texts") or []
        adjacent = list(dict.fromkeys(adjacency.get(rid, [])))

        parts = [f"Room {name} (id: {rid}) on page {page_id}:"]
        if area_mm2 > 0:
            parts.append(f"floor area {area_mm2:.0f} mm² ({area_m2:.2f} m²),")
        parts.append(f"centroid at ({cx:.1f}, {cy:.1f}) mm.")
        parts.append(f"Bounded by {len(wall_ids)} wall(s).")
        parts.append(f"Contains {len(door_ids)} door(s) and {len(window_ids)} window(s).")
        if adjacent:
            parts.append(f"Adjacent to: {', '.join(adjacent[:10])}.")

        return Chunk(
            text=" ".join(parts),
            metadata=self._meta("room", page_id=page_id, entity_id=rid),
        )

    # ── rules.json (the municipal certificate: what the plot is actually permitted) ──────

    def _chunk_rules(self) -> List[Chunk]:
        """The planning certificate — until now the one authoritative source never indexed.

        `guidelines/` reads the plot and conditions certificates out of the DWG's embedded OLE
        objects and extracts them well: permitted use, permitted floors, both setbacks, the
        parking waiver, the mezzanine restriction, the owner, and the numbered conditions
        verbatim. All of it was written to the flow's `compliance/rules.json` and then left
        there — never copied up beside the other artifacts, never chunked. The assistant was
        therefore answering questions *about the permit* from compliance findings alone, which
        carry a rule's verdict but not its text, and it invented what it could not see: a front
        setback the certificate does not state, and a workers'-housing prohibition that appears
        nowhere on it.

        Two shapes are emitted. A `rules_summary` that repeats the conditions inline (it is in
        the retriever's always-include set, so it must be able to answer "is X required?" on its
        own, including when the answer is "the certificate does not say that"), and one
        `rule_condition` per condition so a question aimed at a single clause — which floors the
        window-matching condition binds, say — can retrieve that clause directly.
        """
        data = self._load("rules.json")
        if not data:
            return []

        plot = data.get("plot") or {}
        chunks: List[Chunk] = []
        parts: List[str] = [
            f"Municipal planning certificate for project {self.job_id} — the authoritative "
            f"statement of what this plot permits, read from the certificate embedded in the "
            f"drawing. Where it disagrees with the drawing's title block, the certificate governs "
            f"the permission and the disagreement itself is worth reporting."
        ]

        identity = [
            f"plot {plot['plot_no']}" if plot.get("plot_no") else "",
            f"survey {plot['survey_no']}" if plot.get("survey_no") else "",
            f"zone {plot['zone']}" if plot.get("zone") else "",
            f"area {plot['area_sqm']:g} m²" if isinstance(plot.get("area_sqm"), (int, float)) else "",
        ]
        dims = plot.get("dimensions_m") or {}
        if dims:
            identity.append("dimensions " + " x ".join(f"{k} {v:g} m" for k, v in dims.items()))
        identity = [p for p in identity if p]
        if identity:
            parts.append("Plot identity: " + ", ".join(identity) + ".")
        if plot.get("owner"):
            parts.append(
                f"Owner named on the certificate: {plot['owner']}. (The drawing's own title block "
                f"may name someone else; report both rather than picking one.)"
            )
        issued = [
            f"reference {plot['reference']}" if plot.get("reference") else "",
            f"issued {plot['issued_date']}" if plot.get("issued_date") else "",
        ]
        if any(issued):
            # "Issued" here is the *conditions* certificate - the document that states what may be
            # built. It is not a building permit, and this document set says nothing about whether
            # one has been granted. Left implicit, the issue date reads as proof of a permit: the
            # assistant went straight from "certificate issued 19/02/2026" to "yes, a building
            # permit has been issued for plot 9903".
            parts.append(
                "Planning-conditions certificate " + ", ".join(p for p in issued if p)
                + ". This is the certificate of planning conditions, NOT a building permit: it "
                "states what may be built, not that construction has been authorised. Nothing "
                "here records whether a building permit has been issued, so treat that as "
                "unanswerable from this document set."
            )
        for label, key in (("Abutting road width", "road_width_m"),
                           ("Commercial corridor width", "commercial_corridor_width_m")):
            if isinstance(plot.get(key), (int, float)):
                parts.append(f"{label}: {plot[key]:g} m.")

        if data.get("permitted_use"):
            wording = data.get("permitted_use_text") or ""
            parts.append(
                f"Permitted use: {_readable(data['permitted_use'])}"
                + (f' (as printed: "{wording}")' if wording else "") + "."
            )
        if data.get("permitted_floors"):
            code = data.get("height_code") or ""
            parts.append(
                f"Permitted floors: {_readable(data['permitted_floors'])}"
                + (f" (height code {code})" if code else "") + "."
            )
        parts.append(self._setback_sentence(data))
        parts.append(self._parking_sentence(data))
        parts.append(self._mezzanine_sentence(data))

        conditions = [str(c) for c in (data.get("conditions") or []) if str(c).strip()]
        if conditions:
            listed = " ".join(f"({i}) {c}." for i, c in enumerate(conditions, 1))
            parts.append(
                f"The certificate carries exactly {len(conditions)} condition(s), reproduced here "
                f"in full: {listed} That is the complete set — a restriction that does not appear "
                f"above is not imposed by this certificate, so answer 'no such condition is "
                f"printed' rather than inferring one."
            )

        chunks.append(Chunk(text=" ".join(p for p in parts if p), metadata=self._meta("rules_summary")))

        for index, condition in enumerate(conditions, 1):
            chunks.append(Chunk(
                text=(
                    f"Planning certificate condition {index} of {len(conditions)} for plot "
                    f"{plot.get('plot_no') or 'unknown'}: \"{condition}\""
                ),
                metadata=self._meta("rule_condition", rule_id=f"CERT-COND-{index}"),
            ))

        for index, use in enumerate(data.get("mezzanine_uses") or [], 1):
            chunks.append(Chunk(
                text=(
                    f"Planning certificate, mezzanine clause {index}: \"{use}\" This binds the "
                    f"mezzanine floor only, not the whole plot."
                ),
                metadata=self._meta("rule_condition", rule_id=f"CERT-MEZZ-{index}"),
            ))

        return chunks

    @staticmethod
    def _setback_sentence(data: Dict[str, Any]) -> str:
        """Setbacks, stating the *absence* of a front figure as explicitly as the present ones.

        The certificate dimensions side and rear only; for the street frontage it permits a
        decorative projection instead of setting a distance. Listing the two it does state and
        saying nothing about the third reads as an omission, and the assistant filled it by
        quoting the side/rear figure as the front setback.
        """
        stated = [
            f"side {data['setback_side_m']:g} m" if isinstance(data.get("setback_side_m"), (int, float)) else "",
            f"rear {data['setback_rear_m']:g} m" if isinstance(data.get("setback_rear_m"), (int, float)) else "",
        ]
        stated = [s for s in stated if s]
        if not stated:
            return "Setbacks: the certificate states no setback distance."
        sentence = f"Setbacks required: {', '.join(stated)}."
        note = str(data.get("setback_front_note") or "").strip()
        sentence += (
            " No front (street) setback distance is stated on the certificate"
            + (f'; for the frontage it instead notes "{note}"' if note else "")
            + ". If asked for the front setback, say it is not stated rather than repeating the "
            "side or rear figure."
        )
        return sentence

    @staticmethod
    def _parking_sentence(data: Dict[str, Any]) -> str:
        mandatory = data.get("parking_mandatory")
        note = str(data.get("parking_note") or "").strip()
        if mandatory is None and not note:
            return ""
        head = (
            "Parking: not mandatory per the certificate"
            if mandatory is False else
            "Parking: mandatory per the certificate" if mandatory else "Parking:"
        )
        return (
            f"{head}" + (f' (as printed: "{note}")' if note else "")
            + ". The waiver is conditional on the design containing no studio units — a design "
            "with even one studio forfeits it and the full parking requirement applies."
        )

    @staticmethod
    def _mezzanine_sentence(data: Dict[str, Any]) -> str:
        allowed = data.get("mezzanine_residential_allowed")
        if allowed is None:
            return ""
        if allowed:
            return "Mezzanine: residential use is permitted on the mezzanine."
        return (
            "Mezzanine: residential use is NOT permitted on the mezzanine floor, even though "
            "residential is permitted on the plot generally. This is a floor-scoped carve-out "
            "from the plot-wide permission: a bare 'yes, residential is allowed' is wrong, and "
            "residential units drawn on the mezzanine breach the permit."
        )

    # ── compliance_report.json ────────────────────────────────────────────────

    def _chunk_compliance(self) -> List[Chunk]:
        data = self._load("compliance_report.json")
        if not data:
            return []

        chunks: List[Chunk] = []
        evaluations = data.get("evaluations") or []

        for finding in evaluations:
            rule_id = str(finding.get("rule_id") or "")
            rule_name = str(finding.get("rule_name") or rule_id)
            status = str(finding.get("status") or "UNKNOWN")
            entity = str(finding.get("entity") or "")
            page_id = finding.get("page_id")
            evidence = finding.get("evidence") or {}
            confidence = float(finding.get("confidence") or 0.0)

            # Multiple evidence conventions, because more than one engine/rule emits this shape
            # (see compliance/plot_engine.py's docstring): engine.py's egress rules carry bare
            # `measured`/`required` in millimetres, some of plot_engine.py's municipal rules carry
            # `observed_m`/`required_m` in metres, and R-PLOT-COVERAGE carries the absolute
            # `built_up_area_sqm`/`plot_area_sqm` area figures alongside `observed_pct`. Reading
            # only the first two conventions left every measured plot finding — including the
            # actual built-up area in square metres, not just its percentage — out of the chunk
            # text, so the chat assistant could not quote a number the report had.
            reason = evidence.get("reason")
            details: List[str] = []
            if evidence.get("measured") is not None and evidence.get("required") is not None:
                details.append(f"Measured {evidence['measured']}mm, required {evidence['required']}mm.")
            elif evidence.get("observed_m") is not None and evidence.get("required_m") is not None:
                details.append(f"Measured {evidence['observed_m']}m, required {evidence['required_m']}m.")
            elif evidence.get("built_up_area_sqm") is not None and evidence.get("plot_area_sqm") is not None:
                pct = evidence.get("observed_pct")
                pct_clause = f" ({pct}% coverage)" if pct is not None else ""
                details.append(
                    f"Built-up area {evidence['built_up_area_sqm']}m2 of "
                    f"{evidence['plot_area_sqm']}m2 plot{pct_clause}."
                )
            elif evidence.get("observed_pct") is not None:
                details.append(f"Measured {evidence['observed_pct']}%.")

            # The conventions above are the *measured* ones. Most municipal rules aren't
            # measurements at all — they compare a stated requirement against what the drawing
            # shows — and state that as a plain `required`/`observed` pair, which nothing here
            # read: six of the eight findings on the sample report (permitted use, height code,
            # corridor width, parking, mezzanine restriction, and the certificate's own plot
            # area) reached the retriever as a bare PASSED/FAILED with every number stripped
            # out. The chat assistant then answered "the plot area is not specified in the
            # context" from a report whose text says 645 m² twice. Appended rather than another
            # elif so a rule carrying both — R-PLOT-COVERAGE has measured areas *and* a stated
            # requirement — keeps both halves.
            required, observed = evidence.get("required"), evidence.get("observed")
            if _stated(required) and _stated(observed):
                details.append(f"Required: {_readable(required)}; observed: {_readable(observed)}.")

            # An encroachment cannot be read off the measured/required pair above: a clearance
            # is a distance, so a building crossing the boundary reports the same 0 m as one
            # built neatly against it. Stated explicitly, or the chunk says "measured 0 m" and
            # the assistant reasonably calls it a party wall.
            crossings = evidence.get("encroaching_edges") or []
            if crossings:
                worst = max(crossings, key=lambda e: e.get("beyond_boundary_m") or 0.0)
                outside = evidence.get("encroachment_area_sqm")
                area_clause = f" — {outside} m2 of the building lies outside the plot" if outside else ""
                details.append(
                    f"ENCROACHMENT: the building outline crosses {len(crossings)} plot boundary "
                    f"edge(s), reaching {worst.get('beyond_boundary_m')} m past the boundary over "
                    f"{worst.get('along_edge_m')} m of its length{area_clause}. This is not a zero "
                    f"setback and is not covered by any party-wall/adjacency permission: building "
                    f"up to a boundary is allowed, building across it is not."
                )

            if not details and reason:
                details.append(f"Reason: {reason}.")
            detail = f" {' '.join(details)}" if details else ""

            page_clause = f" on page {page_id}" if page_id else ""
            chunks.append(Chunk(
                text=(
                    f"Compliance rule {rule_id} ({rule_name}): {status}"
                    f" for entity {entity}{page_clause}.{detail}"
                    f" Confidence: {confidence:.2f}."
                ),
                metadata=self._meta(
                    "compliance",
                    page_id=page_id or "",
                    entity_id=entity,
                    rule_id=rule_id,
                    status=status,
                ),
            ))

        summary = data.get("summary") or {}
        if summary:
            total = summary.get("total", 0)
            passed = summary.get("passed", 0)
            failed = summary.get("failed", 0)
            warning = summary.get("warning", 0)
            na = summary.get("not_applicable", 0)
            failed_rules = [
                str(f.get("rule_id", ""))
                for f in evaluations
                if f.get("status") == "FAILED"
            ]
            failed_clause = f" Failed rules: {', '.join(failed_rules)}." if failed_rules else ""
            chunks.append(Chunk(
                text=(
                    f"Compliance summary for project {self.job_id}: "
                    f"{total} check(s) — {passed} passed, {failed} failed, "
                    f"{warning} warning(s), {na} not applicable.{failed_clause}"
                ),
                metadata=self._meta("compliance_summary"),
            ))

        return chunks

    # ── design.json (flow's DesignModel: units/floors/areas read from drawing callouts) ──────

    def _chunk_design(self) -> List[Chunk]:
        """The unit schedule (AREA= callouts) — the only source of *labelled, per-floor* area.

        `compliance_report.json`'s R-PLOT-COVERAGE is a single geometry-measured built-up figure
        (the greatest extent across all storeys combined — see design/site_geometry.py, which
        cannot attribute area to an individual floor because floor-plan titles aren't spatially
        joined to a view). `design.json`'s units, by contrast, each carry their own `floor` and
        `area_sqm` straight from the drawing's own AREA= callouts, so summing by floor here is a
        real per-floor number, not a re-derivation. Before this method existed the chunker never
        read design.json at all (api/routes.py only copied compliance_report.json/.pdf and
        site_geometry.json up from the flow's compliance/ subdirectory into the job dir this
        class reads from — design.json stayed behind and was invisible to the chat assistant),
        so "total buildup area" / "floor area" questions had no correct number anywhere in
        context and were answered either from the unrelated coverage percentage or fabricated
        from the broken room-polygon chunks below.
        """
        data = self._load("design.json")
        if not data:
            return []

        units = data.get("units") or []
        chunks: List[Chunk] = []

        by_floor: Dict[str, float] = defaultdict(float)
        counts_by_floor: Dict[str, int] = defaultdict(int)
        for u in units:
            area = u.get("area_sqm")
            floor = str(u.get("floor") or "unspecified")
            counts_by_floor[floor] += 1
            if area is not None:
                by_floor[floor] += float(area)

        total = data.get("total_unit_area_sqm")
        floor_order = list(dict.fromkeys([str(u.get("floor") or "unspecified") for u in units]))
        floor_clauses = [
            f"{floor}: {by_floor[floor]:.2f} m² ({counts_by_floor[floor]} unit(s))"
            if floor in by_floor else f"{floor}: area not labelled ({counts_by_floor[floor]} unit(s))"
            for floor in floor_order
        ]
        total_clause = f" Total labelled area across all units: {total:.2f} m²." if total is not None else ""

        # A superlative ("largest unit?") is otherwise answered from whichever individual chunks
        # hybrid search happened to rank, which is a sample, not the extreme. Stating it here is
        # what lets the generator refuse to compute one from [unit] chunks. Only labelled units
        # get this: their areas are the drawing's own AREA= callouts, whereas [room] polygon
        # areas run from fixture-scale slivers to the whole plot and have no such extreme.
        measured = [u for u in units if u.get("area_sqm") is not None]
        extremes_clause = ""
        if measured:
            largest = max(measured, key=lambda u: float(u["area_sqm"]))
            smallest = min(measured, key=lambda u: float(u["area_sqm"]))
            extremes_clause = (
                f" Largest labelled unit: {largest.get('label') or 'unlabelled'} at "
                f"{float(largest['area_sqm']):.2f} m² (floor "
                f"{largest.get('floor') or 'unspecified'})."
            )
            if smallest is not largest:
                extremes_clause += (
                    f" Smallest labelled unit: {smallest.get('label') or 'unlabelled'} at "
                    f"{float(smallest['area_sqm']):.2f} m² (floor "
                    f"{smallest.get('floor') or 'unspecified'})."
                )
            if len(measured) < len(units):
                extremes_clause += (
                    f" These are extremes over the {len(measured)} unit(s) carrying an AREA= "
                    f"callout, not over all {len(units)}; the rest are unlabelled and could be "
                    f"larger or smaller."
                )

        # Which storeys the building *has* is a different question from which storeys have
        # labelled units, and only the latter is derivable from the unit list: the sample's
        # first floor and roof carry no tenancy labels at all, so a chunk built from units
        # alone answered "which floors does this building have" with two of its four.
        # "How many storeys" means occupiable ones. A roof level is drawn and named like a floor
        # but is services only - it is why the assistant answered "4 storeys: ground, mezzanine,
        # first and roof" for a G+M+1 building. The design model already separates the two lists;
        # only the chunk was collapsing them.
        storeys = [str(f) for f in (data.get("floors_present") or [])]
        occupiable = [str(f) for f in (data.get("occupiable_floors") or [])]
        if not occupiable:
            # `occupiable_floors` is absent on a design.json written before it existed, and
            # treating that as "no occupiable storeys" reports a building with none. Fall back to
            # the same rule build_design_model applies: everything drawn except the roof.
            occupiable = [f for f in storeys if f != "roof"]
        others = [f for f in storeys if f not in occupiable]
        code = str(data.get("height_code") or "")
        storey_clause = ""
        if storeys:
            storey_clause = (
                f" The building has {len(occupiable)} occupiable storey(s): "
                f"{', '.join(occupiable) or 'none identified'}"
                + (f" (height code {code})" if code else "")
                + ". "
                + (f"Also drawn, and NOT counted as occupiable storeys: {', '.join(others)} — a "
                   f"roof level carries services, not accommodation, so do not include it in a "
                   f"storey count. " if others else "")
                + "Not every storey necessarily has labelled units."
            )

        # A drawing that states its own storey count twice, differently, is reporting a defect -
        # surface it rather than quoting whichever came first.
        printed = [str(c) for c in (data.get("height_codes_annotated") or []) if str(c)]
        if len(printed) > 1:
            storey_clause += (
                f" The drawing prints more than one height code — {', '.join(printed)} — which "
                f"contradict each other about whether a mezzanine is built. Report the conflict "
                f"and say which sources say what; do not silently pick one. The floor plans "
                f"themselves draw {', '.join(occupiable) or 'no occupiable floor'}."
            )

        # A drawing can lay flats out room by room without ever writing FLAT-01 — this one leaves
        # its entire first floor unlabelled — and then the unit schedule reads as a building with
        # no homes in it. That is how "how many apartments?" got answered "none".
        rooms: Dict[str, int] = data.get("dwelling_room_counts") or {}
        homes = [u for u in units if str(u.get("kind")) in ("residential", "studio")]
        by_floor: Dict[str, int] = data.get("dwellings_by_floor") or {}
        dwelling_clause = ""
        if by_floor:
            # Resolved against the drawing's own storey plans, so this is a count rather than
            # the label tally's upper bound. See design/depiction.py.
            total = sum(by_floor.values())
            breakdown = ", ".join(f"{floor} {count}" for floor, count in by_floor.items())
            studios = [u for u in units if str(u.get("kind")) == "studio"]
            studio_clause = (
                f" {len(studios)} of them is labelled a studio ("
                f"{', '.join(str(u.get('label')) for u in studios)}), which the parking condition "
                f"treats differently from an apartment — report it separately."
                if studios else ""
            )
            dwelling_clause = (
                f" IMPORTANT for any question about apartments/flats/homes: the drawing lays out "
                f"dwellings room by room without numbering them as units, so the unit schedule "
                f"above lists only {len(homes)} — do NOT answer that the building has few or no "
                f"apartments. Counting kitchens (conventionally one per dwelling) on each storey "
                f"plan separately gives {total} dwelling(s): {breakdown}.{studio_clause} This is "
                f"a resolved count, not a label tally: the storey plans were separated from each "
                f"other and from the elevation/section views, so the same dwelling drawn in "
                f"several projections is counted once. Quote it as the number of apartments."
            )
        elif rooms.get("KITCHEN", 0) > len(homes):
            # No plan-view partition available (no reconcilable plot geometry), so these are raw
            # label occurrences across every view and can only bound the answer from above.
            dwelling_clause = (
                f" IMPORTANT for any question about apartments/flats/homes: the drawing lays out "
                f"dwellings room by room without numbering them as units — "
                f"{', '.join(f'{k} x{v}' for k, v in rooms.items())} — while only {len(homes)} "
                f"unit(s) above are labelled as a home. The schedule therefore under-reports the "
                f"dwellings; do NOT answer that the building has no apartments. A kitchen is one "
                f"per dwelling, so ~{rooms['KITCHEN']} is the best available estimate, and "
                f"because it counts label occurrences across every view it is an upper bound. "
                f"Say the drawing does not label its apartments individually and give the "
                f"estimate as an upper bound rather than an exact count."
            )

        # Height: the topmost finished floor is not the building's height, the apex is. Both are
        # carried so the difference can be stated instead of the wrong one being quoted.
        height = data.get("building_height_m")
        top_ffl = data.get("top_floor_level_m")
        height_clause = ""
        if height is not None:
            height_clause = (
                f" Overall building height: {height:g} m above datum — the highest level the "
                f"drawing annotates (its apex/parapet)."
            )
            if top_ffl is not None and top_ffl < height:
                height_clause += (
                    f" Do not quote the topmost finished floor level ({top_ffl:g} m FFL) as the "
                    f"building height; that is the floor of the top storey, not the top of the "
                    f"building."
                )

        # Which plot the drawing governs is a cross-source question, and the sources disagree:
        # the certificate names the subject, the title block states what the drawing believes it
        # is, and the survey labels the neighbours. When the first two differ that is a real
        # identity defect on the submission — the answer has to print both numbers rather than
        # quietly reporting the reconciled one and hiding the conflict.
        plot_no = str(data.get("plot_no") or "")
        title_block = str(data.get("plot_no_title_block") or "")
        parcels = [str(p) for p in (data.get("plot_no_parcel_labels") or []) if str(p)]
        source = str(data.get("plot_no_source") or "")
        plot_clause = ""
        if plot_no:
            if source == "certificate":
                plot_clause = f" Subject plot: {plot_no}, established from the municipal certificate."
            else:
                origin = source.replace("_", " ") or "annotations"
                plot_clause = (
                    f" Subject plot: {plot_no} — PROVISIONAL, read from the drawing's {origin} and "
                    f"not confirmed against a certificate. Say so rather than asserting it."
                )
            if title_block and title_block != plot_no:
                plot_clause += (
                    f" IDENTITY MISMATCH: the drawing's own title block prints plot {title_block}, "
                    f"which is not the plot governed here ({plot_no}). Asked which plot this "
                    f"drawing covers, print BOTH numbers — {plot_no} as the subject and "
                    f"{title_block} as what the title block says — and call it a mismatch. Do not "
                    f"smooth it over by reporting only one."
                )
            neighbours = [p for p in parcels if p != plot_no]
            if neighbours:
                plot_clause += (
                    f" The survey also labels parcels {', '.join(neighbours)} along the boundaries; "
                    f"those are neighbouring plots, not this one."
                )

        chunks.append(Chunk(
            text=(
                f"Design unit schedule for project {self.job_id}: {len(units)} labelled unit(s) "
                f"across {len(floor_order)} floor(s). Labelled area by floor (sum of each floor's "
                f"unit AREA= callouts, not a geometry measurement): "
                f"{'; '.join(floor_clauses) if floor_clauses else 'no units labelled'}."
                f"{total_clause}{extremes_clause}{plot_clause}{storey_clause}"
                f"{height_clause}{dwelling_clause} "
                f"This is distinct from any compliance-report "
                f"built-up/coverage figure, which measures the building outline's greatest extent "
                f"within the plot rather than summing labelled units."
            ),
            metadata=self._meta("design_summary"),
        ))

        for u in units:
            label = str(u.get("label") or "unknown")
            kind = str(u.get("kind") or "unknown")
            floor = str(u.get("floor") or "unspecified")
            area = u.get("area_sqm")
            area_clause = f"{area:.2f} m²" if area is not None else "area not labelled"
            chunks.append(Chunk(
                text=f"Unit {label} ({kind}) on floor '{floor}': {area_clause}.",
                metadata=self._meta("unit", entity_id=label),
            ))

        return chunks

    # ── cad_model.json ────────────────────────────────────────────────────────

    def _cad_documents(self) -> List[Dict[str, Any]]:
        """Per-document layer names and text labels, from the cheapest source available.

        Only two fields of cad_model.json are used here, and on a real job they are 0.63 MB of
        a 2,831 MB file - parsing the whole thing cost 13.7s and a multi-gigabyte memory spike
        per ingest. process_dwg.py now writes the same fields into cad_model_summary.json,
        which is a few hundred KB. Jobs processed before that still fall back to the full file
        so re-ingesting an old job keeps working.
        """
        summary = self._load("cad_model_summary.json")
        documents = (summary or {}).get("documents")
        if isinstance(documents, list) and documents:
            return [
                {
                    "layer_names": d.get("layer_names") or [],
                    "texts": d.get("text_labels") or [],
                    "counts": d.get("text_label_counts") or {},
                }
                for d in documents
                if isinstance(d, dict)
            ]

        data = self._load("cad_model.json")
        if not data:
            return []
        out: List[Dict[str, Any]] = []
        for doc in data.get("documents") or []:
            counts: Dict[str, int] = {}
            for label in doc.get("text_labels") or []:
                # Same cleaning the digest applies, so a job ingested from either source produces
                # identical chunks (see test_digest_and_full_file_produce_identical_chunks).
                content = clean_text(str(
                    label.get("text_content") or label.get("text") or label.get("content") or ""
                ))
                if content:
                    counts[content] = counts.get(content, 0) + 1
            out.append({
                "layer_names": list((doc.get("layer_table") or {}).keys()),
                "texts": list(counts.keys()),
                "counts": counts,
            })
        return out

    def _units_chunk(self) -> List[Chunk]:
        """What unit the drawing is drawn in — a different question from what the pipeline stores.

        Everything downstream of the parser is millimetres, and the assistant was told so
        globally, so "is this drawing in metres or millimetres?" got "millimetres". The drawing is
        drawn in metres and rescaled x1000 on load; its own annotations say so too (+3.90 M FFL,
        AREA=50.91SQ.M). Both facts are true of different things, and the distinction is exactly
        what the question asks about, so it is stated explicitly here.
        """
        summary = self._load("cad_model_summary.json") or {}
        units = summary.get("units") or {}
        source_unit = str(units.get("source_unit") or "")
        if not source_unit:
            return []

        scale = units.get("scale_to_mm")
        drawn_in = (
            "metres" if isinstance(scale, (int, float)) and abs(float(scale) - 1000.0) < 1e-6
            else "millimetres" if isinstance(scale, (int, float)) and abs(float(scale) - 1.0) < 1e-6
            else f"a unit scaled x{scale} to millimetres"
        )
        assumed = "ASSUMED" in source_unit.upper() or "OVERRIDE" in source_unit.upper()
        return [Chunk(
            text=(
                f"Drawing units for project {self.job_id}: the drawing itself is drawn in "
                f"{drawn_in} (parser unit '{source_unit}', scale to millimetres {scale}). "
                + ("This is the configured/assumed unit rather than one read reliably from the "
                   "DWG header, but the drawing's own annotations agree — levels are written with "
                   "an M suffix and areas as SQ.M — and the measured plot polygon matches the "
                   "certificate's stated area, which only holds if the raw coordinates are metres. "
                   if assumed else "")
                + "Separately, every geometric figure in this project's extracted data — wall "
                "lengths, room areas, coordinates, clearances — has already been converted to "
                "millimetres (or mm²/m² where stated). So: the drawing is in "
                f"{drawn_in}; the extraction artifacts are in millimetres. Do not answer "
                "'what units is this drawing in' with the pipeline's canonical unit."
            ),
            metadata=self._meta("units_summary"),
        )]

    def _chunk_cad_model(self) -> List[Chunk]:
        """Layer names, the drawing's full label inventory, and its prose notes.

        The label chunk used to show `unique[:40]` of 226 and was not in the always-include set,
        so what the assistant saw of the drawing's own text was 40 title-block entries - DRAWN,
        CHECKED BY, SEWA, ETISALAT, the copyright notice - and nothing else. Every semantically
        useful label sat past the cut: BATH at 92, SHOP-01 at 115, MEZZANINE-01 at 127, the
        +14.40 M apex level at 141, LIFT at 148, PARKING at 151, PLOT 9903 at 186, STUDIO at 192.
        The two that *did* survive were '9904' (the title block's plot number, which the
        certificate contradicts) and 'PROPOSED :- (G+1) BUILDING' (which omits the mezzanine) -
        so the only drawing text reaching the model was precisely its two wrong values.

        The whole inventory is 4,127 characters once the formatting runs are stripped, which is
        small enough to carry in full - and carrying it in full is what makes "is there a swimming
        pool?" answerable, since absence cannot be established from a sample. Prose notes (the
        copyright block, the general notes) are split out: they are three quarters of the
        characters, they are not labels, and one of them - the 20 cm external wall spec - is a
        real fact worth retrieving on its own.
        """
        chunks: List[Chunk] = []
        # Resolved by the geometry stage, which is the only place the drawing's storey plans are
        # known; the label inventory itself only ever sees occurrence counts. Absent on a job with
        # no reconcilable plot geometry, and the wording below adapts to that.
        physical: Dict[str, int] = (self._load("design.json") or {}).get("label_physical_counts") or {}

        for doc in self._cad_documents():
            names = doc["layer_names"]
            if names:
                chunks.append(Chunk(
                    text=(
                        f"Drawing layers ({len(names)} in total, all listed): "
                        f"{', '.join(names)}."
                    ),
                    metadata=self._meta("layer_summary"),
                ))

            counts: Dict[str, int] = doc.get("counts") or {}
            unique = list(dict.fromkeys(doc["texts"]))
            labels = [t for t in unique if len(t) <= _MAX_LABEL_CHARS]
            notes = [t for t in unique if len(t) > _MAX_LABEL_CHARS]

            if labels:
                # Sorted, not in drawing order: this list is looked *up*, not read, and 216
                # comma-separated entries in the order the sheet happens to draw them is a wall of
                # text to scan. Alphabetical also puts a label's variants next to each other
                # (BATH / BATH ROOM, ROOF-01 / ROOF-02).
                rendered = ", ".join(
                    repr(t)
                    + (f" x{counts[t]}" if counts.get(t, 1) > 1 else "")
                    + (f" [{physical[t.strip().upper()]} physical]"
                       if t.strip().upper() in physical else "")
                    for t in sorted(labels)
                )
                # Whether "xN" can be improved on depends on the geometry having found the
                # storey plans, so the guidance has to match what this particular chunk carries.
                if physical:
                    count_guidance = (
                        "'xN' is how many times that text occurs, which counts depictions, not "
                        "objects — a drawing labels the same room again in every plan, section "
                        "and elevation it appears in. Where a label also carries "
                        "'[N physical]', that is the resolved object count: the storey plans "
                        "were separated from each other and from the elevation/section views, so "
                        "each object is counted once, and vertical elements like a lift shaft "
                        "that appear on every storey plan are counted once for the building. "
                        "ALWAYS quote the [N physical] figure when one is present, as an exact "
                        "count — not xN, and not as an upper bound. Fall back to xN as an upper "
                        "bound only for labels with no physical figure."
                    )
                else:
                    count_guidance = (
                        "'xN' is how many times that text occurs. It counts label occurrences, "
                        "not physical objects — a drawing labels the same room again in every "
                        "plan, section and elevation it appears in — so quote xN as an upper "
                        "bound on the physical count and say which it is."
                    )
                chunks.append(Chunk(
                    text=(
                        f"Complete text-label inventory for the drawing — all {len(labels)} "
                        f"distinct labels, alphabetical, nothing omitted: {rendered}. "
                        f"Labels are written as the draughtsman abbreviated them, so match a "
                        f"question's wording against the abbreviation as well as the full word "
                        f"(a bathroom may be labelled BATH, TOI or WC; a lift LIFT or ELEV) and "
                        f"scan this whole list before answering. Quote the label(s) you matched. "
                        f"Only if nothing in the list matches under any spelling is the feature "
                        f"genuinely absent — and then the answer is zero/none, stated plainly, "
                        f"not 'not enough information', because this list is complete. "
                        f"{count_guidance}"
                    ),
                    metadata=self._meta("text_labels"),
                ))

            for index, note in enumerate(notes, 1):
                chunks.append(Chunk(
                    text=f"Drawing note {index} (general/title-block prose): \"{note}\"",
                    metadata=self._meta("drawing_note"),
                ))

        return chunks

    # ── building_spatial_model.json ───────────────────────────────────────────

    def _chunk_spatial_model(self) -> List[Chunk]:
        data = self._load("building_spatial_model.json")
        if not data:
            return []

        summary = data.get("summary") or {}
        edges = data.get("wall_network", {}).get("edges") or []
        openings = data.get("openings") or []
        unmatched = data.get("unmatched_openings") or []

        total_length = sum(float(e.get("length") or 0) for e in edges)
        longest = max((float(e.get("length") or 0) for e in edges), default=0.0)
        door_count = sum(1 for o in openings if o.get("type") == "door")
        window_count = sum(1 for o in openings if o.get("type") == "window")

        # An opening is one *placed door/window symbol that could be tied to a wall* — not the
        # building's door count, and the difference is large enough that stating it flatly
        # misleads. On the sample 675 further door/window primitives are elevation/section
        # linework and 21 placed symbols (the door-schedule legend: D75, D200, ...) sit metres
        # from any wall, so 14 is a floor, not a total. Saying so in the chunk is what stops the
        # assistant reporting it as "the building has 14 doors" — the same mistake it made with
        # the previous per-primitive figure of 813.
        # `unmatched_openings` holds both exclusion reasons; the summary counts them separately.
        # Reading len() here reports their sum as the wall-attribution failure alone.
        unattributed = summary.get("unmatched_opening_count", len(unmatched))
        depiction = summary.get("depiction_linework_count")

        # The headline number is how many door/window symbols the drawing *places*, which is what
        # "how many doors" means; whether each could then be tied to a wall is a separate question
        # that legitimately fails for the door-schedule legend. Quoting only the wall-attributed
        # subset made the assistant refuse a question the drawing does answer.
        placed = summary.get("placed_opening_counts") or {}
        placed_clause = ""
        if placed:
            placed_clause = (
                f" The drawing places {placed.get('door', 0)} door symbol(s) and "
                f"{placed.get('window', 0)} window symbol(s) in total — quote these as the "
                f"door/window counts. Of those, {door_count} door(s) and {window_count} window(s) "
                f"could be tied to a specific wall"
                + (f"; the remaining {unattributed} sit away from the plans (the door/window "
                   f"schedule legend)" if unattributed else "")
                + "."
            )
        caveat_clause = (
            f" A further {depiction} door/window primitive(s) are linework drawn directly "
            f"(elevation/section depiction of openings already counted above), not additional "
            f"openings, and are excluded."
            if depiction else ""
        )

        faces = summary.get("enclosed_face_count")
        narrow = summary.get("faces_rejected_too_narrow")
        room_clause = (
            f" Room detection found {faces} enclosed face(s), of which {narrow} were narrower "
            f"than a wall (cavities between wall lines) and excluded, leaving "
            f"{summary.get('room_count', 0)} candidate room(s). These are unlabelled geometric "
            f"faces, not named rooms."
            if faces else ""
        )

        # The wall figures are drawn linework, and the gap between that and a physical wall
        # length is large enough that quoting the raw number misleads: the sheet answered
        # "how much wall is there?" with 6,828 m for a 645 m2 three-storey building. Two
        # separate multipliers are at work and neither is recoverable from this artifact, so
        # the chunk states what the number is instead of implying it is a measurement.
        wall_caveat = (
            " These wall figures are DRAWN LINEWORK, not a physical wall quantity, and the "
            "difference is a large multiple rather than a rounding error. A wall is drawn as two "
            "parallel lines, so each one contributes roughly twice its length; and every storey "
            "is drawn on its own plan, with the building drawn again in section and elevation, so "
            "the same wall is measured several times over. Do NOT quote the total as 'the "
            "building has N metres of wall'. Report it as the total length of wall linework in "
            "the drawing, and say it is an upper bound on the physical wall length by an "
            "undetermined factor. The segment count carries the same caveat."
        )

        return [Chunk(
            text=(
                f"Wall network for project {self.job_id}: "
                f"{summary.get('wall_edge_count', len(edges))} wall segment(s) across "
                f"{summary.get('wall_network_count', 0)} connected network(s). "
                f"Total wall linework length: {total_length:.0f} mm ({total_length / 1000:.1f} m). "
                f"Longest single segment: {longest:.0f} mm. "
                f"{summary.get('opening_count', len(openings))} opening(s) attributed to a wall: "
                f"{door_count} door(s), {window_count} window(s)."
                f"{wall_caveat}"
                f"{placed_clause}{caveat_clause}{room_clause}"
            ),
            metadata=self._meta("spatial_summary"),
        )]

    def _chunk_room_spatial(self) -> List[Chunk]:  # noqa: C901
        """One chunk per room, fusing two independent dimension pipelines.

        Source A -- ``building_spatial_model.json`` (text_anchor pipeline):
          Uses spatial proximity of TEXT entities to DIMENSION entities inside
          the same drawing region.  Emits ``dimension_texts`` per room and a
          polygon ``area`` in mm squared.

        Source B -- ``room_spatial.json`` (Voronoi-proximity pipeline):
          Assigns every DIMENSION to the nearest room label by axis-weighted
          Euclidean distance.  Emits ``all_dimensions_m`` plus winner dims.

        Fusion logic:
          1. Parse dimension values from Source A.  If it has a usable pair,
             that is the primary answer (it is tied directly to matched
             DIMENSION entities via spatial overlap, not mere proximity).
          2. If Source A is incomplete, fall back to Source B.
          3. Cross-validate: when both sources agree within 15 percent, mark
             high-confidence.  When they disagree, surface both so the LLM
             can reason rather than blindly trusting a wrong winner.
          4. Include the polygon area as an independent sanity check.
        """
        import re as _re

        spatial = self._load("building_spatial_model.json") or {}
        room_sp = self._load("room_spatial.json") or {}

        rooms_rs = room_sp.get("rooms") or []
        if not rooms_rs:
            return []

        # Build lookup: label (upper) -> list of spatial-model room records
        sm_by_label: Dict[str, List[Dict[str, Any]]] = {}
        for r in spatial.get("rooms") or []:
            lbl = str(r.get("vlm_label") or r.get("label") or "").strip().upper()
            if lbl:
                sm_by_label.setdefault(lbl, []).append(r)

        def _parse_m(t: str):
            m = _re.search(r"([\d]+(?:\.[\d]+)?)", t.replace(",", "."))
            return float(m.group(1)) if m else None

        chunks: List[Chunk] = []
        for room in rooms_rs:
            label    = str(room.get("label") or "unnamed")
            floor    = room.get("floor") or ""
            level    = room.get("level") or ""
            room_id  = room.get("id") or ""
            all_dims = room.get("all_dimensions_m") or []
            dims_b   = room.get("dimensions") or {}

            # Source B: Voronoi winners
            w_b = dims_b.get("width_m")
            d_b = dims_b.get("depth_m")
            if w_b is None:
                cands = [v for v in (dims_b.get("width_candidates_m") or []) if v <= 10.0]
                w_b = cands[0] if cands else None
            if d_b is None:
                cands = [v for v in (dims_b.get("depth_candidates_m") or []) if v <= 10.0]
                d_b = cands[0] if cands else None

            # Source A: spatial-model text_anchor
            lx, ly = (room.get("label_position") or [0.0, 0.0])[:2]
            sm_records = sm_by_label.get(label.upper()) or []
            if len(sm_records) > 1 and (lx or ly):
                sm_records = sorted(
                    sm_records,
                    key=lambda r: (
                        (r["centroid"][0] / 1000.0 - lx) ** 2
                        + (r["centroid"][1] / 1000.0 - ly) ** 2
                    ),
                )
            sm: Dict[str, Any] = sm_records[0] if sm_records else {}
            dim_texts_a: List[str] = sm.get("dimension_texts") or []
            area_mm2: float = float(sm.get("area") or 0)
            area_m2_poly = round(area_mm2 / 1_000_000, 2) if area_mm2 > 0 else None

            parsed_a = sorted(
                [v for v in (_parse_m(t) for t in dim_texts_a) if v and 0.3 <= v <= 30.0]
            )
            w_a = d_a = None
            if len(parsed_a) >= 2:
                w_a, d_a = parsed_a[0], parsed_a[1]
            elif len(parsed_a) == 1:
                if w_b and abs(parsed_a[0] - w_b) < abs(parsed_a[0] - (d_b or 999)):
                    w_a = parsed_a[0]
                else:
                    d_a = parsed_a[0]

            # Fusion
            width_m = w_a if w_a else w_b
            depth_m = d_a if d_a else d_b
            source_note = ""

            if w_a and d_a and w_b and d_b:
                agree_w = abs(w_a - w_b) / max(w_a, 0.01) < 0.15
                agree_d = abs(d_a - d_b) / max(d_a, 0.01) < 0.15
                if agree_w and agree_d:
                    source_note = " (confirmed by two independent extraction pipelines)"
                else:
                    source_note = (
                        f" [spatial-model: {w_a:.2f}x{d_a:.2f} m"
                        f" | Voronoi: {w_b:.2f}x{d_b:.2f} m"
                        f" -- spatial-model value preferred]"
                    )
            elif w_a or d_a:
                source_note = " (spatial-model pipeline)"
            elif w_b or d_b:
                source_note = " (Voronoi proximity pipeline)"

            area_sqm = area_m2_poly
            if not area_sqm and width_m and depth_m:
                area_sqm = round(width_m * depth_m, 2)

            cross_note = ""
            if area_m2_poly and width_m and depth_m:
                computed = round(width_m * depth_m, 2)
                err = abs(computed - area_m2_poly) / max(area_m2_poly, 0.01)
                if err < 0.15:
                    cross_note = (
                        f"\nCross-check: {width_m:.2f} x {depth_m:.2f}"
                        f" = {computed:.2f} sqm, consistent with polygon area"
                        f" {area_m2_poly:.2f} sqm. HIGH confidence."
                    )
                else:
                    cross_note = (
                        f"\nCross-check: {width_m:.2f} x {depth_m:.2f}"
                        f" = {computed:.2f} sqm does NOT match polygon area"
                        f" {area_m2_poly:.2f} sqm -- dimensions or polygon may be imprecise."
                    )

            if width_m and depth_m:
                dim_sentence = f"{width_m:.2f} m (width) x {depth_m:.2f} m (depth){source_note}"
            elif width_m:
                dim_sentence = f"{width_m:.2f} m (width; depth unresolved){source_note}"
            elif depth_m:
                dim_sentence = f"{depth_m:.2f} m (depth; width unresolved){source_note}"
            else:
                dim_sentence = "unknown (no dimension annotations resolved to this room)"

            area_clause = f"\nPre-calculated Area: {area_sqm:.2f} sqm." if area_sqm else ""

            used = {width_m, depth_m} - {None}
            sub_dims = [v for v in all_dims if v not in used and 0.1 <= v <= 10.0][:4]
            other_dims = ""
            if sub_dims:
                other_dims = (
                    f"\nOther nearby Voronoi annotations: "
                    f"{chr(39).join('')}{(', '.join(f'{v:.2f} m' for v in sub_dims))}."
                )

            floor_clause = f"  |  Floor: {floor}" if floor else ""
            level_clause = f"  |  Level: {level}" if level else ""

            text = (
                f"Room: {label}{floor_clause}{level_clause}\n"
                f"Dimensions (authoritative, from CAD annotations): {dim_sentence}."
                f"{area_clause}{cross_note}{other_dims}\n"
                f"Note: Use ONLY these values when answering questions about "
                f"the size of {label}. Do NOT use polygon-area estimates from "
                f"other sources for this room."
            )

            chunks.append(Chunk(
                text=text,
                metadata=self._meta(
                    "room",
                    entity_id=room_id,
                    page_id="page_001",
                    status=label,
                ),
            ))

        return chunks

