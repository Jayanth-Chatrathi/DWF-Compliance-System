"""DXF parser interfaces and ezdxf implementation."""

from __future__ import annotations

import logging
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol

import ezdxf

from .blocks import BlockCatalog, BlockDefinition
from .entities import NormalizedEntity, NormalizedEntityType
from .layers import LayerCatalog, LayerDefinition

LOGGER = logging.getLogger(__name__)


# DXF $INSUNITS header code -> (scale factor to millimeters, human-readable unit name).
# Millimeters is the canonical unit for this pipeline: all parsed geometry (points,
# radii, lengths) is scaled into this unit space at parse time so that downstream
# relation detection, spatial analysis, and compliance thresholds always compare
# like-for-like measurements regardless of the source drawing's original units.
# Code 0 ("Unitless") has no defined physical scale in the DXF spec; this pipeline
# assumes unitless drawings are already authored in millimeters (the common default
# for the architectural/building CAD workflows this system targets) and reports the
# resolved unit name as "UNITLESS_ASSUMED_MM" so the assumption is auditable rather
# than silently applied.
_INSUNITS_TO_MM: Dict[int, tuple[float, str]] = {
    0: (1.0, "UNITLESS_ASSUMED_MM"),
    1: (25.4, "INCHES"),
    2: (304.8, "FEET"),
    3: (1609344.0, "MILES"),
    4: (1.0, "MILLIMETERS"),
    5: (10.0, "CENTIMETERS"),
    6: (1000.0, "METERS"),
    7: (1000000.0, "KILOMETERS"),
    8: (0.0000254, "MICROINCHES"),
    9: (0.0254, "MILS"),
    10: (914.4, "YARDS"),
    13: (0.001, "MICROMETERS"),
    14: (100.0, "DECIMETERS"),
    15: (10000.0, "DECAMETERS"),
    16: (100000.0, "HECTOMETERS"),
}


def resolve_document_unit_scale(doc: "ezdxf.EzDxfDocument") -> "tuple[float, str, int]":
    """Resolve a DXF document's drawing units to a canonical millimeter scale.

    Reads the $INSUNITS header variable and returns (scale_to_mm, unit_name,
    insunits_code). All geometry parsed from the document should be multiplied
    by scale_to_mm so every parsed entity is expressed in the same physical
    unit, regardless of what unit the original drawing was authored in.
    """
    try:
        insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    except (TypeError, ValueError):
        insunits = 0
    scale, name = _INSUNITS_TO_MM.get(insunits, (1.0, f"UNKNOWN_CODE_{insunits}_ASSUMED_MM"))
    return scale, name, insunits


@dataclass
class DXFParseResult:
    """Normalized parser output independent of parser implementation."""

    source_path: Path
    layers: LayerCatalog = field(default_factory=LayerCatalog)
    entities: List[NormalizedEntity] = field(default_factory=list)
    blocks: BlockCatalog = field(default_factory=BlockCatalog)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    source_unit: str = "UNKNOWN"
    unit_scale_to_mm: float = 1.0
    insunits_code: int = 0


class DXFParser(Protocol):
    """Clean parser interface for any DXF backend."""

    def parse(self, dxf_path: Path) -> DXFParseResult:
        """Parse DXF file and return normalized entities."""


class EzdxfParser:
    """ezdxf-backed parser that normalizes DXF entities for CAD pipeline."""

    def __init__(
        self,
        write_semantic_output: bool = True,
        output_filename: str = "dxf_semantic.json",
        progress_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> None:
        self._write_semantic_output = write_semantic_output
        self._output_filename = output_filename
        self._progress_callback = progress_callback
        # Default to a 1:1 (millimeter) scale until parse()/set_unit_scale() resolves
        # the document's real $INSUNITS value. Callers that reuse a parser instance
        # without going through parse() (e.g. dxf/pages.py) must call
        # set_unit_scale() themselves so segmented-page output stays consistent
        # with the main dxf_semantic.json output.
        self._unit_scale = 1.0

    def set_unit_scale(self, scale: float) -> None:
        """Set the millimeter scale factor applied to all subsequently parsed geometry."""
        self._unit_scale = float(scale)

    def _emit(self, name: str, details: Optional[Dict[str, Any]] = None) -> None:
        if self._progress_callback is None:
            return
        self._progress_callback(name, details or {})

    def parse(self, dxf_path: Path) -> DXFParseResult:
        result = DXFParseResult(source_path=dxf_path)
        LOGGER.info("Parsing DXF file: %s", dxf_path)
        self._emit("DXF parse started", {"path": str(dxf_path)})

        try:
            doc = ezdxf.readfile(str(dxf_path))
        except Exception as exc:  # noqa: BLE001
            result.errors.append(f"Failed to read DXF: {exc}")
            self._emit("DXF read failed", {"error": str(exc)})
            return result

        unit_scale, unit_name, insunits_code = resolve_document_unit_scale(doc)
        self.set_unit_scale(unit_scale)
        result.source_unit = unit_name
        result.unit_scale_to_mm = unit_scale
        result.insunits_code = insunits_code
        self._emit(
            "Resolved drawing units",
            {"insunits_code": insunits_code, "unit": unit_name, "scale_to_mm": unit_scale},
        )
        if unit_name.startswith("UNITLESS") or unit_name.startswith("UNKNOWN_CODE"):
            result.warnings.append(
                f"DXF header did not specify a recognized unit (INSUNITS={insunits_code}); "
                f"assuming millimeters. Verify measurements/compliance results if the source "
                f"drawing uses different units."
            )

        self._emit("Extracting layers")
        result.layers = self._extract_layers(doc)
        self._emit("Layers extracted", {"count": len(result.layers.layers)})
        self._emit("Extracting blocks")
        result.blocks = self._extract_blocks(doc, result)
        self._emit("Blocks extracted", {"count": len(result.blocks.definitions)})
        self._emit("Extracting modelspace entities")
        model_entities = self._extract_entities(doc, result)
        result.entities.extend(model_entities)
        self._emit("Entities extracted", {"count": len(result.entities)})

        if self._write_semantic_output:
            output_path = dxf_path.parent / self._output_filename
            self.write_semantic_json(result, output_path)
            self._emit("Semantic JSON written", {"path": str(output_path)})

        self._emit("DXF parse completed", {"entity_count": len(result.entities)})

        return result

    def write_semantic_json(self, result: DXFParseResult, output_path: Path) -> None:
        """Write normalized semantic JSON output for downstream CAD pipeline."""
        payload = {
            "source_file": str(result.source_path),
            "entity_count": len(result.entities),
            "layer_count": len(result.layers.layers),
            "units": {
                "source_unit": result.source_unit,
                "scale_to_mm": result.unit_scale_to_mm,
                "insunits_code": result.insunits_code,
                "canonical_unit": "MILLIMETERS",
            },
            "layers": [
                {
                    "name": layer.name,
                    "color": layer.color,
                    "linetype": layer.linetype,
                    "lineweight": layer.lineweight,
                    "is_off": layer.is_off,
                    "is_frozen": layer.is_frozen,
                }
                for layer in result.layers.layers.values()
            ],
            "entities": [self._to_semantic_entity(e) for e in result.entities],
            "warnings": list(result.warnings),
            "errors": list(result.errors),
        }
        output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        LOGGER.info("DXF semantic output written to %s", output_path)

    def _extract_layers(self, doc: ezdxf.EzDxfDocument) -> LayerCatalog:
        catalog = LayerCatalog()
        for layer in doc.layers:
            catalog.add(
                LayerDefinition(
                    name=layer.dxf.name,
                    color=getattr(layer.dxf, "color", None),
                    linetype=getattr(layer.dxf, "linetype", None),
                    lineweight=getattr(layer.dxf, "lineweight", None),
                    is_off=bool(layer.is_off()),
                    is_frozen=bool(layer.is_frozen()),
                )
            )
        return catalog

    def _extract_blocks(self, doc: ezdxf.EzDxfDocument, result: DXFParseResult) -> BlockCatalog:
        catalog = BlockCatalog()
        for block in doc.blocks:
            name = block.name
            if name.startswith("*"):
                continue
            entities = []
            for e in block:
                normalized = self._normalize_entity(e, result, is_block_context=True)
                if normalized is not None:
                    entities.append(normalized)

            block_base = self._point_xyz(getattr(block.block.dxf, "base_point", (0.0, 0.0, 0.0)))

            block_def = BlockDefinition(name=name, base_point=block_base, entities=entities)
            catalog.add(block_def)

            # Also expose BLOCK object itself as normalized entity for semantic output.
            result.entities.append(
                NormalizedEntity(
                    entity_id=f"BLOCK:{name}",
                    entity_type=NormalizedEntityType.BLOCK,
                    layer="0",
                    geometry={
                        "base_point": block_base,
                    },
                    properties={
                        "name": name,
                        "entity_count": len(entities),
                        "object_id": f"BLOCK:{name}",
                    },
                    source={"format": "DXF", "handle": getattr(block.block.dxf, "handle", None)},
                    source_handle=getattr(block.block.dxf, "handle", None),
                    evidence=["block_definition"],
                )
            )

        return catalog

    def _extract_entities(self, doc: ezdxf.EzDxfDocument, result: DXFParseResult) -> List[NormalizedEntity]:
        entities: List[NormalizedEntity] = []
        msp = doc.modelspace()
        for e in msp:
            normalized = self._normalize_entity(e, result)
            if normalized is not None:
                entities.append(normalized)
            if e.dxftype() == "INSERT":
                entities.extend(self._expand_insert_entities(e, result))
        return entities

    def _normalize_entity(
        self,
        entity: Any,
        result: DXFParseResult,
        is_block_context: bool = False,
    ) -> Optional[NormalizedEntity]:
        etype = entity.dxftype()
        handle = getattr(entity.dxf, "handle", None)
        layer = getattr(entity.dxf, "layer", "0")

        common_props: Dict[str, Any] = {
            "color": getattr(entity.dxf, "color", None),
            "linetype": getattr(entity.dxf, "linetype", None),
            "lineweight": getattr(entity.dxf, "lineweight", None),
            "handle": handle,
            "object_id": handle,
            "in_block_context": is_block_context,
        }

        if etype == "LINE":
            geometry = {
                "start": self._point_xyz(entity.dxf.start),
                "end": self._point_xyz(entity.dxf.end),
            }
            return self._mk_entity(handle, NormalizedEntityType.LINE, layer, geometry, common_props)

        if etype == "LWPOLYLINE":
            # "xyb" also returns the per-vertex bulge value (arc segment from this
            # vertex to the next). Dropping bulge silently flattens arc segments
            # into straight lines, corrupting perimeter/area/bounding-box for any
            # curved wall or boundary - see geometry/normalizer.py for how bulges
            # are consumed to reconstruct true arc geometry.
            scale = self._unit_scale
            raw_points = list(entity.get_points("xyb"))
            points = [[float(p[0]) * scale, float(p[1]) * scale] for p in raw_points]
            bulges = [float(p[2]) for p in raw_points]
            geometry = {
                "points": points,
                "bulges": bulges,
                "closed": bool(entity.closed),
            }
            return self._mk_entity(handle, NormalizedEntityType.LWPOLYLINE, layer, geometry, common_props)

        if etype == "POLYLINE":
            points = [self._point_xyz(v.dxf.location) for v in entity.vertices]
            bulges = [float(getattr(v.dxf, "bulge", 0.0)) for v in entity.vertices]
            geometry = {
                "points": points,
                "bulges": bulges,
                "closed": bool(entity.is_closed),
                "is_3d": bool(entity.is_3d_polyline),
            }
            return self._mk_entity(handle, NormalizedEntityType.POLYLINE, layer, geometry, common_props)

        if etype == "ARC":
            geometry = {
                "center": self._point_xyz(entity.dxf.center),
                "radius": float(entity.dxf.radius) * self._unit_scale,
                "start_angle": float(entity.dxf.start_angle),
                "end_angle": float(entity.dxf.end_angle),
            }
            return self._mk_entity(handle, NormalizedEntityType.ARC, layer, geometry, common_props)

        if etype == "ELLIPSE":
            geometry = {
                "center": self._point_xyz(entity.dxf.center),
                "major_axis": self._point_xyz(entity.dxf.major_axis),
                "ratio": float(getattr(entity.dxf, "ratio", 1.0)),
                "start_param": float(getattr(entity.dxf, "start_param", 0.0)),
                "end_param": float(getattr(entity.dxf, "end_param", 2 * math.pi)),
            }
            return self._mk_entity(handle, NormalizedEntityType.ELLIPSE, layer, geometry, common_props)

        if etype == "CIRCLE":
            geometry = {
                "center": self._point_xyz(entity.dxf.center),
                "radius": float(entity.dxf.radius) * self._unit_scale,
            }
            return self._mk_entity(handle, NormalizedEntityType.CIRCLE, layer, geometry, common_props)

        if etype == "SPLINE":
            fit_pts = [self._point_xyz(p) for p in entity.fit_points]
            ctrl_pts = [self._point_xyz(p) for p in entity.control_points]
            geometry = {
                "degree": int(getattr(entity.dxf, "degree", 3)),
                "fit_points": fit_pts,
                "control_points": ctrl_pts,
                "closed": bool(entity.closed),
            }
            return self._mk_entity(handle, NormalizedEntityType.SPLINE, layer, geometry, common_props)

        if etype == "TEXT":
            geometry = {
                "insert": self._point_xyz(entity.dxf.insert),
                "rotation": float(getattr(entity.dxf, "rotation", 0.0)),
                "height": float(getattr(entity.dxf, "height", 0.0)) * self._unit_scale,
            }
            return self._mk_entity(
                handle,
                NormalizedEntityType.TEXT,
                layer,
                geometry,
                common_props,
                text_content=str(getattr(entity.dxf, "text", "")),
            )

        if etype == "MTEXT":
            geometry = {
                "insert": self._point_xyz(entity.dxf.insert),
                "char_height": float(getattr(entity.dxf, "char_height", 0.0)) * self._unit_scale,
                "rotation": float(getattr(entity.dxf, "rotation", 0.0)),
            }
            return self._mk_entity(
                handle,
                NormalizedEntityType.MTEXT,
                layer,
                geometry,
                common_props,
                text_content=str(getattr(entity, "text", "")),
            )

        if etype == "DIMENSION":
            reference_points = [
                self._point_xyz(getattr(entity.dxf, name))
                for name in ("defpoint2", "defpoint3", "defpoint4", "defpoint5")
                if getattr(entity.dxf, name, None) is not None
            ]
            geometry = {
                "defpoint": self._point_xyz(getattr(entity.dxf, "defpoint", (0.0, 0.0, 0.0))),
                "text_midpoint": self._point_xyz(getattr(entity.dxf, "text_midpoint", (0.0, 0.0, 0.0))),
                "angle": float(getattr(entity.dxf, "angle", 0.0)),
                "reference_points": reference_points,
            }
            common_props["dimension_type"] = int(getattr(entity.dxf, "dimtype", 0))
            try:
                measurement = entity.get_measurement()
            except (AttributeError, TypeError, ValueError):
                measurement = None
            if isinstance(measurement, (int, float)) and not isinstance(measurement, bool):
                common_props["measurement"] = float(measurement)
            return self._mk_entity(handle, NormalizedEntityType.DIMENSION, layer, geometry, common_props)

        if etype == "INSERT":
            geometry = {
                "insert": self._point_xyz(entity.dxf.insert),
                "rotation": float(getattr(entity.dxf, "rotation", 0.0)),
                "scale": [
                    float(getattr(entity.dxf, "xscale", 1.0)),
                    float(getattr(entity.dxf, "yscale", 1.0)),
                    float(getattr(entity.dxf, "zscale", 1.0)),
                ],
            }
            common_props["block_name"] = getattr(entity.dxf, "name", "")
            return self._mk_entity(handle, NormalizedEntityType.INSERT, layer, geometry, common_props)

        if etype == "HATCH":
            path_count = len(list(entity.paths))
            geometry = {"path_count": path_count}
            common_props["pattern_name"] = getattr(entity.dxf, "pattern_name", "")
            return self._mk_entity(handle, NormalizedEntityType.HATCH, layer, geometry, common_props)

        if etype == "LEADER":
            points = [self._point_xyz(p) for p in getattr(entity, "vertices", [])]
            geometry = {"points": points}
            return self._mk_entity(handle, NormalizedEntityType.LEADER, layer, geometry, common_props)

        if etype == "MLEADER":
            geometry = {
                "insert": self._point_xyz(getattr(entity.dxf, "insert", (0.0, 0.0, 0.0))),
            }
            return self._mk_entity(handle, NormalizedEntityType.MLEADER, layer, geometry, common_props)

        if etype in {"SOLID", "TRACE"}:
            points = [
                self._point_xyz(getattr(entity.dxf, "vtx0", (0.0, 0.0, 0.0))),
                self._point_xyz(getattr(entity.dxf, "vtx1", (0.0, 0.0, 0.0))),
                self._point_xyz(getattr(entity.dxf, "vtx2", (0.0, 0.0, 0.0))),
                self._point_xyz(getattr(entity.dxf, "vtx3", (0.0, 0.0, 0.0))),
            ]
            geometry = {"points": points}
            entity_type = NormalizedEntityType.SOLID if etype == "SOLID" else NormalizedEntityType.TRACE
            return self._mk_entity(handle, entity_type, layer, geometry, common_props)

        if etype == "IMAGE":
            geometry: Dict[str, Any] = {}
            common_props["category"] = "NON_GEOMETRIC"
            common_props["ignored"] = True
            return self._mk_entity(handle, NormalizedEntityType.IMAGE, layer, geometry, common_props)

        # Unsupported types are ignored but logged as warnings.
        result.warnings.append(f"Unsupported DXF entity type: {etype}")
        return None

    def _expand_insert_entities(self, insert_entity: Any, result: DXFParseResult) -> List[NormalizedEntity]:
        block_name = str(getattr(insert_entity.dxf, "name", ""))
        if not block_name:
            return []
        block_def = result.blocks.get(block_name)
        if block_def is None:
            result.warnings.append(f"INSERT references missing block definition: {block_name}")
            return []

        insert_handle = getattr(insert_entity.dxf, "handle", None)
        layer = getattr(insert_entity.dxf, "layer", "0")
        insert_point = self._point_xyz(getattr(insert_entity.dxf, "insert", (0.0, 0.0, 0.0)))
        rotation = float(getattr(insert_entity.dxf, "rotation", 0.0))
        scale = [
            float(getattr(insert_entity.dxf, "xscale", 1.0)),
            float(getattr(insert_entity.dxf, "yscale", 1.0)),
            float(getattr(insert_entity.dxf, "zscale", 1.0)),
        ]
        return self._expand_block_definition(
            block_def,
            result,
            insert_handle=insert_handle,
            target_layer=layer,
            tx=insert_point[0],
            ty=insert_point[1],
            tz=insert_point[2],
            rotation_deg=rotation,
            sx=scale[0],
            sy=scale[1],
            sz=scale[2],
            depth=0,
        )

    def _expand_block_definition(
        self,
        block_def: BlockDefinition,
        result: DXFParseResult,
        insert_handle: Optional[str],
        target_layer: str,
        tx: float,
        ty: float,
        tz: float,
        rotation_deg: float,
        sx: float,
        sy: float,
        sz: float,
        depth: int,
    ) -> List[NormalizedEntity]:
        if depth > 5:
            result.warnings.append(f"Max block expansion depth reached for block: {block_def.name}")
            return []

        expanded: List[NormalizedEntity] = []
        base = block_def.base_point

        for idx, block_entity in enumerate(block_def.entities):
            transformed_geometry = self._transform_geometry(
                block_entity.geometry,
                tx=tx,
                ty=ty,
                tz=tz,
                rotation_deg=rotation_deg,
                sx=sx,
                sy=sy,
                sz=sz,
                base_point=base,
            )

            props = dict(block_entity.properties)
            props.update(
                {
                    "expanded_from_block": block_def.name,
                    "insert_handle": insert_handle,
                    "insert_location": [tx, ty, tz],
                    "insert_rotation": rotation_deg,
                    "insert_scale": [sx, sy, sz],
                    "provenance": {
                        "block_name": block_def.name,
                        "insert_handle": insert_handle,
                        "block_entity_id": block_entity.entity_id,
                    },
                }
            )

            expanded_entity = NormalizedEntity(
                entity_id=f"EXP:{insert_handle or block_def.name}:{idx}:{block_entity.entity_id}",
                entity_type=block_entity.entity_type,
                layer=target_layer or block_entity.layer,
                geometry=transformed_geometry,
                properties=props,
                source={
                    "format": "DXF",
                    "handle": block_entity.source_handle,
                    "insert_handle": insert_handle,
                    "block": block_def.name,
                },
                text_content=block_entity.text_content,
                source_handle=block_entity.source_handle,
                evidence=list(block_entity.evidence) + ["expanded_from_insert"],
            )
            expanded.append(expanded_entity)

            if block_entity.entity_type == NormalizedEntityType.INSERT:
                nested_name = str(block_entity.properties.get("block_name", ""))
                nested_def = result.blocks.get(nested_name)
                if nested_def is None:
                    continue
                nested_insert = transformed_geometry.get("insert", [tx, ty, tz])
                nested_rotation = float(transformed_geometry.get("rotation", 0.0))
                nested_scale = transformed_geometry.get("scale", [1.0, 1.0, 1.0])
                expanded.extend(
                    self._expand_block_definition(
                        nested_def,
                        result,
                        insert_handle=insert_handle,
                        target_layer=target_layer,
                        tx=float(nested_insert[0]),
                        ty=float(nested_insert[1]),
                        tz=float(nested_insert[2] if len(nested_insert) > 2 else 0.0),
                        rotation_deg=nested_rotation,
                        sx=float(nested_scale[0]),
                        sy=float(nested_scale[1]),
                        sz=float(nested_scale[2] if len(nested_scale) > 2 else 1.0),
                        depth=depth + 1,
                    )
                )

        return expanded

    def _transform_geometry(
        self,
        geometry: Dict[str, Any],
        tx: float,
        ty: float,
        tz: float,
        rotation_deg: float,
        sx: float,
        sy: float,
        sz: float,
        base_point: List[float],
    ) -> Dict[str, Any]:
        out: Dict[str, Any] = dict(geometry)
        keys_point = ["start", "end", "center", "insert", "position", "defpoint", "text_midpoint"]
        keys_points = ["points", "fit_points", "control_points"]

        for key in keys_point:
            if key in out and isinstance(out[key], list):
                out[key] = self._transform_point(out[key], tx, ty, tz, rotation_deg, sx, sy, sz, base_point)

        for key in keys_points:
            if key in out and isinstance(out[key], list):
                out[key] = [
                    self._transform_point(p, tx, ty, tz, rotation_deg, sx, sy, sz, base_point)
                    for p in out[key]
                    if isinstance(p, list)
                ]

        if "major_axis" in out and isinstance(out["major_axis"], list):
            out["major_axis"] = self._transform_vector(out["major_axis"], rotation_deg, sx, sy, sz)

        if "radius" in out:
            out["radius"] = float(out["radius"]) * ((abs(sx) + abs(sy)) / 2.0)

        if "scale" in out and isinstance(out["scale"], list):
            s = out["scale"] + [1.0, 1.0, 1.0]
            out["scale"] = [float(s[0]) * sx, float(s[1]) * sy, float(s[2]) * sz]

        if "rotation" in out:
            out["rotation"] = float(out["rotation"]) + rotation_deg

        return out

    @staticmethod
    def _transform_vector(vector: List[float], rotation_deg: float, sx: float, sy: float, sz: float) -> List[float]:
        values = vector + [0.0, 0.0, 0.0]
        x = float(values[0]) * sx
        y = float(values[1]) * sy
        z = float(values[2]) * sz
        theta = math.radians(rotation_deg)
        xr = x * math.cos(theta) - y * math.sin(theta)
        yr = x * math.sin(theta) + y * math.cos(theta)
        return [round(xr, 6), round(yr, 6), round(z, 6)]

    @staticmethod
    def _transform_point(
        point: List[float],
        tx: float,
        ty: float,
        tz: float,
        rotation_deg: float,
        sx: float,
        sy: float,
        sz: float,
        base_point: List[float],
    ) -> List[float]:
        p = point + [0.0, 0.0, 0.0]
        b = base_point + [0.0, 0.0, 0.0]
        x = (float(p[0]) - float(b[0])) * sx
        y = (float(p[1]) - float(b[1])) * sy
        z = (float(p[2]) - float(b[2])) * sz
        theta = math.radians(rotation_deg)
        xr = x * math.cos(theta) - y * math.sin(theta)
        yr = x * math.sin(theta) + y * math.cos(theta)
        return [round(xr + tx, 6), round(yr + ty, 6), round(z + tz, 6)]

    def _mk_entity(
        self,
        handle: Optional[str],
        entity_type: NormalizedEntityType,
        layer: str,
        geometry: Dict[str, Any],
        properties: Dict[str, Any],
        text_content: Optional[str] = None,
    ) -> NormalizedEntity:
        entity_id = handle or f"{entity_type.value}:{layer}:{id(geometry)}"
        return NormalizedEntity(
            entity_id=str(entity_id),
            entity_type=entity_type,
            layer=layer,
            geometry=geometry,
            properties=properties,
            source={"format": "DXF", "handle": handle},
            text_content=text_content,
            source_handle=handle,
            evidence=["ezdxf_normalized"],
        )

    def _point_xyz(self, point: Any) -> List[float]:
        """Convert an ezdxf point/vector to a plain [x, y, z] list, applying the
        resolved document unit scale (see resolve_document_unit_scale) so every
        coordinate is expressed in the canonical millimeter unit space."""
        scale = self._unit_scale
        if hasattr(point, "x") and hasattr(point, "y"):
            z = getattr(point, "z", 0.0)
            return [float(point.x) * scale, float(point.y) * scale, float(z) * scale]
        if isinstance(point, (tuple, list)):
            values = list(point) + [0.0, 0.0, 0.0]
            return [float(values[0]) * scale, float(values[1]) * scale, float(values[2]) * scale]
        return [0.0, 0.0, 0.0]

    @staticmethod
    def _to_semantic_entity(entity: NormalizedEntity) -> Dict[str, Any]:
        payload = {
            "entity_id": entity.entity_id,
            "type": entity.entity_type.value,
            "layer": entity.layer,
            "geometry": dict(entity.geometry),
            "properties": dict(entity.properties),
            "source": dict(entity.source),
            "text_content": entity.text_content,
        }
        if entity.entity_type == NormalizedEntityType.IMAGE:
            payload["category"] = entity.properties.get("category", "NON_GEOMETRIC")
            payload["ignored"] = bool(entity.properties.get("ignored", True))
        return payload


# Backward-compatible export name from architecture scaffolding phase.
EzdxfParserStub = EzdxfParser
