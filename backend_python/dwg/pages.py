"""Page/layout segmentation for DWG entities already parsed by dwg.parser.AsposeDwgParser.

Unlike dxf/pages.py, this does not re-read the source file: every NormalizedEntity produced by
AsposeDwgParser already carries a "source_page" property (from Aspose's per-entity
layout_tab_name - see dwg/parser.py's module docstring), so segmentation here is just a grouping
of already-parsed entities. This also sidesteps the paper-space/block-sheet-regex/spatial-
clustering fallback chain dxf/pages.py needs, since that chain exists to work around ezdxf's
heavier layout API - Aspose's per-entity tag makes it unnecessary.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Sequence

from dxf.entities import NormalizedEntity
from dxf.geometry import Bounds2D
from dxf.pages import DXFPageSegmentationResult, SegmentedPage
from dxf.parser import DXFParseResult


def segment_dwg_pages(
    parsed: DXFParseResult,
    output_dir: Path = Path("output/pages"),
) -> DXFPageSegmentationResult:
    result = DXFPageSegmentationResult(source_path=parsed.source_path)

    groups: "Dict[str, List[NormalizedEntity]]" = defaultdict(list)
    for entity in parsed.entities:
        page_name = str(entity.properties.get("source_page") or "Model")
        groups[page_name].append(entity)

    # Deterministic ordering: "Model" first (if present), then remaining layouts sorted by name.
    ordered_names = sorted(groups.keys(), key=lambda n: (n != "Model", n))

    pages: List[SegmentedPage] = []
    output_dir.mkdir(parents=True, exist_ok=True)
    for idx, page_name in enumerate(ordered_names, start=1):
        page = _make_page(page_name, groups[page_name], page_index=idx)
        pages.append(page)
        page_path = output_dir / f"page_{idx:03d}.json"
        page_path.write_text(json.dumps(page.to_dict(), indent=2), encoding="utf-8")

    result.pages = pages
    result.warnings.extend(parsed.warnings)
    return result


def _make_page(page_name: str, entities: Sequence[NormalizedEntity], page_index: int) -> SegmentedPage:
    serialized = [_serialize_entity(e, source_page=page_name) for e in entities]
    layers = sorted({e["original_layer"] for e in serialized if e.get("original_layer")})
    counts = dict(Counter(e["type"] for e in serialized))
    refs = sorted({e["dxf_handle"] for e in serialized if e.get("dxf_handle")})

    bboxes = [b for b in (_entity_bounds(e) for e in entities) if b is not None]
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
        page_name=None if page_name == "Model" else page_name,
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


def _entity_bounds(entity: NormalizedEntity) -> "Bounds2D | None":
    geo = entity.geometry or {}
    points: List[tuple] = []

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


def _merge_bounds(bounds: Sequence[Bounds2D]) -> "Bounds2D | None":
    valid = [b for b in bounds if b is not None]
    if not valid:
        return None
    return Bounds2D(
        min_x=min(b.min_x for b in valid),
        min_y=min(b.min_y for b in valid),
        max_x=max(b.max_x for b in valid),
        max_y=max(b.max_y for b in valid),
    )
