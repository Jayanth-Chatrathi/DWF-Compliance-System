"""Convert DWF job artifacts into natural-language chunks ready for embedding."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class Chunk:
    text: str
    metadata: Dict[str, Any] = field(default_factory=dict)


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
        chunks.extend(self._chunk_compliance())
        chunks.extend(self._chunk_rules())
        chunks.extend(self._chunk_design())
        chunks.extend(self._chunk_cad_model())
        chunks.extend(self._chunk_spatial_model())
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

    def _load_compliance_artifact(self, filename: str) -> Optional[Dict[str, Any]]:
        """Read a flow-internal artifact from `compliance/` (e.g. rules.json), not the top-level
        job dir. api/routes.py only copies compliance_report.json/.pdf up to the job dir proper
        (see wiki/pipeline.md §0), so rules.json - the parsed certificate text, the actual prose
        conditions, and the certificate's own plot/owner facts - only ever lives here. A job whose
        compliance flow failed (non-fatal - see CLAUDE.md) simply has no compliance/ subdir."""
        path = self.job_dir / "compliance" / filename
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

        chunks.append(Chunk(
            text=(
                f"Project {self.job_id}: building plan with {len(pages)} page(s) "
                f"and {total_rooms} detected room(s)."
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
                    f"Page {page_id} ('{page_name}'): contains {len(rooms)} room(s) "
                    f"and approximately {entity_count} entities."
                ),
                metadata=self._meta("page", page_id=page_id),
            ))

            for room in rooms:
                chunks.append(self._room_chunk(room, page_id, adjacency))

        return chunks

    def _room_chunk(self, room: Dict[str, Any], page_id: str, adjacency: Dict[str, List[str]]) -> Chunk:
        rid = str(room.get("id") or "unknown")
        area_mm2 = float(room.get("area") or 0)
        area_m2 = area_mm2 / 1_000_000
        centroid = room.get("centroid") or [0.0, 0.0]
        cx = float(centroid[0]) if len(centroid) >= 1 else 0.0
        cy = float(centroid[1]) if len(centroid) >= 2 else 0.0
        wall_ids = room.get("wall_ids") or []
        door_ids = room.get("door_ids") or []
        window_ids = room.get("window_ids") or []
        adjacent = list(dict.fromkeys(adjacency.get(rid, [])))

        parts = [f"Room {rid} on page {page_id}:"]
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

    # ── compliance/rules.json (flow's parsed certificate: PlanningRules) ─────────────────────

    def _chunk_rules(self) -> List[Chunk]:
        """The certificate's own prose, as OCR'd/parsed - not the compliance engine's pass/fail
        verdicts about it. compliance_report.json only carries what plot_engine.py chose to
        structure into required/observed pairs; conditions that aren't modelled as a rule at all
        (e.g. which floors a finish-matching clause applies to, what the mezzanine is and isn't
        allowed to be used for, whether a front setback is even printed) previously had no chunk
        anywhere, so the chat assistant had nothing to quote and either refused or guessed. This
        also carries the certificate's own plot_no/owner, distinct from - and sometimes
        conflicting with - whatever the drawing's title block says elsewhere in context; that
        conflict must be surfaced, not silently resolved by picking one."""
        data = self._load_compliance_artifact("rules.json")
        if not data:
            return []

        chunks: List[Chunk] = []
        plot = data.get("plot") or {}

        plot_bits: List[str] = []
        if plot.get("plot_no"):
            plot_bits.append(f"plot number {plot['plot_no']}")
        if plot.get("owner"):
            plot_bits.append(f"owner {plot['owner']}")
        if plot.get("zone"):
            plot_bits.append(f"zone {plot['zone']}")
        if plot.get("area_sqm") is not None:
            plot_bits.append(f"area {plot['area_sqm']:g} m²")
        if plot.get("survey_no"):
            plot_bits.append(f"survey number {plot['survey_no']}")
        if plot_bits:
            chunks.append(Chunk(
                text=(
                    f"Plot/planning certificate for project {self.job_id} states: "
                    f"{'; '.join(plot_bits)}. This is the certificate's own stated identity for "
                    f"the plot - if the drawing's title block or other text names a different "
                    f"plot number or owner, that is a genuine discrepancy between sources, not "
                    f"a value to silently prefer one of."
                ),
                metadata=self._meta("certificate_plot"),
            ))

        if data.get("height_code") or data.get("permitted_floors"):
            chunks.append(Chunk(
                text=(
                    f"Permitted height/floors per certificate: height code "
                    f"{data.get('height_code') or 'not stated'}, permitted floors: "
                    f"{', '.join(data.get('permitted_floors') or []) or 'not stated'}."
                ),
                metadata=self._meta("certificate_rule"),
            ))

        if data.get("permitted_use") or data.get("permitted_use_text"):
            chunks.append(Chunk(
                text=(
                    f"Permitted land use per certificate: "
                    f"{', '.join(data.get('permitted_use') or []) or 'not stated'} "
                    f"(original text: {data.get('permitted_use_text') or 'n/a'})."
                ),
                metadata=self._meta("certificate_rule"),
            ))

        setback_bits: List[str] = []
        if data.get("setback_side_m") is not None:
            setback_bits.append(f"side setback {data['setback_side_m']:g} m")
        if data.get("setback_rear_m") is not None:
            setback_bits.append(f"rear setback {data['setback_rear_m']:g} m")
        front_note = data.get("setback_front_note") or ""
        front_clause = (
            f" No numeric front setback is printed on the certificate; the certificate's note on "
            f"the front boundary reads: \"{front_note}\"." if front_note
            else " No front setback (numeric or note) is printed on the certificate at all."
        )
        if setback_bits or front_note:
            chunks.append(Chunk(
                text=(
                    f"Setback requirements per certificate: "
                    f"{'; '.join(setback_bits) if setback_bits else 'none stated'}."
                    f"{front_clause}"
                ),
                metadata=self._meta("certificate_rule"),
            ))

        if data.get("mezzanine_uses") or data.get("mezzanine_residential_allowed") is not None:
            allowed = data.get("mezzanine_residential_allowed")
            allowed_clause = (
                "Residential use on the mezzanine is explicitly NOT permitted."
                if allowed is False else
                "Residential use on the mezzanine is permitted." if allowed is True
                else "Whether residential use is permitted on the mezzanine is not stated."
            )
            uses = data.get("mezzanine_uses") or []
            uses_clause = f" Permitted mezzanine uses: {'; '.join(uses)}." if uses else ""
            chunks.append(Chunk(
                text=f"Mezzanine use restriction per certificate: {allowed_clause}{uses_clause}",
                metadata=self._meta("certificate_rule"),
            ))

        if data.get("parking_note") or data.get("parking_mandatory") is not None:
            mandatory = data.get("parking_mandatory")
            mandatory_clause = (
                "Parking is mandatory." if mandatory is True
                else "Parking is not unconditionally mandatory." if mandatory is False
                else "Whether parking is mandatory is not stated."
            )
            note = data.get("parking_note") or ""
            note_clause = f" Certificate note: \"{note}\"." if note else ""
            chunks.append(Chunk(
                text=f"Parking requirement per certificate: {mandatory_clause}{note_clause}",
                metadata=self._meta("certificate_rule"),
            ))

        for i, condition in enumerate(data.get("conditions") or [], start=1):
            chunks.append(Chunk(
                text=f"Certificate condition {i} (project {self.job_id}): {condition}",
                metadata=self._meta("certificate_condition"),
            ))

        if data.get("conditions") is not None:
            n = len(data.get("conditions") or [])
            listed = "; ".join(data.get("conditions") or [])
            chunks.append(Chunk(
                text=(
                    f"Full list of {n} numbered certificate condition(s) for project "
                    f"{self.job_id}: {listed if listed else 'none printed'}. Any restriction not "
                    f"appearing in this list, in the mezzanine-use restriction, or in the setback/"
                    f"parking/use fields above is not present on the certificate - it must not be "
                    f"assumed or inferred from a prior answer, a similar project, or general "
                    f"expectations about this building type."
                ),
                metadata=self._meta("certificate_conditions_summary"),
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

        # Which storeys the building *has* is a different question from which storeys have
        # labelled units, and only the latter is derivable from the unit list: the sample's
        # first floor and roof carry no tenancy labels at all, so a chunk built from units
        # alone answered "which floors does this building have" with two of its four.
        storeys = [str(f) for f in (data.get("floors_present") or [])]
        code = str(data.get("height_code") or "")
        storey_clause = ""
        if storeys:
            storey_clause = (
                f" Storeys present in the drawing: {', '.join(storeys)}"
                + (f" (height code {code})" if code else "")
                + ". Not every storey necessarily has labelled units."
            )

        chunks.append(Chunk(
            text=(
                f"Design unit schedule for project {self.job_id}: {len(units)} labelled unit(s) "
                f"across {len(floor_order)} floor(s). Labelled area by floor (sum of each floor's "
                f"unit AREA= callouts, not a geometry measurement): "
                f"{'; '.join(floor_clauses) if floor_clauses else 'no units labelled'}."
                f"{total_clause}{storey_clause} This is distinct from any compliance-report "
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
        """Per-document layer names and text-label occurrence counts, from the cheapest source
        available.

        Only two fields of cad_model.json are used here, and on a real job they are 0.63 MB of
        a 2,831 MB file - parsing the whole thing cost 13.7s and a multi-gigabyte memory spike
        per ingest. process_dwg.py now writes the same fields into cad_model_summary.json,
        which is a few hundred KB. Jobs processed before that still fall back to the full file
        so re-ingesting an old job keeps working.

        `text_counts` is a label -> occurrence count mapping, not a deduplicated list: "how many
        BATH labels are there" is unanswerable once duplicates are collapsed, and a drawing
        legitimately repeats a room/fixture label once per view it's depicted on. The digest
        (cad_model_summary.json) carries counts the same way as of the fix below; a digest
        written before that still stores a bare deduplicated list, which is treated as count 1
        per label rather than crashing - counts are simply unavailable for those older jobs.
        """
        summary = self._load("cad_model_summary.json")
        documents = (summary or {}).get("documents")
        if isinstance(documents, list) and documents:
            out: List[Dict[str, Any]] = []
            for d in documents:
                if not isinstance(d, dict):
                    continue
                raw = d.get("text_labels")
                if isinstance(raw, dict):
                    counts = Counter({str(k): int(v) for k, v in raw.items()})
                else:
                    counts = Counter(raw or [])  # legacy digest: list, already deduped -> count 1
                out.append({"layer_names": d.get("layer_names") or [], "text_counts": counts})
            return out

        data = self._load("cad_model.json")
        if not data:
            return []
        out = []
        for doc in data.get("documents") or []:
            texts: List[str] = []
            for label in doc.get("text_labels") or []:
                content = str(
                    label.get("text_content") or label.get("text") or label.get("content") or ""
                ).strip()
                if content:
                    texts.append(content)
            out.append({
                "layer_names": list((doc.get("layer_table") or {}).keys()),
                "text_counts": Counter(texts),
            })
        return out

    def _chunk_cad_model(self) -> List[Chunk]:
        chunks: List[Chunk] = []
        total_counts: Counter = Counter()

        for doc in self._cad_documents():
            names = doc["layer_names"]
            if names:
                chunks.append(Chunk(
                    text=(
                        f"Drawing layers: {', '.join(names[:30])}. "
                        f"Total {len(names)} layer(s)."
                    ),
                    metadata=self._meta("layer_summary"),
                ))
            total_counts.update(doc["text_counts"])

        if total_counts:
            ranked = sorted(total_counts.items(), key=lambda kv: (-kv[1], kv[0]))
            rendered = ", ".join(
                f"{t!r} x{n}" if n > 1 else repr(t) for t, n in ranked[:60]
            )
            total_occurrences = sum(total_counts.values())
            chunks.append(Chunk(
                text=(
                    f"Text labels in drawing (raw occurrence counts, not physically "
                    f"deduplicated - the same physical fixture/room is often depicted, and "
                    f"therefore labelled, on more than one view/sheet, so this overstates a "
                    f"physical count): {rendered}. Total {len(total_counts)} distinct label "
                    f"string(s), {total_occurrences} occurrence(s) across all documents. "
                    f"Showing the {min(60, len(total_counts))} most frequent."
                ),
                metadata=self._meta("text_labels"),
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
        unmatched_clause = (
            f" {len(unmatched)} additional door/window entit{'y' if len(unmatched) == 1 else 'ies'} "
            f"could not be matched to a wall and are not included in this count."
            if unmatched
            else ""
        )

        return [Chunk(
            text=(
                f"Wall network for project {self.job_id}: "
                f"{summary.get('wall_edge_count', len(edges))} wall segment(s) across "
                f"{summary.get('wall_network_count', 0)} connected network(s). "
                f"Total wall length: {total_length:.0f} mm ({total_length / 1000:.1f} m). "
                f"Longest wall: {longest:.0f} mm. "
                f"{summary.get('opening_count', len(openings))} opening(s): "
                f"{door_count} door(s), {window_count} window(s).{unmatched_clause}"
            ),
            metadata=self._meta("spatial_summary"),
        )]
