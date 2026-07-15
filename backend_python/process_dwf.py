"""End-to-end DWF processing CLI.

Usage:
    python process_dwf.py drawing.dwf
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cad.knowledge import KnowledgeBuilder
from compliance.engine import evaluate_knowledge_model_file, evaluate_knowledge_model_file_with_rules
from compliance.report import write_report
from conversion.client import ConversionClient
from conversion.cloudconvert import CloudConvertClient
from conversion.models import ConversionRequest
from dxf.pages import segment_dxf_pages
from dxf.parser import DXFParser, DXFParseResult, EzdxfParser
from entity_store.registry import EntityRegistry
from geometry.normalizer import normalize_pages_directory
from knowledge.builder import build_knowledge_model
from relations.engine import RelationEngine
from spatial.topology import build_spatial_model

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


def _build_cad_model_from_parsed(parsed: DXFParseResult, domain_profile: str = "building") -> Dict[str, Any]:
    sem_doc = {
        "file": parsed.source_path.name,
        "entity_count": len(parsed.entities),
        "type_counts": {},
        "average_confidence": 1.0,
        "entities": [
            {
                "entity_id": e.entity_id,
                "type": e.entity_type.value,
                "primitive_type": e.entity_type.value,
                "confidence": 1.0,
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
    model = KnowledgeBuilder(domain_profile=domain_profile).build({"documents": [sem_doc]})
    return model.to_dict()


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
            old_id = entity.id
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


def process_dwf(
    dwf_path: Path,
    output_dir: Path = Path("output"),
    conversion_client: Optional[ConversionClient] = None,
    dxf_parser: Optional[DXFParser] = None,
    regulation_rules_path: Optional[Path] = None,
    domain_profile: str = "building",
    preconverted_dxf_path: Optional[Path] = None,
    spatial_index_backend: Optional[str] = None,
    normalize_workers: Optional[int] = None,
    progress_callback: Optional[ProgressCallback] = None,
) -> Dict[str, Any]:
    """Run full DWF processing pipeline and write all required output artifacts."""
    start = time.perf_counter()
    output_dir.mkdir(parents=True, exist_ok=True)

    converted_dxf_path = output_dir / "converted.dxf"
    semantic_path = output_dir / "dxf_semantic.json"
    page_semantic_path = output_dir / "semantic" / "page_semantic.json"
    entity_registry_path = output_dir / "entity_registry.json"
    cad_model_path = output_dir / "cad_model.json"
    relation_graph_path = output_dir / "relation_graph.json"
    spatial_model_path = output_dir / "building_spatial_model.json"
    knowledge_model_path = output_dir / "building_knowledge_model.json"
    knowledge_graph_path = output_dir / "knowledge_graph.json"
    compliance_report_path = output_dir / "compliance_report.json"
    spatial_debug_path = output_dir / "spatial_debug.json"
    report_path = output_dir / "processing_report.json"
    manifest_path = output_dir / "run_manifest.json"
    pages_dir = output_dir / "pages"
    normalized_dir = output_dir / "normalized"

    resolved_spatial_backend = str(spatial_index_backend or os.getenv("DWF_SPATIAL_INDEX_BACKEND", "auto")).strip() or "auto"
    resolved_normalize_workers = normalize_workers
    if resolved_normalize_workers is None:
        env_workers = os.getenv("DWF_NORMALIZE_WORKERS", "").strip()
        if env_workers:
            try:
                resolved_normalize_workers = int(env_workers)
            except ValueError:
                resolved_normalize_workers = None

    report: Dict[str, Any] = {
        "source_file": str(dwf_path),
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
            "preconverted_dxf": str(preconverted_dxf_path) if preconverted_dxf_path else None,
            "spatial_index_backend": resolved_spatial_backend,
            "normalize_workers": resolved_normalize_workers,
        },
        "outputs": {
            "converted_dxf": str(converted_dxf_path),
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
        _emit_progress(progress_callback, "Pipeline", "Pipeline started", 12, {"source_file": str(dwf_path)})
        if not dwf_path.exists():
            raise FileNotFoundError(f"DWF file not found: {dwf_path}")

        parser = dxf_parser or EzdxfParser(
            write_semantic_output=True,
            output_filename="dxf_semantic.json",
            progress_callback=lambda name, details: _emit_progress(
                progress_callback,
                "Extracting CAD entities",
                name,
                None,
                details,
            ),
        )

        if preconverted_dxf_path is not None:
            if not preconverted_dxf_path.exists():
                raise FileNotFoundError(f"Preconverted DXF file not found: {preconverted_dxf_path}")
            report["conversion_status"] = "completed"
            _emit_progress(
                progress_callback,
                "Converting DWF -> DXF",
                "Using preconverted DXF",
                28,
                {"output_path": str(preconverted_dxf_path)},
            )
            if preconverted_dxf_path.resolve() != converted_dxf_path.resolve():
                shutil.copyfile(preconverted_dxf_path, converted_dxf_path)
        else:
            client = conversion_client or CloudConvertClient()
            _emit_progress(progress_callback, "Converting DWF -> DXF", "Submitting conversion job", 18)

            conversion = client.convert(ConversionRequest(source_path=dwf_path))
            if not conversion.ok or conversion.output_path is None:
                report["conversion_status"] = "failed"
                report["errors"].extend(conversion.errors or ["CloudConvert conversion failed"])
                report["warnings"].extend(conversion.warnings)
                _emit_progress(
                    progress_callback,
                    "Converting DWF -> DXF",
                    "Conversion failed",
                    100,
                    {"errors": list(report["errors"])} ,
                )
                return report

            report["conversion_status"] = "completed"
            report["warnings"].extend(conversion.warnings)
            _emit_progress(
                progress_callback,
                "Converting DWF -> DXF",
                "Conversion completed",
                28,
                {"output_path": str(conversion.output_path)},
            )

            if conversion.output_path.resolve() != converted_dxf_path.resolve():
                shutil.copyfile(conversion.output_path, converted_dxf_path)

        _emit_progress(progress_callback, "Extracting CAD entities", "Parsing DXF", 35, {"dxf": str(converted_dxf_path)})

        parsed = parser.parse(converted_dxf_path)
        report["warnings"].extend(parsed.warnings)
        if parsed.errors:
            report["errors"].extend(parsed.errors)
            _emit_progress(
                progress_callback,
                "Extracting CAD entities",
                "DXF parse failed",
                100,
                {"errors": list(parsed.errors)},
            )
            return report

        report["entity_counts"]["normalized_entities"] = len(parsed.entities)
        report["layers_detected"] = sorted(parsed.layers.layers.keys())
        _emit_progress(
            progress_callback,
            "Extracting CAD entities",
            "DXF parse complete",
            50,
            {
                "normalized_entities": len(parsed.entities),
                "layers_detected": len(report["layers_detected"]),
            },
        )

        _emit_progress(progress_callback, "Building model", "Building CAD model", 58)
        cad_model = _build_cad_model_from_parsed(parsed, domain_profile=domain_profile)
        cad_model_path.write_text(json.dumps(cad_model, indent=2), encoding="utf-8")

        report["entity_counts"]["cad_total_entities"] = int(cad_model.get("total_entities", 0))
        _emit_progress(
            progress_callback,
            "Building model",
            "CAD model generated",
            66,
            {"cad_total_entities": report["entity_counts"]["cad_total_entities"]},
        )

        _emit_progress(progress_callback, "Building model", "Segmenting pages", 70)
        pages_result = segment_dxf_pages(converted_dxf_path, output_dir=output_dir / "pages")
        report["warnings"].extend(pages_result.warnings)
        report["entity_counts"]["segmented_pages"] = len(pages_result.pages)

        # segment_dxf_pages() re-reads the already-successfully-parsed DXF file
        # independently; if that read fails, it currently records a *warning*
        # (not an error) and returns zero pages. Left unchecked, the pipeline
        # would silently continue with an empty pages/normalized directory and
        # report success with entity_counts showing 0 - a silent data-loss bug
        # rather than a visible failure. Surface it as a hard error instead.
        if not pages_result.pages and any("Failed to read DXF" in w for w in pages_result.warnings):
            report["conversion_status"] = "failed"
            report["errors"].append(
                "Page segmentation produced zero pages because the converted DXF could not be "
                "re-read; see warnings for details."
            )
            _emit_progress(
                progress_callback,
                "Building model",
                "Page segmentation failed",
                100,
                {"errors": list(report["errors"])},
            )
            return report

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

        _emit_progress(progress_callback, "Building model", "Building spatial model", 87)
        build_spatial_model(
            page_semantic_path,
            output_path=spatial_model_path,
            debug_output_path=spatial_debug_path,
            entity_registry_path=entity_registry_path,
        )
        _emit_progress(progress_callback, "Building model", "Building knowledge model", 91)
        knowledge_model = build_knowledge_model(
            spatial_model_path=spatial_model_path,
            page_semantic_path=page_semantic_path,
            output_path=knowledge_model_path,
            entity_registry_path=entity_registry_path,
            graph_output_path=knowledge_graph_path,
        )
        report["warnings"].extend(knowledge_model.get("warnings", []))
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
        LOGGER.exception("DWF processing failed for %s", dwf_path)
        report["errors"].append(str(exc))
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
                "preconverted_dxf": str(preconverted_dxf_path) if preconverted_dxf_path else None,
            },
            artifact_paths={
                "converted_dxf": converted_dxf_path,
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
    parser = argparse.ArgumentParser(description="Process one DWF file into DXF + semantic + CAD model outputs.")
    parser.add_argument("dwf", help="Path to input DWF file")
    parser.add_argument("-o", "--output", default="output", help="Output directory (default: output)")
    parser.add_argument("--regulations", default=None, help="Optional OCR-derived regulations JSON file")
    parser.add_argument("--domain-profile", default="building", help="Domain profile for classification/compliance (e.g., building, industrial)")
    parser.add_argument("--preconverted-dxf", default=None, help="Optional DXF path to reuse instead of re-running DWF conversion")
    parser.add_argument("--spatial-index-backend", choices=["auto", "grid", "rtree"], default=None, help="Force spatial index backend for reproducible runs")
    parser.add_argument("--normalize-workers", type=int, default=None, help="Force normalization worker count for reproducible runs")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    regulations = Path(args.regulations) if args.regulations else None
    result = process_dwf(
        Path(args.dwf),
        Path(args.output),
        regulation_rules_path=regulations,
        domain_profile=str(args.domain_profile or "building"),
        preconverted_dxf_path=Path(args.preconverted_dxf) if args.preconverted_dxf else None,
        spatial_index_backend=args.spatial_index_backend,
        normalize_workers=args.normalize_workers,
    )
    ok = result.get("conversion_status") == "completed" and not result.get("errors")

    print(f"Conversion status: {result.get('conversion_status')}")
    print(f"Normalized entities: {result.get('entity_counts', {}).get('normalized_entities', 0)}")
    print(f"CAD total entities: {result.get('entity_counts', {}).get('cad_total_entities', 0)}")
    print(f"Segmented pages: {result.get('entity_counts', {}).get('segmented_pages', 0)}")
    print(f"Layers detected: {len(result.get('layers_detected', []))}")
    print(f"Processing time (s): {result.get('processing_time_seconds')}")
    if result.get("errors"):
        print("Errors:")
        for err in result["errors"]:
            print(f"  - {err}")
    print(f"Report: {result.get('outputs', {}).get('processing_report')}")

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
