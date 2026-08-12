"""End-to-end DWG processing CLI (the /upload orchestrator).

Usage:
    python process_dwg.py drawing.dwg

Reads DWG directly via Aspose.CAD (dwg/parser.py) - no CloudConvert/DXF conversion step. The
"dxf_semantic.json" / "conversion_status" naming below is kept as a stable artifact/report
contract (api/routes.py and the frontend read it) even though the source is now DWG, not DXF; see
dwg/parser.py's module docstring for what "conversion_status" now actually gates (a successful DWG
read, not a format conversion job).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cad.knowledge import KnowledgeBuilder
from design.annotations import clean_text
from compliance.engine import evaluate_knowledge_model_file, evaluate_knowledge_model_file_with_rules
from compliance.report import write_report
from dwg.isolation import run_isolated
from dwg.pages import segment_dwg_pages
from dwg.parser import AsposeDwgParser, parse_dwg_isolated
from dxf.parser import DXFParser, DXFParseResult
from entity_store.registry import EntityRegistry
from envvars import getenv, load_dotenv
from geometry.normalizer import normalize_pages_directory
from knowledge.builder import build_knowledge_model
from relations.engine import RelationEngine
from spatial.topology import build_spatial_model
from spatial.room_enricher import enrich_room_dimensions

LOGGER = logging.getLogger(__name__)
ProgressCallback = Callable[[str, str, Optional[int], Dict[str, Any]], None]


def _emit_progress(
    callback: Optional[ProgressCallback],
    stage: str,
    message: str,
    progress: Optional[int] = None,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    if callback is None:
        return
    callback(stage, message, progress, details or {})


def _make_stage_progress_relay(
    progress_callback: Optional[ProgressCallback],
    stage: str,
    stage_progress: int,
) -> Callable[[str, Dict[str, Any]], None]:
    """Bridge a sub-module's (name, heartbeat-details) callback into this
    module's (stage, message, progress, details) contract - same idea as the
    relation-graph stage's own inline `_relation_progress` below, generalized
    so the CAD-model (58%) and spatial-model (87%) stages, which previously
    had zero progress feedback for their now-indexed O(n) passes, stream live
    processed/total/rate heartbeats too instead of appearing frozen."""

    def _relay(name: str, details: Dict[str, Any]) -> None:
        processed = details.get("processed")
        total = details.get("total")
        rate = details.get("items_per_second")
        if processed is not None and total:
            pct = details.get("processed_pct")
            message = f"{name}: {processed}/{total} ({pct}%)"
            if rate:
                message += f" - {rate}/s"
        else:
            message = name
        _emit_progress(progress_callback, stage, message, stage_progress, details)

    return _relay


# The parser reports no per-entity classification confidence: `NormalizedEntity` has no such
# field, and reading a DWG is not a probabilistic inference in the first place. Anything asserted
# here is therefore fabricated - and the classifier *spends* it. `EntityClassifier` weights this
# value at `_W_SEM_CONFIDENCE` (0.30) against `CLASSIFICATION_THRESHOLD` (0.40), so the 1.0 this
# used to claim handed every entity 75% of a classification before a single piece of real evidence
# was examined. `_classify_line` then needed only `_W_LENGTH_SIGNAL` (0.22, for any line between
# 200 mm and 50 m - 70% of the sample drawing's lines) to reach 0.52 and return WALL with no layer
# corroboration at all: 4,977 walls on the sample of which 54.6% were furniture, the sheet border,
# stair treads and level annotations, and 7,790 m of "wall" in a 645 m2 three-storey building.
# Reporting the absence honestly lets the threshold mean what it says; WALL now has to be
# corroborated by a wall-purpose layer, and the count drops to 2,861, all of them on one.
_NO_PARSE_CONFIDENCE = 0.0


def _build_cad_model_from_parsed(
    parsed: DXFParseResult,
    domain_profile: str = "building",
    progress_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    sem_doc = {
        "file": parsed.source_path.name,
        "entity_count": len(parsed.entities),
        "type_counts": {},
        "average_confidence": _NO_PARSE_CONFIDENCE,
        "entities": [
            {
                "entity_id": e.entity_id,
                "type": e.entity_type.value,
                "primitive_type": e.entity_type.value,
                "confidence": _NO_PARSE_CONFIDENCE,
                "evidence": list(e.evidence),
                "geometry": dict(e.geometry),
                "layer": e.layer,
                "text_content": e.text_content,
                "source": dict(e.source),
                "source_handle": e.source_handle,
                "properties": dict(e.properties),
            }
            for e in parsed.entities
        ],
    }
    model = KnowledgeBuilder(domain_profile=domain_profile).build(
        {"documents": [sem_doc]},
        progress_callback=progress_callback,
    )
    return model.to_dict()


def _cad_document_digest(document: Dict[str, Any]) -> Dict[str, Any]:
    """The small slice of a CAD document that consumers outside this module actually read.

    RAG ingestion wants the layer names and the drawing's text; nothing anywhere reads the
    per-entity arrays, the classification evidence records, or the wall topology. Extracting
    them here (cad_model is already in memory) is what lets rag/chunker.py stop parsing a
    multi-gigabyte file to reach well under a megabyte of it.

    Labels are stripped of their MTEXT formatting runs on the way through. They used to be copied
    verbatim, so what reached the retriever was
    `{\\fVerdana|b0|i0|c0|p34;GROUND FLOOR PLAN}` rather than `GROUND FLOOR PLAN` - the codes are
    most of the string, they defeat keyword matching on the words that matter, and 6,169 raw
    characters cleaned down to 4,127. `design/annotations.clean_text` already did exactly this
    stripping for the design path; this reuses it rather than growing a second implementation.

    Occurrence counts are kept alongside the deduplicated list. The drawing labels the same room
    once per view it appears in, so the count is an upper bound on how many physical objects
    exist - but it is the only quantitative signal here at all, and without it a question like
    "how many bathrooms" has nothing to work from but the word BATH appearing once.
    """
    counts: Counter = Counter()
    for label in document.get("text_labels") or []:
        content = str(label.get("text_content") or label.get("text") or label.get("content") or "")
        cleaned = clean_text(content)
        if cleaned:
            counts[cleaned] += 1
    return {
        "source_file": document.get("source_file", ""),
        "entity_count": document.get("entity_count", 0),
        "type_counts": dict(document.get("type_counts") or {}),
        "layer_names": list((document.get("layer_table") or {}).keys()),
        # Deduplicated in first-appearance order; `text_label_counts` carries the multiplicity.
        "text_labels": list(counts.keys()),
        "text_label_counts": dict(counts),
    }


def _write_page_semantic(
    pages: List[Any],
    output_path: Path,
    entity_registry_path: Path,
) -> Dict[str, Any]:
    payload = {
        "page_count": len(pages),
        "entity_registry": str(entity_registry_path),
        "pages": [
            {
                "page_id": page.page_id,
                "page_name": page.page_name,
                "bounding_box": page.bounding_box,
                "entity_counts": dict(page.entity_counts),
                "entity_ids": [entity.id for entity in page.entities],
            }
            for page in pages
        ],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def _build_entity_registry(pages: List[Any], output_path: Path) -> EntityRegistry:
    registry = EntityRegistry()

    for page in pages:
        page_id = str(page.page_id)
        for entity in page.entities:
            raw = entity.to_dict()
            raw["page_id"] = page_id
            global_id = registry.register(raw)
            entity.id = global_id

        local_to_global = {
            str(record.get("original_id")): str(record.get("entity_id"))
            for record in registry.lookup_by_page(page_id)
            if isinstance(record, dict)
        }
        for entity in page.entities:
            for rel_key, rel_values in entity.relationships.items():
                if not isinstance(rel_values, list):
                    continue
                entity.relationships[rel_key] = [
                    local_to_global.get(str(value), str(value)) for value in rel_values
                ]

    registry.write_json(output_path)
    return registry


def _sha256_file(path: Path) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            if chunk:
                digest.update(chunk)
    return digest.hexdigest()


def _hash_directory_files(path: Path, pattern: str) -> Dict[str, str]:
    if not path.exists() or not path.is_dir():
        return {}
    results: Dict[str, str] = {}
    for file_path in sorted(path.glob(pattern)):
        digest = _sha256_file(file_path)
        if digest is not None:
            results[file_path.name] = digest
    return results


def _write_run_manifest(
    output_path: Path,
    report: Dict[str, Any],
    runtime_settings: Dict[str, Any],
    artifact_paths: Dict[str, Path],
) -> None:
    manifest = {
        "source_file": report.get("source_file"),
        "conversion_status": report.get("conversion_status"),
        "processing_time_seconds": report.get("processing_time_seconds"),
        "errors": list(report.get("errors") or []),
        "warnings": list(report.get("warnings") or []),
        "inputs": dict(report.get("inputs") or {}),
        "runtime_settings": dict(runtime_settings),
        "entity_counts": dict(report.get("entity_counts") or {}),
        "artifacts": {
            name: {
                "path": str(path),
                "exists": path.exists(),
                "sha256": _sha256_file(path),
            }
            for name, path in artifact_paths.items()
        },
        "normalized_pages": _hash_directory_files(artifact_paths["normalized_dir"], "page_*_geometry.json"),
        "segmented_pages": _hash_directory_files(artifact_paths["pages_dir"], "page_*.json"),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def process_dwg(
    dwg_path: Path,
    output_dir: Path = Path("output"),
    dwg_parser: Optional[DXFParser] = None,
    regulation_rules_path: Optional[Path] = None,
    domain_profile: str = "building",
    spatial_index_backend: Optional[str] = None,
    normalize_workers: Optional[int] = None,
    progress_callback: Optional[ProgressCallback] = None,
    skip_compliance: bool = False,
    build_relation_graph: bool = True,
) -> Dict[str, Any]:
    """Run the DWG pipeline.

    ``relation_graph.json`` is a diagnostic artifact only: the spatial, knowledge,
    and compliance stages build from the normalized page geometry, not from that
    graph.  Callers processing ordinary uploads can therefore disable it to avoid
    materialising an unbounded all-entity relation graph.  It remains enabled by
    default for CLI/backward compatibility and explicit relation-engine analysis.
    """
    start = time.perf_counter()
    output_dir.mkdir(parents=True, exist_ok=True)

    semantic_path = output_dir / "dxf_semantic.json"
    page_semantic_path = output_dir / "semantic" / "page_semantic.json"
    entity_registry_path = output_dir / "entity_registry.json"
    cad_model_path = output_dir / "cad_model.json"
    cad_model_summary_path = output_dir / "cad_model_summary.json"
    relation_graph_path = output_dir / "relation_graph.json"
    spatial_model_path = output_dir / "building_spatial_model.json"
    room_spatial_path = output_dir / "room_spatial.json"
    knowledge_model_path = output_dir / "building_knowledge_model.json"
    knowledge_graph_path = output_dir / "knowledge_graph.json"
    compliance_report_path = output_dir / "compliance_report.json"
    spatial_debug_path = output_dir / "spatial_debug.json"
    report_path = output_dir / "processing_report.json"
    manifest_path = output_dir / "run_manifest.json"
    pages_dir = output_dir / "pages"
    normalized_dir = output_dir / "normalized"

    resolved_spatial_backend = str(spatial_index_backend or getenv("DWG_SPATIAL_INDEX_BACKEND", "auto")).strip() or "auto"
    resolved_normalize_workers = normalize_workers
    if resolved_normalize_workers is None:
        env_workers = (getenv("DWG_NORMALIZE_WORKERS", "") or "").strip()
        if env_workers:
            try:
                resolved_normalize_workers = int(env_workers)
            except ValueError:
                resolved_normalize_workers = None

    report: Dict[str, Any] = {
        "source_file": str(dwg_path),
        "conversion_status": "not_run",
        "entity_counts": {
            "normalized_entities": 0,
            "cad_total_entities": 0,
            "segmented_pages": 0,
            "normalized_page_entities": 0,
        },
        "layers_detected": [],
        "processing_time_seconds": 0.0,
        "errors": [],
        "warnings": [],
        "inputs": {
            "regulation_rules": str(regulation_rules_path) if regulation_rules_path else None,
            "domain_profile": domain_profile,
            "spatial_index_backend": resolved_spatial_backend,
            "normalize_workers": resolved_normalize_workers,
            "build_relation_graph": build_relation_graph,
        },
        "outputs": {
            "dxf_semantic": str(semantic_path),
            "page_semantic": str(page_semantic_path),
            "entity_registry": str(entity_registry_path),
            "cad_model": str(cad_model_path),
            "relation_graph": str(relation_graph_path),
            "building_spatial_model": str(spatial_model_path),
            "building_knowledge_model": str(knowledge_model_path),
            "knowledge_graph": str(knowledge_graph_path),
            "compliance_report": str(compliance_report_path),
            "spatial_debug": str(spatial_debug_path),
            "processing_report": str(report_path),
            "run_manifest": str(manifest_path),
        },
    }

    try:
        _emit_progress(progress_callback, "Pipeline", "Pipeline started", 12, {"source_file": str(dwg_path)})
        if not dwg_path.exists():
            raise FileNotFoundError(f"DWG file not found: {dwg_path}")

        # write_semantic_output=False: AsposeDwgParser would otherwise write next to
        # dwg_path (the source file's own directory), not output_dir - the source file
        # no longer gets copied into output_dir first now that there's no conversion
        # step, so the semantic JSON is written explicitly to semantic_path below instead.
        parser = dwg_parser or AsposeDwgParser(
            write_semantic_output=False,
            progress_callback=lambda name, details: _emit_progress(
                progress_callback,
                "Extracting CAD entities",
                name,
                None,
                details,
            ),
        )

        _emit_progress(progress_callback, "Extracting CAD entities", "Parsing DWG", 35, {"dwg": str(dwg_path)})

        # The real parser's .parse() calls into Aspose.CAD's native DWG parser, which has been
        # observed to crash the whole process (Windows access violation) on a corrupt/malicious
        # DWG rather than raising a catchable exception. Run it in an isolated child process so
        # that crash only kills the child - dwg_parser is only ever a test double here (never the
        # real AsposeDwgParser), so isolating it would just break test injection for no benefit.
        if dwg_parser is None:
            parsed = run_isolated(parse_dwg_isolated, dwg_path, write_semantic_output=False)
        else:
            parsed = parser.parse(dwg_path)
        report["warnings"].extend(parsed.warnings)
        if parsed.errors:
            report["conversion_status"] = "failed"
            report["errors"].extend(parsed.errors)
            _emit_progress(
                progress_callback,
                "Extracting CAD entities",
                "DWG parse failed",
                100,
                {"errors": list(parsed.errors)},
            )
            return report

        if hasattr(parser, "write_semantic_json"):
            parser.write_semantic_json(parsed, semantic_path)
        report["conversion_status"] = "completed"
        report["entity_counts"]["normalized_entities"] = len(parsed.entities)
        report["layers_detected"] = sorted(parsed.layers.layers.keys())
        _emit_progress(
            progress_callback,
            "Extracting CAD entities",
            "DWG parse complete",
            50,
            {
                "normalized_entities": len(parsed.entities),
                "layers_detected": len(report["layers_detected"]),
            },
        )

        _emit_progress(progress_callback, "Building model", "Building CAD model", 58)
        cad_model = _build_cad_model_from_parsed(
            parsed,
            domain_profile=domain_profile,
            progress_callback=_make_stage_progress_relay(progress_callback, "Building model", 58),
        )
        cad_model_path.write_text(json.dumps(cad_model, indent=2), encoding="utf-8")
        # Written alongside cad_model.json (which can reach multiple GB on a full drawing) so
        # any caller that only needs top-level counts - like the frontend's summary dashboard -
        # never has to parse the full file. Free to compute here since cad_model is already
        # in memory; the alternative is every summary request re-parsing gigabytes of JSON.
        #
        # It also carries the per-document layer names and text labels, which is everything
        # RAG ingestion reads out of cad_model.json. That was measured at 0.63 MB of a 2,831 MB
        # file - 0.022% - and cost 13.7s plus a multi-GB memory spike per job to parse the rest.
        cad_model_summary_path.write_text(
            json.dumps(
                {
                    "total_entities": cad_model.get("total_entities", 0),
                    "document_count": cad_model.get("document_count", 0),
                    "global_type_counts": cad_model.get("global_type_counts", {}),
                    "warning_count": len(cad_model.get("warnings", []) or []),
                    # What unit the drawing itself is drawn in, and what everything downstream was
                    # rescaled to. Only dxf_semantic.json carried this, and at 23 MB nothing reads
                    # that file for one small block - so "is this drawing in metres or
                    # millimetres?" had no source at all, and was answered "millimetres" from the
                    # canonical unit of the pipeline's own geometry, which is a different question.
                    "units": {
                        "source_unit": parsed.source_unit,
                        "scale_to_mm": parsed.unit_scale_to_mm,
                        "insunits_code": parsed.insunits_code,
                        "canonical_unit": "MILLIMETERS",
                    },
                    "documents": [_cad_document_digest(doc) for doc in cad_model.get("documents", [])],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        report["entity_counts"]["cad_total_entities"] = int(cad_model.get("total_entities", 0))
        _emit_progress(
            progress_callback,
            "Building model",
            "CAD model generated",
            66,
            {"cad_total_entities": report["entity_counts"]["cad_total_entities"]},
        )

        _emit_progress(progress_callback, "Building model", "Segmenting pages", 70)
        pages_result = segment_dwg_pages(parsed, output_dir=pages_dir)
        report["warnings"].extend(pages_result.warnings)
        report["entity_counts"]["segmented_pages"] = len(pages_result.pages)
        _emit_progress(
            progress_callback,
            "Building model",
            "Page segmentation complete",
            74,
            {"pages": len(pages_result.pages)},
        )

        _emit_progress(progress_callback, "Building model", "Normalizing page geometry", 78)
        normalized_pages = normalize_pages_directory(
            pages_dir,
            output_dir=normalized_dir,
            max_workers=resolved_normalize_workers,
            spatial_index_backend=resolved_spatial_backend,
            # Relationships are computed once below, over every page's entities
            # together ("Building relation graph", 85%) - that pass is a
            # superset of (and, for multi-page drawings, more correct than) a
            # per-page pass, so doing it again here would silently duplicate
            # the single most expensive stage in the pipeline for no benefit.
            compute_relationships=False,
            progress_callback=lambda name, details: _emit_progress(
                progress_callback,
                "Normalizing page geometry",
                name,
                None,
                details,
            ),
        )
        report["entity_counts"]["normalized_page_entities"] = sum(len(page.entities) for page in normalized_pages)
        _build_entity_registry(normalized_pages, entity_registry_path)
        _emit_progress(
            progress_callback,
            "Building model",
            "Page geometry normalized",
            82,
            {"normalized_page_entities": report["entity_counts"]["normalized_page_entities"]},
        )

        _emit_progress(progress_callback, "Building model", "Writing page semantic", 84)
        _write_page_semantic(normalized_pages, page_semantic_path, entity_registry_path)

        if build_relation_graph:
            _emit_progress(progress_callback, "Building model", "Building relation graph", 85)
            relation_entities = (entity.to_dict() for page in normalized_pages for entity in page.entities)
            relation_engine = RelationEngine(spatial_index_backend=resolved_spatial_backend)

            def _relation_progress(details: Dict[str, Any]) -> None:
                phase = str(details.get("phase") or "")
                if phase == "index_ready":
                    _emit_progress(
                        progress_callback,
                        "Building model",
                        "Relation graph indexing complete",
                        85,
                        details,
                    )
                    return
                if phase == "processing":
                    processed = int(details.get("processed_entities") or 0)
                    total = int(details.get("total_entities") or 0)
                    pct = details.get("processed_pct")
                    msg = f"Relation graph processing {processed}/{total} entities ({pct}%)"
                    _emit_progress(
                        progress_callback,
                        "Building model",
                        msg,
                        85,
                        details,
                    )
                    return
                if phase == "complete":
                    _emit_progress(
                        progress_callback,
                        "Building model",
                        "Relation graph processing complete",
                        86,
                        details,
                    )

            relation_graph, relation_benchmarks = relation_engine.build_graph_with_progress(
                relation_entities,
                progress_callback=_relation_progress,
            )
            relation_engine.write_graph(relation_graph, relation_graph_path, relation_benchmarks)
            _emit_progress(
                progress_callback,
                "Building model",
                "Relation graph written",
                86,
                relation_benchmarks,
            )
        else:
            _emit_progress(
                progress_callback,
                "Building model",
                "Relation graph skipped for this upload",
                86,
                {"reason": "not required by spatial, knowledge, or compliance stages"},
            )

        # ── Optional VLM room-detection stage ──────────────────────────────────
        # Gated by DWG_VLM_ENABLED=true in .env.  When disabled (the default)
        # or when llama-server is unreachable, this block is a no-op and the
        # spatial model runs exactly as before.  Failures are non-fatal.
        vlm_hints: List[Any] = []
        vlm_enabled = (getenv("DWG_VLM_ENABLED", "false") or "false").lower().strip() in {
            "1", "true", "yes",
        }
        if vlm_enabled:
            _emit_progress(progress_callback, "Building model", "Running VLM room detection", 83)
            try:
                from vlm.client import VLMClient
                from vlm.render import render_page_tiles
                from vlm.room_detector import detect_rooms_from_image
                from vlm.spatial_merger import merge_vlm_hints

                vlm_client = VLMClient()
                if not vlm_client.is_available():
                    LOGGER.warning(
                        "VLM stage enabled but llama-server is unreachable at %s — "
                        "skipping visual room detection (geometry-only fallback).",
                        vlm_client.base_url,
                    )
                    report["warnings"].append(
                        f"VLM stage enabled (DWG_VLM_ENABLED=true) but llama-server "
                        f"is not reachable at {vlm_client.base_url}. "
                        "Room detection will use geometry only."
                    )
                else:
                    render_dir = output_dir / "renders"
                    tile_size = int((getenv("VLM_TILE_SIZE_PX", "1536") or "1536").strip())
                    overlap = float((getenv("VLM_TILE_OVERLAP", "0.15") or "0.15").strip())

                    page_results = render_page_tiles(
                        page_semantic_path=page_semantic_path,
                        entity_registry_path=entity_registry_path,
                        render_dir=render_dir,
                        tile_size_px=tile_size,
                        overlap=overlap,
                    )
                    all_tiles = [tile for pr in page_results for tile in pr.tiles]
                    LOGGER.info("VLM: rendered %d tiles across %d page(s)", len(all_tiles), len(page_results))

                    raw_detections = detect_rooms_from_image(all_tiles, vlm_client)
                    LOGGER.info("VLM: detected %d raw room candidates", len(raw_detections))

                    if raw_detections:
                        # entity list is not available at this stage — pass empty list;
                        # merge_vlm_hints will still do bbox→coords conversion and
                        # polygon matching.  Text-entity matching needs the flattened
                        # entity list which is built inside build_spatial_model().
                        # The spatial_merger in topology receives the enriched hints.
                        vlm_hints = merge_vlm_hints(
                            vlm_detections=raw_detections,
                            rooms=[],
                            room_polygons={},
                            entities=[],
                            page_id=str(page_results[0].page_id) if page_results else "page_001",
                        )
                        _emit_progress(
                            progress_callback,
                            "Building model",
                            f"VLM detected {len(vlm_hints)} room labels",
                            84,
                            {"vlm_hints": len(vlm_hints)},
                        )

            except Exception as exc:  # noqa: BLE001
                LOGGER.warning("VLM stage failed (non-fatal): %s", exc)
                report["warnings"].append(f"VLM room detection stage failed and was skipped: {exc}")
                vlm_hints = []
        # ── End VLM stage ──────────────────────────────────────────────────────

        _emit_progress(progress_callback, "Building model", "Building spatial model", 87)
        build_spatial_model(
            page_semantic_path,
            output_path=spatial_model_path,
            debug_output_path=spatial_debug_path,
            entity_registry_path=entity_registry_path,
            progress_callback=_make_stage_progress_relay(progress_callback, "Building model", 87),
            vlm_hints=vlm_hints if vlm_hints else None,
            dxf_semantic_path=semantic_path,
        )
        # Room-dimension enrichment: link every room label to its DIMENSION annotations
        # via Voronoi ownership. Non-fatal — extraction has already succeeded by this point.
        try:
            _emit_progress(progress_callback, "Building model", "Enriching room dimensions", 89)
            enrich_room_dimensions(
                dxf_semantic_path=semantic_path,
                output_path=room_spatial_path,
            )
        except Exception as _re_exc:  # noqa: BLE001
            LOGGER.warning("Room dimension enrichment failed (non-fatal): %s", _re_exc)
        _emit_progress(progress_callback, "Building model", "Building knowledge model", 91)
        knowledge_model = build_knowledge_model(
            spatial_model_path=spatial_model_path,
            page_semantic_path=page_semantic_path,
            output_path=knowledge_model_path,
            entity_registry_path=entity_registry_path,
            graph_output_path=knowledge_graph_path,
        )
        report["warnings"].extend(knowledge_model.get("warnings", []))
        if skip_compliance:
            _emit_progress(progress_callback, "Building model", "Compliance checks skipped (skip_compliance=True)", 96)
        else:
            _emit_progress(progress_callback, "Building model", "Running compliance checks", 94)
            if regulation_rules_path is not None:
                if regulation_rules_path.exists():
                    compliance = evaluate_knowledge_model_file_with_rules(
                        knowledge_model_path=knowledge_model_path,
                        rules_path=regulation_rules_path,
                        domain_profile=domain_profile,
                    )
                else:
                    report["warnings"].append(f"Regulation rules file not found, using defaults: {regulation_rules_path}")
                    compliance = evaluate_knowledge_model_file(knowledge_model_path, domain_profile=domain_profile)
            else:
                compliance = evaluate_knowledge_model_file(knowledge_model_path, domain_profile=domain_profile)
            write_report(compliance, compliance_report_path)
            _emit_progress(progress_callback, "Building model", "Compliance report written", 96)

    except Exception as exc:  # noqa: BLE001
        LOGGER.exception("DWG processing failed for %s", dwg_path)
        report["errors"].append(str(exc))
        # `conversion_status` is set to "completed" as soon as the DWG *read* succeeds, which is
        # long before the model-building stages. Leaving it there when a later stage raised makes
        # processing_report.json / run_manifest.json read as a clean run that merely happens to
        # carry an error string - and the artifacts it claims are on disk are partial or absent.
        # api/routes.py catches this (it fails the job when `errors` is non-empty), but the CLI
        # and anything reading the manifest do not.
        report["conversion_status"] = "failed"
        _emit_progress(progress_callback, "Failed", "Pipeline exception raised", 100, {"error": str(exc)})
    finally:
        report["processing_time_seconds"] = round(time.perf_counter() - start, 4)
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        _write_run_manifest(
            manifest_path,
            report,
            runtime_settings={
                "spatial_index_backend": resolved_spatial_backend,
                "normalize_workers": resolved_normalize_workers,
            },
            artifact_paths={
                "dxf_semantic": semantic_path,
                "page_semantic": page_semantic_path,
                "entity_registry": entity_registry_path,
                "cad_model": cad_model_path,
                "relation_graph": relation_graph_path,
                "building_spatial_model": spatial_model_path,
                "building_knowledge_model": knowledge_model_path,
                "knowledge_graph": knowledge_graph_path,
                "compliance_report": compliance_report_path,
                "spatial_debug": spatial_debug_path,
                "processing_report": report_path,
                "pages_dir": pages_dir,
                "normalized_dir": normalized_dir,
            },
        )
        if report.get("errors"):
            _emit_progress(progress_callback, "Failed", "Pipeline finished with errors", 100, {"errors": report.get("errors", [])})
        else:
            _emit_progress(progress_callback, "Complete", "Pipeline finished successfully", 100)

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Process one DWG file into semantic + CAD model outputs.")
    parser.add_argument("dwg", help="Path to input DWG file")
    parser.add_argument("-o", "--output", default="output", help="Output directory (default: output)")
    parser.add_argument("--regulations", default=None, help="Optional OCR-derived regulations JSON file")
    parser.add_argument("--domain-profile", default="building", help="Domain profile for classification/compliance (e.g., building, industrial)")
    parser.add_argument("--spatial-index-backend", choices=["auto", "grid", "rtree"], default=None, help="Force spatial index backend for reproducible runs")
    parser.add_argument("--normalize-workers", type=int, default=None, help="Force normalization worker count for reproducible runs")
    parser.add_argument("--skip-relation-graph", action="store_true", help="Skip the optional relation_graph.json diagnostic artifact")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    # CLI only (the API loads .env itself in api/main.py). Without it this runs Aspose.CAD
    # unlicensed, which truncates the parse to a fraction of the drawing -- see
    # envvars.load_dotenv.
    load_dotenv()

    regulations = Path(args.regulations) if args.regulations else None
    result = process_dwg(
        Path(args.dwg),
        Path(args.output),
        regulation_rules_path=regulations,
        domain_profile=str(args.domain_profile or "building"),
        spatial_index_backend=args.spatial_index_backend,
        normalize_workers=args.normalize_workers,
        build_relation_graph=not args.skip_relation_graph,
    )
    ok = result.get("conversion_status") == "completed" and not result.get("errors")

    print(f"Conversion status: {result.get('conversion_status')}")
    print(f"Normalized entities: {result.get('entity_counts', {}).get('normalized_entities', 0)}")
    print(f"CAD total entities: {result.get('entity_counts', {}).get('cad_total_entities', 0)}")
    print(f"Segmented pages: {result.get('entity_counts', {}).get('segmented_pages', 0)}")
    print(f"Layers detected: {len(result.get('layers_detected', []))}")
    if result.get("warnings"):
        print(f"Warnings: {len(result.get('warnings', []))}")
        for warning in result["warnings"]:
            print(f"  - {warning}")
    if result.get("errors"):
        print(f"Errors: {len(result.get('errors', []))}")
        for error in result["errors"]:
            print(f"  - {error}")

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
