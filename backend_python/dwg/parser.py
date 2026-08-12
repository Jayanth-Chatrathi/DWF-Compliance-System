"""DWG parser backed by Aspose.CAD for Python (local, in-process, no CloudConvert/DXF step).

Replaces the CloudConvert -> DXF -> ezdxf path in dxf/parser.py for DWG-only input. Produces the
same DXFParseResult / NormalizedEntity contract as dxf.parser.EzdxfParser so everything downstream
(cad/, geometry/, spatial/, knowledge/, compliance/) is unchanged.

Every property name and object-model detail referenced below was confirmed by live introspection
against aspose-cad==26.6 in this repo's .venv (docs.aspose.com/reference.aspose.com pages were
unreliable to scrape directly - some 504'd, and none mentioned the .NET-casting requirement).
Key findings from that verification pass, since they're not obvious from the docs:

- aspose.cad.Image.load() returns a base `Image`; entities/layers/block_entities/header are only
  visible after `aspose.pycore.cast(CadImage, image)`.
- Individual entities likewise come back as the base `CadEntityBase`; must cast() to the concrete
  subtype. The Python-side `type_name` is an opaque int (a `CadObjectTypeName` value), not a class
  name - the reliable discriminator is `str(entity.get_type()).rsplit(".", 1)[-1]` (the .NET
  runtime type name).
- `CadImage.unit_type` is NOT a reliable equivalent of DXF's $INSUNITS: it's a flags bitmask that
  did not correspond 1:1 to $INSUNITS in testing (e.g. round-tripping the same geometry through
  DXF fixtures with $INSUNITS=4 (mm) vs $INSUNITS=1 (inches) produced different unit_type bitmasks
  - METER|CENTIMETER vs METER|FOOT - neither of which is "millimeters" or "inches"), and
  `CadImage.header` does not expose $INSUNITS in the Python API surface at all (its
  `CadHeader.summary_info` was None in every test load). Unlike
  dxf.parser.resolve_document_unit_scale(), there is currently no verified way to resolve the
  source drawing's real unit here. All geometry is therefore emitted as raw DWG units with an
  explicit assumption + warning (see _UNIT_ASSUMPTION_WARNING) rather than a silent guess -
  revisit if Aspose exposes a header-variable API in a future release.
- Coordinates are NOT rescaled by Aspose based on drawing units (verified: identical line-endpoint
  values were returned regardless of $INSUNITS), consistent with the above.
- Per-entity `layout_tab_name` (present on every `CadEntityBase`) is None for model-space entities
  and set to the layout name for paper-space entities - this is what dwg/pages.py uses to segment
  pages, instead of the paper-space/block-sheet/spatial-clustering fallback chain dxf/pages.py
  needs (that chain exists because ezdxf's layout API is heavier to work with for this purpose;
  Aspose's per-entity tag makes it unnecessary here).
"""

from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set

from dxf.blocks import BlockCatalog, BlockDefinition
from envvars import getenv
from dxf.entities import NormalizedEntity, NormalizedEntityType
from dxf.layers import LayerCatalog, LayerDefinition
from dxf.parser import DXFParseResult, EzdxfParser

LOGGER = logging.getLogger(__name__)

_UNIT_ASSUMPTION_WARNING = (
    "DWG source units could not be resolved via Aspose.CAD's Python API (no reliable $INSUNITS "
    "equivalent is exposed - see dwg/parser.py module docstring); assuming the drawing is already "
    "authored in millimeters. Verify measurements/compliance results if the source drawing uses "
    "different units."
)

_MAX_BLOCK_EXPANSION_DEPTH = 5

# Aspose.CAD gives no reliable way to read a DWG's real $INSUNITS-equivalent (see module
# docstring), so geometry is emitted assuming millimeters by default. When that assumption is
# visibly wrong for a given file (e.g. relation/candidate density blows up because distance
# thresholds like nearby_distance are being compared against coordinates actually authored in a
# much larger unit), DWG_ASSUMED_UNIT lets a caller state the real unit so coordinates get
# scaled to millimeters on load - a one-line, reversible override rather than guessing at
# unrelated thresholds (nearby_distance, compliance rule widths, ...) to compensate indirectly.
_UNIT_NAME_ENV_VAR = "DWG_ASSUMED_UNIT"
_UNIT_NAME_TO_MM_SCALE = {
    "mm": 1.0,
    "millimeters": 1.0,
    "cm": 10.0,
    "centimeters": 10.0,
    "m": 1000.0,
    "meters": 1000.0,
    "in": 25.4,
    "inches": 25.4,
    "ft": 304.8,
    "feet": 304.8,
}

# Geometry dict keys that hold a single [x, y, z] point.
_LENGTH_POINT_KEYS = {
    "start", "end", "center", "insert", "base_point", "insert_location",
    "defpoint", "text_midpoint",
}
# Geometry dict keys that hold a list of [x, y, z] points.
_LENGTH_POINT_LIST_KEYS = {"points", "vertices", "fit_points", "control_points", "boundary_points", "reference_points"}
# Geometry dict keys that hold a single scalar length (not an angle, ratio, or count).
_LENGTH_SCALAR_KEYS = {"radius", "height", "text_height", "char_height", "width"}


def _resolve_unit_scale_to_mm() -> "tuple[float, Optional[str]]":
    """Read DWG_ASSUMED_UNIT, returning (scale_to_mm, warning_or_None).

    Unset (default) returns (1.0, None): identical to prior behavior, geometry is left as-is
    and treated as already-millimeters.
    """
    raw = (getenv(_UNIT_NAME_ENV_VAR, "") or "").strip().lower()
    if not raw:
        return 1.0, None
    scale = _UNIT_NAME_TO_MM_SCALE.get(raw)
    if scale is None:
        known = ", ".join(sorted(_UNIT_NAME_TO_MM_SCALE))
        return 1.0, f"Unrecognized {_UNIT_NAME_ENV_VAR}={raw!r} (expected one of: {known}); ignoring, still assuming millimeters."
    return scale, None


def _scale_point(point: Any, scale: float) -> Any:
    if not isinstance(point, list):
        return point
    return [v * scale if isinstance(v, (int, float)) and not isinstance(v, bool) else v for v in point]


def _scale_geometry(geometry: Dict[str, Any], scale: float) -> Dict[str, Any]:
    """Scale every length-like value in a raw geometry dict by `scale`.

    Applied once, after parsing/block-expansion is complete, so it covers every entity
    uniformly (including block-expanded copies, which already hold final transformed
    coordinates by then) without needing to touch each entity-type handler individually.
    Angles, ratios (INSERT scale factors, ellipse axis ratio, bulges), and counts are
    deliberately not in the scaled key sets above, since scale is a millimeter conversion
    factor and those quantities are unit-independent.
    """
    if scale == 1.0 or not geometry:
        return geometry
    out = dict(geometry)
    for key in _LENGTH_POINT_KEYS:
        if key in out:
            out[key] = _scale_point(out[key], scale)
    for key in _LENGTH_POINT_LIST_KEYS:
        if isinstance(out.get(key), list):
            out[key] = [_scale_point(p, scale) for p in out[key]]
    for key in _LENGTH_SCALAR_KEYS:
        value = out.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = value * scale
    return out


def parse_dwg_isolated(dwg_path: Path, write_semantic_output: bool = True, output_filename: str = "dwg_semantic.json") -> DXFParseResult:
    """Module-level entry point for running AsposeDwgParser.parse() in an isolated child process.

    Isolation (dwg.isolation.run_isolated) pickles this function and its arguments across a
    process boundary, so it can't take a progress_callback closure the way AsposeDwgParser
    normally can -- progress during the isolated parse is reported coarsely by the caller
    (before/after this call) instead of per-entity.
    """
    return AsposeDwgParser(write_semantic_output=write_semantic_output, output_filename=output_filename).parse(dwg_path)


class AsposeDwgParser:
    """Aspose.CAD-backed parser matching the dxf.parser.DXFParser protocol."""

    def __init__(
        self,
        write_semantic_output: bool = True,
        output_filename: str = "dwg_semantic.json",
        progress_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> None:
        self._write_semantic_output = write_semantic_output
        self._output_filename = output_filename
        self._progress_callback = progress_callback

    def _emit(self, name: str, details: Optional[Dict[str, Any]] = None) -> None:
        if self._progress_callback is None:
            return
        self._progress_callback(name, details or {})

    def parse(self, dwg_path: Path) -> DXFParseResult:
        result = DXFParseResult(source_path=dwg_path)
        LOGGER.info("Parsing DWG file: %s", dwg_path)
        self._emit("DWG parse started", {"path": str(dwg_path)})

        try:
            import aspose.cad as cad
            from aspose.cad.fileformats.cad import CadImage
            from aspose.pycore import cast
        except ImportError as exc:  # noqa: BLE001
            result.errors.append(
                f"aspose-cad is not installed (pip install aspose-cad): {exc}"
            )
            self._emit("DWG read failed", {"error": str(exc)})
            return result

        _apply_license_if_configured(cad, result)

        try:
            image = cad.Image.load(str(dwg_path))
            cad_image = cast(CadImage, image)
        except Exception as exc:  # noqa: BLE001
            result.errors.append(f"Failed to read DWG: {exc}")
            self._emit("DWG read failed", {"error": str(exc)})
            return result

        try:
            self._parse_into(result, cad_image)
        finally:
            release_image(image)
        return result

    def _parse_into(self, result: DXFParseResult, cad_image: Any) -> DXFParseResult:
        """Walk an already-loaded CadImage into `result`. Split out so `parse` can guarantee the
        image is released on every exit path -- see `release_image`."""
        dwg_path = result.source_path

        unit_scale, unit_override_warning = _resolve_unit_scale_to_mm()
        if unit_override_warning:
            result.warnings.append(unit_override_warning)
        if unit_scale != 1.0:
            result.source_unit = f"OVERRIDE_ASSUMED_{os.getenv(_UNIT_NAME_ENV_VAR, '').strip().upper()}"
            result.unit_scale_to_mm = unit_scale
            result.insunits_code = -1
            result.warnings.append(
                f"{_UNIT_NAME_ENV_VAR} override active: coordinates scaled x{unit_scale} to millimeters "
                f"(assumed unit: {os.getenv(_UNIT_NAME_ENV_VAR, '').strip()})."
            )
        else:
            result.source_unit = "UNITLESS_ASSUMED_MM"
            result.unit_scale_to_mm = 1.0
            result.insunits_code = -1
            result.warnings.append(_UNIT_ASSUMPTION_WARNING)
        self._emit("Resolved drawing units", {"assumption": result.source_unit, "scale_to_mm": unit_scale})

        self._emit("Extracting layers")
        result.layers = self._extract_layers(cad_image)
        self._emit("Layers extracted", {"count": len(result.layers.layers)})

        self._emit("Extracting blocks")
        result.blocks = self._extract_blocks(cad_image, result)
        self._emit("Blocks extracted", {"count": len(result.blocks.definitions)})

        self._emit("Extracting modelspace/paperspace entities")
        model_entities = self._extract_entities(cad_image, result)
        result.entities.extend(model_entities)
        self._emit("Entities extracted", {"count": len(result.entities)})

        if unit_scale != 1.0:
            # Single pass over every entity (including block-expanded ones, which already hold
            # final world-space coordinates by now) - mathematically equivalent to scaling the
            # raw DWG coordinates from the start, since block expansion's transform is linear.
            for normalized_entity in result.entities:
                normalized_entity.geometry = _scale_geometry(normalized_entity.geometry, unit_scale)
                if normalized_entity.entity_type == NormalizedEntityType.DIMENSION:
                    measurement = normalized_entity.properties.get("measurement")
                    if isinstance(measurement, (int, float)) and not isinstance(measurement, bool):
                        normalized_entity.properties["measurement"] = float(measurement) * unit_scale
            self._emit("Applied unit scale override", {"scale_to_mm": unit_scale, "entity_count": len(result.entities)})

        if self._write_semantic_output:
            output_path = dwg_path.parent / self._output_filename
            self.write_semantic_json(result, output_path)
            self._emit("Semantic JSON written", {"path": str(output_path)})

        self._emit("DWG parse completed", {"entity_count": len(result.entities)})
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
            "entities": [EzdxfParser._to_semantic_entity(e) for e in result.entities],  # pylint: disable=protected-access
            "warnings": list(result.warnings),
            "errors": list(result.errors),
        }
        output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        LOGGER.info("DWG semantic output written to %s", output_path)

    # -- layers / blocks -----------------------------------------------------

    def _extract_layers(self, cad_image: Any) -> LayerCatalog:
        catalog = LayerCatalog()
        for layer in cad_image.layers:
            catalog.add(
                LayerDefinition(
                    name=str(getattr(layer, "name", "0") or "0"),
                    color=getattr(layer, "color_id", None),
                    linetype=getattr(layer, "line_type_name", None),
                    lineweight=getattr(layer, "line_weight", None),
                    is_off=False,
                    is_frozen=False,
                )
            )
        return catalog

    def _extract_blocks(self, cad_image: Any, result: DXFParseResult) -> BlockCatalog:
        catalog = BlockCatalog()
        names = list(cad_image.block_entities.keys_typed)
        blocks = list(cad_image.block_entities.values_typed)
        by_name = dict(zip(names, blocks))

        # Reading a block's entity list is a .NET call and the expensive part of this method, so
        # the reference scan below and the catalog build share one read per block.
        cache: Dict[str, List[Any]] = {}

        def raw_entities(block_name: str) -> List[Any]:
            if block_name not in cache:
                block = by_name.get(block_name)
                try:
                    cache[block_name] = list(block.entities) if block is not None else []
                except Exception as exc:  # a malformed block must not abort the whole parse
                    result.warnings.append(f"Block {block_name!r}: entities unreadable ({exc})")
                    cache[block_name] = []
            return cache[block_name]

        referenced = _referenced_anonymous_blocks(cad_image, names, raw_entities)

        for name, block in zip(names, blocks):
            if not _is_catalogable_block(name, referenced):
                continue

            entities: List[NormalizedEntity] = []
            for e in raw_entities(name):
                normalized = self._normalize_entity(e, result, is_block_context=True)
                if normalized is not None:
                    entities.append(normalized)

            base_point = _point_xyz(getattr(block, "base_point", None))
            block_def = BlockDefinition(name=name, base_point=base_point, entities=entities)
            catalog.add(block_def)

            result.entities.append(
                NormalizedEntity(
                    entity_id=f"BLOCK:{name}",
                    entity_type=NormalizedEntityType.BLOCK,
                    layer="0",
                    geometry={"base_point": base_point},
                    properties={"name": name, "entity_count": len(entities), "object_id": f"BLOCK:{name}"},
                    source={"format": "DWG", "handle": getattr(block, "block_handle", None)},
                    source_handle=getattr(block, "block_handle", None),
                    evidence=["block_definition"],
                )
            )

        return catalog

    # -- entities -------------------------------------------------------------

    def _extract_entities(self, cad_image: Any, result: DXFParseResult) -> List[NormalizedEntity]:
        entities: List[NormalizedEntity] = []
        for e in cad_image.entities:
            normalized = self._normalize_entity(e, result)
            if normalized is not None:
                entities.append(normalized)
            if _short_type_name(e) == "CadInsertObject":
                entities.extend(self._expand_insert_entities(e, result))
        return entities

    def _normalize_entity(
        self,
        entity: Any,
        result: DXFParseResult,
        is_block_context: bool = False,
    ) -> Optional[NormalizedEntity]:
        from aspose.pycore import cast

        type_name = _short_type_name(entity)
        handle = getattr(entity, "object_handle", None)
        layer = str(getattr(entity, "layer_name", "0") or "0")
        source_page = getattr(entity, "layout_tab_name", None) or "Model"

        common_props: Dict[str, Any] = {
            "color": getattr(entity, "color_id", None),
            "linetype": getattr(entity, "line_type_name", None),
            "lineweight": getattr(entity, "line_weight", None),
            "handle": handle,
            "object_id": handle,
            "in_block_context": is_block_context,
            "source_page": source_page,
        }

        if type_name == "CadLine":
            from aspose.cad.fileformats.cad.cadobjects import CadLine

            line = cast(CadLine, entity)
            geometry = {"start": _point_xyz(line.first_point), "end": _point_xyz(line.second_point)}
            return self._mk_entity(handle, NormalizedEntityType.LINE, layer, geometry, common_props)

        if type_name == "CadLwPolyline":
            from aspose.cad.fileformats.cad.cadobjects import CadLwPolyline

            poly = cast(CadLwPolyline, entity)
            points = [[p.x, p.y] for p in poly.coordinates]
            bulges = list(poly.bugle) if points else []
            if len(bulges) < len(points):
                bulges.extend([0.0] * (len(points) - len(bulges)))
            closed = bool(int(poly.flag or 0) & 1)
            geometry = {"points": points, "bulges": bulges[: len(points)], "closed": closed}
            return self._mk_entity(handle, NormalizedEntityType.LWPOLYLINE, layer, geometry, common_props)

        if type_name in {"CadPolyline", "CadPolyline3D"}:
            points, bulges = self._polyline_vertices(entity)
            closed = bool(int(getattr(entity, "flag", 0) or 0) & 1)
            geometry = {"points": points, "bulges": bulges, "closed": closed}
            return self._mk_entity(handle, NormalizedEntityType.POLYLINE, layer, geometry, common_props)

        if type_name == "CadCircle":
            from aspose.cad.fileformats.cad.cadobjects import CadCircle

            circle = cast(CadCircle, entity)
            geometry = {"center": _point_xyz(circle.center_point), "radius": float(circle.radius)}
            return self._mk_entity(handle, NormalizedEntityType.CIRCLE, layer, geometry, common_props)

        if type_name == "CadArc":
            from aspose.cad.fileformats.cad.cadobjects import CadArc

            arc = cast(CadArc, entity)
            geometry = {
                "center": _point_xyz(arc.center_point),
                "radius": float(arc.radius),
                "start_angle": float(arc.start_angle),
                "end_angle": float(arc.end_angle),
            }
            return self._mk_entity(handle, NormalizedEntityType.ARC, layer, geometry, common_props)

        if type_name == "CadText":
            from aspose.cad.fileformats.cad.cadobjects import CadText

            text = cast(CadText, entity)
            geometry = {
                "insert": _point_xyz(text.first_alignment),
                "rotation": float(getattr(text, "text_rotation", 0.0) or 0.0),
                "height": float(getattr(text, "text_height", 0.0) or 0.0),
            }
            return self._mk_entity(
                handle,
                NormalizedEntityType.TEXT,
                layer,
                geometry,
                common_props,
                text_content=str(getattr(text, "default_value", "") or ""),
            )

        if type_name == "CadInsertObject":
            from aspose.cad.fileformats.cad.cadobjects import CadInsertObject

            insert = cast(CadInsertObject, entity)
            geometry = {
                "insert": _point_xyz(insert.insertion_point),
                "rotation": float(getattr(insert, "rotation_angle", 0.0) or 0.0),
                "scale": [
                    float(getattr(insert, "scale_x", 1.0) or 1.0),
                    float(getattr(insert, "scale_y", 1.0) or 1.0),
                    float(getattr(insert, "scale_z", 1.0) or 1.0),
                ],
            }
            common_props["block_name"] = str(getattr(insert, "name", "") or "")
            return self._mk_entity(handle, NormalizedEntityType.INSERT, layer, geometry, common_props)

        # Best-effort mappings for less-common types: any attribute-access
        # failure degrades to a visible warning instead of crashing the parse,
        # since these are not load-bearing for wall/door/room detection the
        # way LINE/LWPOLYLINE/POLYLINE/INSERT/CIRCLE/ARC/TEXT are.
        try:
            best_effort = self._normalize_best_effort(type_name, entity, cast, handle, layer, common_props)
            if best_effort is not None:
                return best_effort
        except Exception as exc:  # noqa: BLE001
            result.warnings.append(f"Failed to normalize {type_name} (handle={handle}): {exc}")
            return None

        result.warnings.append(f"Unsupported DWG entity type: {type_name}")
        return None

    def _normalize_best_effort(
        self,
        type_name: str,
        entity: Any,
        cast: Callable[[Any, Any], Any],
        handle: Optional[str],
        layer: str,
        common_props: Dict[str, Any],
    ) -> Optional[NormalizedEntity]:
        if type_name == "CadEllipse":
            from aspose.cad.fileformats.cad.cadobjects import CadEllipse

            ellipse = cast(CadEllipse, entity)
            geometry = {
                "center": _point_xyz(ellipse.center_point),
                "ratio": float(getattr(ellipse, "axis_ratio", 1.0) or 1.0),
            }
            return self._mk_entity(handle, NormalizedEntityType.ELLIPSE, layer, geometry, common_props)

        if type_name == "CadSpline":
            from aspose.cad.fileformats.cad.cadobjects import CadSpline

            spline = cast(CadSpline, entity)
            fit_pts = [_point_xyz(p) for p in (spline.fit_points or [])]
            ctrl_pts = [_point_xyz(p) for p in (spline.control_points or [])]
            geometry = {
                "degree": int(getattr(spline, "degree", 3) or 3),
                "fit_points": fit_pts,
                "control_points": ctrl_pts,
                "closed": bool(getattr(spline, "closed", False)),
            }
            return self._mk_entity(handle, NormalizedEntityType.SPLINE, layer, geometry, common_props)

        if type_name == "CadMText":
            from aspose.cad.fileformats.cad.cadobjects import CadMText

            mtext = cast(CadMText, entity)
            geometry = {
                "insert": _point_xyz(mtext.insertion_point),
                "char_height": float(getattr(mtext, "initial_text_height", 0.0) or 0.0),
                "rotation": math.degrees(float(getattr(mtext, "rotation_angle_rad", 0.0) or 0.0)),
            }
            return self._mk_entity(
                handle,
                NormalizedEntityType.MTEXT,
                layer,
                geometry,
                common_props,
                text_content=str(getattr(mtext, "full_text", "") or getattr(mtext, "text", "") or ""),
            )

        if type_name.startswith("Cad") and "Hatch" in type_name:
            hatch = entity
            path_count = len(list(getattr(hatch, "boundary_paths", []) or []))
            geometry = {"path_count": path_count}
            common_props["pattern_name"] = getattr(hatch, "pattern_name", "")
            return self._mk_entity(handle, NormalizedEntityType.HATCH, layer, geometry, common_props)

        if type_name.startswith("Cad") and "Dimension" in type_name:
            from aspose.cad.fileformats.cad.cadobjects import CadDimensionBase

            dim = cast(CadDimensionBase, entity)
            # A DIMENSION's rendered number is not ordinary text.  Keep both that
            # measurement and the points its extension lines use so the spatial
            # stage can attach it to a specific room boundary instead of merely
            # knowing that the page happened to contain a dimension.
            reference_points = [
                _point_xyz(getattr(dim, name, None))
                for name in (
                    "first_point", "second_point", "extension_line1_point",
                    "extension_line2_point", "definition_point2", "definition_point3",
                )
                if getattr(dim, name, None) is not None
            ]
            geometry = {
                "defpoint": _point_xyz(getattr(dim, "definition_point", None)),
                "text_midpoint": _point_xyz(getattr(dim, "middle_text_location", None)),
                "angle": float(getattr(dim, "text_rotation_angle", 0.0) or 0.0),
                "reference_points": reference_points,
            }
            measurement = getattr(dim, "actual_measurement", None)
            if isinstance(measurement, (int, float)) and not isinstance(measurement, bool):
                common_props["measurement"] = float(measurement)
            return self._mk_entity(handle, NormalizedEntityType.DIMENSION, layer, geometry, common_props)

        if type_name == "CadLeader":
            from aspose.cad.fileformats.cad.cadobjects import CadLeader

            leader = cast(CadLeader, entity)
            geometry = {
                "points": [_point_xyz(p) for p in (leader.coordinates or [])],
                "text_height": float(getattr(leader, "text_height", 0.0) or 0.0),
            }
            return self._mk_entity(handle, NormalizedEntityType.LEADER, layer, geometry, common_props)

        if type_name == "CadMLeader":
            from aspose.cad.fileformats.cad.cadobjects import CadMLeader

            mleader = cast(CadMLeader, entity)
            context = getattr(mleader, "context_data", None)
            location = getattr(context, "text_location_point", None) or getattr(context, "base_point", None)
            geometry = {
                "insert": _point_xyz(location),
                "text_height": float(getattr(mleader, "text_height", 0.0) or 0.0),
            }
            return self._mk_entity(
                handle,
                NormalizedEntityType.MLEADER,
                layer,
                geometry,
                common_props,
                text_content=str(getattr(context, "default_text", "") or ""),
            )

        if type_name == "CadSolid":
            from aspose.cad.fileformats.cad.cadobjects import CadSolid

            solid = cast(CadSolid, entity)
            geometry = {
                "points": [
                    _point_xyz(getattr(solid, corner, None))
                    for corner in ("first_corner", "second_corner", "third_corner", "fourth_corner")
                ]
            }
            return self._mk_entity(handle, NormalizedEntityType.SOLID, layer, geometry, common_props)

        if type_name == "CadAttDef":
            from aspose.cad.fileformats.cad.cadobjects.attentities import CadAttDef

            attdef = cast(CadAttDef, entity)
            geometry = {
                "insert": _point_xyz(getattr(attdef, "first_alignment", None)),
                "rotation": float(getattr(attdef, "rotation_angle", 0.0) or 0.0),
                "height": float(getattr(attdef, "text_height", 0.0) or 0.0),
            }
            common_props["tag"] = str(getattr(attdef, "definition_tag_string", "") or "")
            return self._mk_entity(
                handle,
                NormalizedEntityType.TEXT,
                layer,
                geometry,
                common_props,
                text_content=str(getattr(attdef, "default_string", "") or ""),
            )

        if type_name == "CadWipeout":
            from aspose.cad.fileformats.cad.cadobjects.wipeout import CadWipeout

            wipeout = cast(CadWipeout, entity)
            # clip_boundaries are in the wipeout's local frame (insertion_point + vector_u/vector_v),
            # not world coordinates - kept raw here rather than transformed, since wipeouts are masking
            # regions, not building geometry that downstream wall/door/room detection consumes.
            geometry = {
                "insert": _point_xyz(getattr(wipeout, "insertion_point", None)),
                "boundary_points": [_point_xyz(p) for p in (wipeout.clip_boundaries or [])],
            }
            common_props["raw_type"] = type_name
            return self._mk_entity(handle, NormalizedEntityType.UNKNOWN, layer, geometry, common_props)

        if type_name == "CadViewport":
            from aspose.cad.fileformats.cad.cadobjects import CadViewport

            viewport = cast(CadViewport, entity)
            geometry = {
                "center": _point_xyz(getattr(viewport, "center_point", None)),
                "width": float(getattr(viewport, "width", 0.0) or 0.0),
                "height": float(getattr(viewport, "height", 0.0) or 0.0),
            }
            common_props["raw_type"] = type_name
            return self._mk_entity(handle, NormalizedEntityType.UNKNOWN, layer, geometry, common_props)

        if type_name == "CadOle2Frame":
            from aspose.cad.fileformats.cad.cadobjects import CadOle2Frame

            ole = cast(CadOle2Frame, entity)
            geometry = {
                "points": [
                    _point_xyz(getattr(ole, corner, None))
                    for corner in ("upper_left_corner", "upper_right_corner", "lower_right_corner", "lower_left_corner")
                ]
            }
            common_props["raw_type"] = type_name
            return self._mk_entity(handle, NormalizedEntityType.UNKNOWN, layer, geometry, common_props)

        return None

    def _polyline_vertices(self, entity: Any) -> "tuple[List[List[float]], List[float]]":
        """Old-style POLYLINE vertices are child objects (Cad2DVertex/Cad3DVertex),
        not inline coordinates like LWPOLYLINE - see module docstring verification notes.
        Each child arrives as the base CadEntityBase wrapper (same cast requirement as
        top-level entities) so it must be cast to CadVertexBase to reach location_point/bugle."""
        from aspose.cad.fileformats.cad.cadobjects.vertices import CadVertexBase
        from aspose.pycore import cast

        points: List[List[float]] = []
        bulges: List[float] = []
        for child in getattr(entity, "child_objects", []) or []:
            child_type = _short_type_name(child)
            if "Vertex" not in child_type:
                continue
            vertex = cast(CadVertexBase, child)
            location = getattr(vertex, "location_point", None)
            if location is None:
                continue
            points.append(_point_xyz(location))
            bulges.append(float(getattr(vertex, "bugle", 0.0) or 0.0))
        return points, bulges

    # -- block/INSERT expansion ------------------------------------------------

    def _expand_insert_entities(self, insert_entity: Any, result: DXFParseResult) -> List[NormalizedEntity]:
        from aspose.cad.fileformats.cad.cadobjects import CadInsertObject
        from aspose.pycore import cast

        insert = cast(CadInsertObject, insert_entity)
        block_name = str(getattr(insert, "name", "") or "")
        if not block_name:
            return []
        block_def = result.blocks.get(block_name)
        if block_def is None:
            result.warnings.append(f"INSERT references missing block definition: {block_name}")
            return []

        insert_handle = getattr(insert, "object_handle", None)
        layer = str(getattr(insert, "layer_name", "0") or "0")
        insert_point = _point_xyz(insert.insertion_point)
        rotation = float(getattr(insert, "rotation_angle", 0.0) or 0.0)
        scale = [
            float(getattr(insert, "scale_x", 1.0) or 1.0),
            float(getattr(insert, "scale_y", 1.0) or 1.0),
            float(getattr(insert, "scale_z", 1.0) or 1.0),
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
        if depth > _MAX_BLOCK_EXPANSION_DEPTH:
            result.warnings.append(f"Max block expansion depth reached for block: {block_def.name}")
            return []

        expanded: List[NormalizedEntity] = []
        base = block_def.base_point

        for idx, block_entity in enumerate(block_def.entities):
            transformed_geometry = _transform_geometry(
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
                    "format": "DWG",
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
            source={"format": "DWG", "handle": handle},
            text_content=text_content,
            source_handle=handle,
            evidence=["aspose_cad_normalized"],
        )


_LICENSE_APPLIED = False


def apply_license(cad_module: Any) -> Optional[str]:
    """Apply the Aspose.CAD license from ASPOSE_CAD_LICENSE_PATH. Returns a warning, or None.

    **Every** entry point that calls `aspose.cad.Image.load()` must call this first, and there
    are three of them: this module, `design/dwg_reader.py` and `dwg/ole_rasters.py`. Only this
    one used to, which meant a single job read the same DWG under two different licensing states
    -- `process_dwg` licensed, the compliance flow's design read not -- because each runs in its
    own `run_isolated` child process and the flag below is per-process.

    That is not a cosmetic inconsistency. Evaluation mode does not fail; it changes what comes
    back. For the geometry parser it truncates the drawing (2,175 entities instead of 27,971 on
    the sample), which leaves too little for any plot boundary to reconcile, so
    setback/coverage/encroachment quietly fall back to the annotation-only path while the run
    still reports success. For the text read in `design/dwg_reader.py` the annotations themselves
    survive intact -- the sample yields the same 2,758 either way, with identical text -- but
    Aspose attributes them to *different owner blocks*, and block ownership is what
    `build_design_model` groups by. Nothing downstream can distinguish either case from a drawing
    that genuinely has little in it, so it is said out loud here and carried into the artifacts.
    """
    global _LICENSE_APPLIED
    if _LICENSE_APPLIED:
        return None
    license_path = os.getenv("ASPOSE_CAD_LICENSE_PATH", "").strip()
    if not license_path:
        return (
            "ASPOSE_CAD_LICENSE_PATH is not set, so Aspose.CAD is parsing in evaluation mode. "
            "Evaluation mode silently truncates the drawing to a fraction of its entities and "
            "changes which block owns an annotation; geometry-measured findings will be missing "
            "or wrong. Set it in .env (the CLI entry points read .env via envvars.load_dotenv) "
            "before trusting any measurement."
        )
    try:
        cad_module.License().set_license(license_path)
        _LICENSE_APPLIED = True
    except Exception as exc:  # noqa: BLE001
        return f"Failed to apply Aspose.CAD license from {license_path}: {exc}"
    return None


def _apply_license_if_configured(cad_module: Any, result: DXFParseResult) -> None:
    """`apply_license` for a caller that has a DXFParseResult to record the warning on."""
    warning = apply_license(cad_module)
    if warning:
        result.warnings.append(warning)


def release_image(image: Any) -> None:
    """Release a loaded Aspose image and the native object graph behind it.

    `aspose.cad.Image` has **no `dispose()`** - it is a context manager, exposing `__enter__` /
    `__exit__` and a `disposed` flag. `design/dwg_reader.py` called `image.dispose()` inside a
    bare `except Exception: pass`, so that call raised `AttributeError` on every single run and
    the image was never released; this module did not attempt release at all. Both therefore held
    a whole DWG's worth of native/.NET objects (4,012 blocks, 20k+ entities on the sample) alive
    for the rest of the process, to be finalized at some arbitrary later point - concurrently
    with whatever stage happened to be running.

    That is a resource leak on its own terms. It is also the leading suspect for the intermittent
    corruption in the spatial stage (a `code` object read where a float belongs, and an outright
    access violation) - though that is a hypothesis, not something reproduced: see the E9 note.
    """
    try:
        if not getattr(image, "disposed", False):
            image.__exit__(None, None, None)
    except Exception as exc:  # noqa: BLE001 - release is best effort, but must not be silent
        LOGGER.warning("Aspose image release failed (%s): native resources held until GC", exc)


def _short_type_name(entity: Any) -> str:
    """The reliable .NET-runtime-backed discriminator for an entity's concrete type -
    see module docstring for why this is needed instead of the Python-side type_name int."""
    try:
        return str(entity.get_type()).rsplit(".", 1)[-1]
    except Exception:  # noqa: BLE001
        return type(entity).__name__


def _is_layout_block(name: str) -> bool:
    """`*Model_Space` / `*Paper_Space*` - containers, not reusable block definitions.

    Their contents *are* the drawing and are read as entities, so cataloguing them would
    duplicate the whole of model space as a block definition.
    """
    lowered = name.lower()
    return lowered.startswith("*model_space") or lowered.startswith("*paper_space")


def _is_catalogable_block(name: str, referenced_anonymous: Set[str]) -> bool:
    """Should this block be normalized into the catalog INSERT expansion resolves against?

    This used to skip every name starting with `*`, which reads as "skip the layout containers"
    but is far broader: AutoCAD also names *anonymous* blocks that way. On the sample drawing 70
    of the 104 door INSERTs place `*U####` blocks, so they resolved to nothing, logged "INSERT
    references missing block definition", and contributed no geometry at all - and because the
    normalizer drops INSERT entities once expanded, a placement that expands to nothing vanishes
    without trace. Two thirds of the building's doors were simply absent from every artifact.

    Anonymous blocks are admitted only when an INSERT actually places one. That keeps the
    correctness fix from dragging in the 3,342 `*D####` dimension blocks (24,779 entities), which
    no INSERT references on any drawing - a DIMENSION entity owns its `*D` block directly, and
    `design/dwg_reader.py` reads those from `block_entities` itself rather than from this catalog.
    """
    if _is_layout_block(name):
        return False
    if not name.startswith("*"):
        return True
    return name in referenced_anonymous


def _insert_targets(entities: Iterable[Any]) -> Set[str]:
    """Block names placed by INSERT entities in `entities`."""
    from aspose.cad.fileformats.cad.cadobjects import CadInsertObject
    from aspose.pycore import cast

    targets: Set[str] = set()
    for entity in entities:
        if _short_type_name(entity) != "CadInsertObject":
            continue
        try:
            name = str(getattr(cast(CadInsertObject, entity), "name", "") or "")
        except Exception:  # noqa: BLE001 - one unreadable INSERT must not abort discovery
            continue
        if name:
            targets.add(name)
    return targets


def _referenced_anonymous_blocks(
    cad_image: Any,
    names: Sequence[str],
    raw_entities: Callable[[str], List[Any]],
) -> Set[str]:
    """Anonymous (`*`-prefixed, non-layout) block names some INSERT places, transitively.

    Seeded from every root an INSERT can be reached from - the image's own entities, the layout
    blocks, and every named block (all of which are catalogued regardless, so whatever they place
    must be catalogued too) - then followed through nested INSERTs to a fixpoint, since an
    anonymous block may itself place another.
    """
    seen: Set[str] = set()
    frontier: List[str] = []

    def admit(targets: Set[str]) -> None:
        for target in targets:
            if target.startswith("*") and not _is_layout_block(target) and target not in seen:
                seen.add(target)
                frontier.append(target)

    admit(_insert_targets(getattr(cad_image, "entities", []) or []))
    for name in names:
        if _is_layout_block(name) or not name.startswith("*"):
            admit(_insert_targets(raw_entities(name)))

    while frontier:
        admit(_insert_targets(raw_entities(frontier.pop())))
    return seen


def _point_xyz(point: Any) -> List[float]:
    if point is None:
        return [0.0, 0.0, 0.0]
    x = float(getattr(point, "x", 0.0) or 0.0)
    y = float(getattr(point, "y", 0.0) or 0.0)
    z = float(getattr(point, "z", 0.0) or 0.0)
    return [x, y, z]


# -- pure transform math (ported from dxf.parser.EzdxfParser; duplicated rather than
# shared to avoid touching the well-tested ezdxf path for this new backend) -----------


def _transform_geometry(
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
    keys_points = ["points", "fit_points", "control_points", "reference_points"]

    for key in keys_point:
        if key in out and isinstance(out[key], list):
            out[key] = _transform_point(out[key], tx, ty, tz, rotation_deg, sx, sy, sz, base_point)

    for key in keys_points:
        if key in out and isinstance(out[key], list):
            out[key] = [
                _transform_point(p, tx, ty, tz, rotation_deg, sx, sy, sz, base_point)
                for p in out[key]
                if isinstance(p, list)
            ]

    if "radius" in out:
        out["radius"] = float(out["radius"]) * ((abs(sx) + abs(sy)) / 2.0)

    if "scale" in out and isinstance(out["scale"], list):
        s = out["scale"] + [1.0, 1.0, 1.0]
        out["scale"] = [float(s[0]) * sx, float(s[1]) * sy, float(s[2]) * sz]

    if "rotation" in out:
        out["rotation"] = float(out["rotation"]) + rotation_deg

    return out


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
