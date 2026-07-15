"""DXF document segmentation into per-page JSON files.

Segmentation priority:
1. Paper-space layouts
2. Block-based sheets (INSERT references with sheet-like names)
3. Spatial clustering fallback in model-space
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import ezdxf

from .entities import NormalizedEntity, NormalizedEntityType
from .geometry import Bounds2D
from .parser import DXFParseResult, EzdxfParser, resolve_document_unit_scale

_SHEET_BLOCK_RE = re.compile(r"(sheet|title|border|layout|frame)", re.IGNORECASE)


@dataclass
class SegmentedPage:
    page_id: str
    page_name: Optional[str]
    bounding_box: Optional[Dict[str, float]]
    layers: List[str]
    entities: List[Dict[str, Any]]
    entity_counts: Dict[str, int]
    source_references: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "page_id": self.page_id,
            "page_name": self.page_name,
            "bounding_box": self.bounding_box,
            "layers": self.layers,
            "entities": self.entities,
            "entity_counts": self.entity_counts,
            "source_references": self.source_references,
        }


@dataclass
class DXFPageSegmentationResult:
    source_path: Path
    pages: List[SegmentedPage] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def segment_dxf_pages(
    dxf_path: Path,
    output_dir: Path = Path("output/pages"),
    cluster_distance: float = 5000.0,
) -> DXFPageSegmentationResult:
    parser = EzdxfParser(write_semantic_output=False)
    result = DXFPageSegmentationResult(source_path=dxf_path)

    try:
        doc = ezdxf.readfile(str(dxf_path))
    except Exception as exc:  # noqa: BLE001
        result.warnings.append(f"Failed to read DXF: {exc}")
        return result

    # Segmentation builds entities via the same parser's protected helpers
    # (_extract_layers/_extract_blocks/_normalize_entity) without going through
    # EzdxfParser.parse(), so the document's unit scale must be resolved and
    # applied here too - otherwise segmented-page output would be in raw DXF
    # units while dxf_semantic.json (written by the main parse() call) would be
    # in canonical millimeters, silently disagreeing with each other.
    unit_scale, _unit_name, _insunits_code = resolve_document_unit_scale(doc)
    parser.set_unit_scale(unit_scale)

    parse_result = DXFParseResult(source_path=dxf_path)
    parse_result.layers = parser._extract_layers(doc)  # pylint: disable=protected-access
    parse_result.blocks = parser._extract_blocks(doc, parse_result)  # pylint: disable=protected-access

    pages: List[SegmentedPage] = []

    # 1) Paper-space layouts.
    for layout in doc.layouts:
        if layout.name.lower() == "model":
            continue
        entities = _normalize_layout_entities(layout, parser, parse_result, source_page=layout.name)
        if not entities:
            continue
        pages.append(_make_page(page_name=layout.name, entities=entities, page_index=len(pages) + 1))

    # 2) Block-based sheets (only if no paper-space pages with entities).
    if not pages:
        pages.extend(_segment_block_based_sheets(doc, parser, parse_result))

    # 3) Spatial clustering fallback.
    if not pages:
        model_entities = _normalize_layout_entities(doc.modelspace(), parser, parse_result, source_page="Model")
        clusters = _cluster_entities(model_entities, cluster_distance=cluster_distance)
        for cluster in clusters:
            pages.append(_make_page(page_name=None, entities=cluster, page_index=len(pages) + 1))

    output_dir.mkdir(parents=True, exist_ok=True)
    for idx, page in enumerate(pages, start=1):
        page.page_id = f"page_{idx:03d}"
        page_path = output_dir / f"page_{idx:03d}.json"
        page_path.write_text(json.dumps(page.to_dict(), indent=2), encoding="utf-8")

    result.pages = pages
    result.warnings.extend(parse_result.warnings)
    return result


def _segment_block_based_sheets(
    doc: ezdxf.EzDxfDocument,
    parser: EzdxfParser,
    parse_result: DXFParseResult,
) -> List[SegmentedPage]:
    msp = doc.modelspace()
    model_entities = _normalize_layout_entities(msp, parser, parse_result, source_page="Model")

    sheet_inserts = []
    for raw_entity in msp:
        if raw_entity.dxftype() != "INSERT":
            continue
        block_name = str(getattr(raw_entity.dxf, "name", ""))
        if _SHEET_BLOCK_RE.search(block_name):
            sheet_inserts.append(raw_entity)

    pages: List[SegmentedPage] = []
    for insert in sheet_inserts:
        expanded = parser._expand_insert_entities(insert, parse_result)  # pylint: disable=protected-access
        if not expanded:
            continue

        bbox = _merge_bounds([_entity_bounds(e) for e in expanded if _entity_bounds(e) is not None])
        if bbox is None:
            continue

        members = []
        for entity in model_entities:
            eb = _entity_bounds(entity)
            if eb is None:
                continue
            cx = (eb.min_x + eb.max_x) / 2.0
            cy = (eb.min_y + eb.max_y) / 2.0
            if bbox.min_x <= cx <= bbox.max_x and bbox.min_y <= cy <= bbox.max_y:
                members.append(entity)

        if not members:
            members = expanded

        page_name = f"Block Sheet: {getattr(insert.dxf, 'name', '')}"
        pages.append(_make_page(page_name=page_name, entities=members, page_index=len(pages) + 1))

    return pages


def _normalize_layout_entities(
    layout: Any,
    parser: EzdxfParser,
    parse_result: DXFParseResult,
    source_page: str,
) -> List[NormalizedEntity]:
    entities: List[NormalizedEntity] = []
    for raw_entity in layout:
        normalized = parser._normalize_entity(raw_entity, parse_result, is_block_context=False)  # pylint: disable=protected-access
        if normalized is not None:
            entities.append(_with_source_page(normalized, source_page))
        if raw_entity.dxftype() == "INSERT":
            expanded = parser._expand_insert_entities(raw_entity, parse_result)  # pylint: disable=protected-access
            entities.extend(_with_source_page(e, source_page) for e in expanded)
    return entities


def _with_source_page(entity: NormalizedEntity, source_page: str) -> NormalizedEntity:
    props = dict(entity.properties)
    props["source_page"] = source_page
    return NormalizedEntity(
        entity_id=entity.entity_id,
        entity_type=entity.entity_type,
        layer=entity.layer,
        geometry=dict(entity.geometry),
        properties=props,
        source=dict(entity.source),
        text_content=entity.text_content,
        source_handle=entity.source_handle,
        evidence=list(entity.evidence),
    )


def _make_page(page_name: Optional[str], entities: Sequence[NormalizedEntity], page_index: int) -> SegmentedPage:
    serialized = [_serialize_entity(e, source_page=e.properties.get("source_page", page_name or "Model")) for e in entities]
    layers = sorted({e["original_layer"] for e in serialized if e.get("original_layer")})
    counts = dict(Counter(e["type"] for e in serialized))
    refs = sorted({e["dxf_handle"] for e in serialized if e.get("dxf_handle")})

    bboxes = []
    for ent in entities:
        eb = _entity_bounds(ent)
        if eb is not None:
            bboxes.append(eb)
    merged = _merge_bounds(bboxes)
    bbox_dict = None
    if merged is not None:
        bbox_dict = {
            "min_x": round(merged.min_x, 6),
            "min_y": round(merged.min_y, 6),
            "max_x": round(merged.max_x, 6),
            "max_y": round(merged.max_y, 6),
        }

    return SegmentedPage(
        page_id=f"page_{page_index:03d}",
        page_name=page_name,
        bounding_box=bbox_dict,
        layers=layers,
        entities=serialized,
        entity_counts=counts,
        source_references=refs,
    )


def _serialize_entity(entity: NormalizedEntity, source_page: str) -> Dict[str, Any]:
    handle = entity.source_handle or entity.source.get("handle") or entity.properties.get("handle")
    return {
        "entity_id": entity.entity_id,
        "type": entity.entity_type.value,
        "geometry": dict(entity.geometry),
        "text_content": entity.text_content,
        "properties": dict(entity.properties),
        "source": dict(entity.source),
        "dxf_handle": handle,
        "original_layer": entity.layer,
        "original_entity_type": entity.entity_type.value,
        "source_page": source_page,
    }


def _cluster_entities(entities: Sequence[NormalizedEntity], cluster_distance: float) -> List[List[NormalizedEntity]]:
    clusters: List[List[NormalizedEntity]] = []
    centroids: List[Tuple[float, float]] = []

    for entity in entities:
        center = _entity_center(entity)
        if center is None:
            if not clusters:
                clusters.append([entity])
                centroids.append((0.0, 0.0))
            else:
                clusters[-1].append(entity)
            continue

        assigned = False
        for idx, centroid in enumerate(centroids):
            if _distance(center, centroid) <= cluster_distance:
                clusters[idx].append(entity)
                cx = sum((_entity_center(e) or (0.0, 0.0))[0] for e in clusters[idx]) / max(len(clusters[idx]), 1)
                cy = sum((_entity_center(e) or (0.0, 0.0))[1] for e in clusters[idx]) / max(len(clusters[idx]), 1)
                centroids[idx] = (cx, cy)
                assigned = True
                break
        if not assigned:
            clusters.append([entity])
            centroids.append(center)

    return clusters


def _distance(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _entity_center(entity: NormalizedEntity) -> Optional[Tuple[float, float]]:
    bounds = _entity_bounds(entity)
    if bounds is None:
        return None
    return ((bounds.min_x + bounds.max_x) / 2.0, (bounds.min_y + bounds.max_y) / 2.0)


def _entity_bounds(entity: NormalizedEntity) -> Optional[Bounds2D]:
    geo = entity.geometry or {}
    points: List[Tuple[float, float]] = []

    def add_point(pt: Any) -> None:
        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
            points.append((float(pt[0]), float(pt[1])))

    for key in ["start", "end", "center", "insert", "position", "defpoint", "text_midpoint"]:
        if key in geo:
            add_point(geo[key])

    for key in ["points", "fit_points", "control_points"]:
        if key in geo and isinstance(geo[key], list):
            for pt in geo[key]:
                add_point(pt)

    if "major_axis" in geo and "center" in geo:
        center = geo.get("center")
        major = geo.get("major_axis")
        if isinstance(center, (list, tuple)) and isinstance(major, (list, tuple)) and len(center) >= 2 and len(major) >= 2:
            cx, cy = float(center[0]), float(center[1])
            mx, my = float(major[0]), float(major[1])
            points.extend([(cx + mx, cy + my), (cx - mx, cy - my)])

    if "radius" in geo and "center" in geo:
        center = geo.get("center")
        if isinstance(center, (list, tuple)) and len(center) >= 2:
            cx, cy = float(center[0]), float(center[1])
            r = float(geo.get("radius", 0.0))
            points.extend([(cx - r, cy - r), (cx + r, cy + r)])

    if not points:
        return None

    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return Bounds2D(min_x=min(xs), min_y=min(ys), max_x=max(xs), max_y=max(ys))


def _merge_bounds(bounds: Sequence[Optional[Bounds2D]]) -> Optional[Bounds2D]:
    valid = [b for b in bounds if b is not None]
    if not valid:
        return None
    return Bounds2D(
        min_x=min(b.min_x for b in valid),
        min_y=min(b.min_y for b in valid),
        max_x=max(b.max_x for b in valid),
        max_y=max(b.max_y for b in valid),
    )
