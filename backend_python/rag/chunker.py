"""Convert DWF job artifacts into natural-language chunks ready for embedding."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class Chunk:
    text: str
    metadata: Dict[str, Any] = field(default_factory=dict)


class JobChunker:
    def __init__(self, job_id: str, job_dir: Path) -> None:
        self.job_id = job_id
        self.job_dir = job_dir

    def chunk(self) -> List[Chunk]:
        adjacency = self._load_adjacency()
        chunks: List[Chunk] = []
        chunks.extend(self._chunk_knowledge_model(adjacency))
        chunks.extend(self._chunk_compliance())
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

            # Two evidence conventions, because two engines emit this shape (see
            # compliance/plot_engine.py's docstring): engine.py's egress rules carry bare
            # `measured`/`required` in millimetres, while plot_engine.py's municipal rules carry
            # `observed_m`/`required_m` in metres. Reading only the first left every measured
            # plot finding — the setback distance, the coverage percentage — out of the chunk
            # text, so the chat assistant could not quote a number the report had.
            reason = evidence.get("reason")
            detail = ""
            if evidence.get("measured") is not None and evidence.get("required") is not None:
                detail = f" Measured {evidence['measured']}mm, required {evidence['required']}mm."
            elif evidence.get("observed_m") is not None and evidence.get("required_m") is not None:
                detail = f" Measured {evidence['observed_m']}m, required {evidence['required_m']}m."
            elif evidence.get("observed_pct") is not None:
                detail = f" Measured {evidence['observed_pct']}%."
            elif reason:
                detail = f" Reason: {reason}."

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
                {"layer_names": d.get("layer_names") or [], "texts": d.get("text_labels") or []}
                for d in documents
                if isinstance(d, dict)
            ]

        data = self._load("cad_model.json")
        if not data:
            return []
        out: List[Dict[str, Any]] = []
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
                "texts": list(dict.fromkeys(texts)),
            })
        return out

    def _chunk_cad_model(self) -> List[Chunk]:
        chunks: List[Chunk] = []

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

            # Text labels (actual DXF text — room names, annotations, etc.)
            unique = list(dict.fromkeys(doc["texts"]))
            if unique:
                chunks.append(Chunk(
                    text=(
                        f"Text labels in drawing: "
                        f"{', '.join(repr(t) for t in unique[:40])}. "
                        f"Total {len(unique)} unique label(s)."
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
