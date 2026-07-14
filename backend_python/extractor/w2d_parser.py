"""Binary W2D geometry decoder for a documented opcode stream."""

from dataclasses import dataclass
import io
import logging
import struct
from typing import BinaryIO, List, Optional

from .descriptor_parser import W2DResourceContext
from .geometry_objects import (
    ArcGeometry,
    BlockReferenceGeometry,
    CircleGeometry,
    EllipseGeometry,
    GeometryObject,
    LayerGeometry,
    LineGeometry,
    PolylineGeometry,
    PolygonGeometry,
    TextGeometry,
    TransformMatrixGeometry,
)


@dataclass
class W2DParseSummary:
    objects: List[GeometryObject]
    warnings: List[str]


class W2DParser:
    """Decode geometry objects from a W2D opcode stream.

    The decoder intentionally accepts only a documented local opcode stream so it
    can fail closed on unknown/native W2D payloads instead of guessing at an
    undocumented Autodesk binary layout.
    """

    MAGIC = b"PYW2D"

    OP_LINE = 0x01
    OP_POLYLINE = 0x02
    OP_POLYGON = 0x03
    OP_CIRCLE = 0x04
    OP_ARC = 0x05
    OP_ELLIPSE = 0x06
    OP_TEXT = 0x07
    OP_LAYER = 0x08
    OP_BLOCK_REFERENCE = 0x09
    OP_TRANSFORM_MATRIX = 0x0A
    OP_END = 0xFF

    def __init__(self, logger: Optional[logging.Logger] = None):
        self.logger = logger or logging.getLogger(__name__)

    def parse(self, data: bytes, context: Optional[W2DResourceContext] = None) -> W2DParseSummary:
        stream = io.BytesIO(data)
        warnings: List[str] = []
        objects: List[GeometryObject] = []
        current_layer: Optional[str] = None
        current_transform = context.transform if context else None
        units = context.units if context else None

        if data.startswith(self.MAGIC):
            stream.seek(len(self.MAGIC))
        else:
            warnings.append("Unsupported W2D payload header; decoder skipped undocumented stream")
            self.logger.warning(warnings[-1])
            return W2DParseSummary(objects=objects, warnings=warnings)

        while True:
            opcode_raw = stream.read(1)
            if not opcode_raw:
                break
            opcode = opcode_raw[0]
            if opcode == self.OP_END:
                break

            try:
                if opcode == self.OP_LAYER:
                    layer_obj = self._parse_layer(stream, units, current_transform)
                    current_layer = layer_obj.name
                    objects.append(layer_obj)
                elif opcode == self.OP_TRANSFORM_MATRIX:
                    transform_obj = self._parse_transform(stream, units)
                    current_transform = transform_obj.matrix
                    objects.append(transform_obj)
                elif opcode == self.OP_LINE:
                    objects.append(self._parse_line(stream, current_layer, units, current_transform))
                elif opcode == self.OP_POLYLINE:
                    objects.append(self._parse_polyline(stream, current_layer, units, current_transform))
                elif opcode == self.OP_POLYGON:
                    objects.append(self._parse_polygon(stream, current_layer, units, current_transform))
                elif opcode == self.OP_CIRCLE:
                    objects.append(self._parse_circle(stream, current_layer, units, current_transform))
                elif opcode == self.OP_ARC:
                    objects.append(self._parse_arc(stream, current_layer, units, current_transform))
                elif opcode == self.OP_ELLIPSE:
                    objects.append(self._parse_ellipse(stream, current_layer, units, current_transform))
                elif opcode == self.OP_TEXT:
                    objects.append(self._parse_text(stream, current_layer, units, current_transform))
                elif opcode == self.OP_BLOCK_REFERENCE:
                    objects.append(self._parse_block_reference(stream, current_layer, units, current_transform))
                else:
                    warnings.append(f"Unsupported opcode 0x{opcode:02X}; decoder stopped")
                    self.logger.warning(warnings[-1])
                    break
            except (EOFError, UnicodeDecodeError, struct.error) as exc:
                warnings.append(f"Failed to decode W2D opcode 0x{opcode:02X}: {exc}")
                self.logger.warning(warnings[-1])
                break

        return W2DParseSummary(objects=objects, warnings=warnings)

    def _parse_line(self, stream: BinaryIO, current_layer: Optional[str], units: Optional[str], transform: Optional[List[float]]) -> LineGeometry:
        object_id, layer = self._read_object_header(stream, current_layer)
        return LineGeometry(
            object_id=object_id,
            layer=layer,
            units=units,
            transform=transform,
            start=self._read_point(stream),
            end=self._read_point(stream),
        )

    def _parse_polyline(self, stream: BinaryIO, current_layer: Optional[str], units: Optional[str], transform: Optional[List[float]]) -> PolylineGeometry:
        object_id, layer = self._read_object_header(stream, current_layer)
        return PolylineGeometry(
            object_id=object_id,
            layer=layer,
            units=units,
            transform=transform,
            points=self._read_points(stream),
        )

    def _parse_polygon(self, stream: BinaryIO, current_layer: Optional[str], units: Optional[str], transform: Optional[List[float]]) -> PolygonGeometry:
        object_id, layer = self._read_object_header(stream, current_layer)
        return PolygonGeometry(
            object_id=object_id,
            layer=layer,
            units=units,
            transform=transform,
            points=self._read_points(stream),
        )

    def _parse_circle(self, stream: BinaryIO, current_layer: Optional[str], units: Optional[str], transform: Optional[List[float]]) -> CircleGeometry:
        object_id, layer = self._read_object_header(stream, current_layer)
        return CircleGeometry(
            object_id=object_id,
            layer=layer,
            units=units,
            transform=transform,
            center=self._read_point(stream),
            radius=self._read_f64(stream),
        )

    def _parse_arc(self, stream: BinaryIO, current_layer: Optional[str], units: Optional[str], transform: Optional[List[float]]) -> ArcGeometry:
        object_id, layer = self._read_object_header(stream, current_layer)
        return ArcGeometry(
            object_id=object_id,
            layer=layer,
            units=units,
            transform=transform,
            center=self._read_point(stream),
            radius=self._read_f64(stream),
            start_angle=self._read_f64(stream),
            end_angle=self._read_f64(stream),
        )

    def _parse_ellipse(self, stream: BinaryIO, current_layer: Optional[str], units: Optional[str], transform: Optional[List[float]]) -> EllipseGeometry:
        object_id, layer = self._read_object_header(stream, current_layer)
        return EllipseGeometry(
            object_id=object_id,
            layer=layer,
            units=units,
            transform=transform,
            center=self._read_point(stream),
            major_radius=self._read_f64(stream),
            minor_radius=self._read_f64(stream),
            rotation=self._read_f64(stream),
        )

    def _parse_text(self, stream: BinaryIO, current_layer: Optional[str], units: Optional[str], transform: Optional[List[float]]) -> TextGeometry:
        object_id, layer = self._read_object_header(stream, current_layer)
        return TextGeometry(
            object_id=object_id,
            layer=layer,
            units=units,
            transform=transform,
            position=self._read_point(stream),
            text=self._read_string(stream),
            height=self._read_optional_f64(stream),
            rotation=self._read_optional_f64(stream),
            font=self._read_optional_string(stream),
        )

    def _parse_layer(self, stream: BinaryIO, units: Optional[str], transform: Optional[List[float]]) -> LayerGeometry:
        object_id = self._read_string(stream)
        name = self._read_string(stream)
        visible = self._read_optional_bool(stream)
        color = self._read_optional_u32(stream)
        return LayerGeometry(
            object_id=object_id,
            layer=None,
            units=units,
            transform=transform,
            name=name,
            visible=visible,
            color=color,
        )

    def _parse_block_reference(self, stream: BinaryIO, current_layer: Optional[str], units: Optional[str], transform: Optional[List[float]]) -> BlockReferenceGeometry:
        object_id, layer = self._read_object_header(stream, current_layer)
        return BlockReferenceGeometry(
            object_id=object_id,
            layer=layer,
            units=units,
            transform=transform,
            block_name=self._read_string(stream),
            insertion_point=self._read_point(stream),
            scale=[self._read_f64(stream), self._read_f64(stream)],
            rotation=self._read_f64(stream),
        )

    def _parse_transform(self, stream: BinaryIO, units: Optional[str]) -> TransformMatrixGeometry:
        object_id = self._read_string(stream)
        matrix = [self._read_f64(stream) for _ in range(16)]
        return TransformMatrixGeometry(
            object_id=object_id,
            layer=None,
            units=units,
            transform=None,
            matrix=matrix,
        )

    def _read_object_header(self, stream: BinaryIO, current_layer: Optional[str]) -> tuple[str, Optional[str]]:
        object_id = self._read_string(stream)
        layer = self._read_string(stream)
        return object_id, layer or current_layer

    def _read_points(self, stream: BinaryIO) -> List[List[float]]:
        count = self._read_u32(stream)
        return [self._read_point(stream) for _ in range(count)]

    def _read_point(self, stream: BinaryIO) -> List[float]:
        return [self._read_f64(stream), self._read_f64(stream)]

    def _read_string(self, stream: BinaryIO) -> str:
        length = self._read_u16(stream)
        data = self._read_exact(stream, length)
        return data.decode("utf-8")

    def _read_optional_string(self, stream: BinaryIO) -> Optional[str]:
        if not self._read_bool(stream):
            return None
        return self._read_string(stream)

    def _read_optional_bool(self, stream: BinaryIO) -> Optional[bool]:
        if not self._read_bool(stream):
            return None
        return self._read_bool(stream)

    def _read_optional_f64(self, stream: BinaryIO) -> Optional[float]:
        if not self._read_bool(stream):
            return None
        return self._read_f64(stream)

    def _read_optional_u32(self, stream: BinaryIO) -> Optional[int]:
        if not self._read_bool(stream):
            return None
        return self._read_u32(stream)

    def _read_bool(self, stream: BinaryIO) -> bool:
        return self._read_u8(stream) == 1

    def _read_u8(self, stream: BinaryIO) -> int:
        return struct.unpack("<B", self._read_exact(stream, 1))[0]

    def _read_u16(self, stream: BinaryIO) -> int:
        return struct.unpack("<H", self._read_exact(stream, 2))[0]

    def _read_u32(self, stream: BinaryIO) -> int:
        return struct.unpack("<I", self._read_exact(stream, 4))[0]

    def _read_f64(self, stream: BinaryIO) -> float:
        return struct.unpack("<d", self._read_exact(stream, 8))[0]

    @staticmethod
    def _read_exact(stream: BinaryIO, size: int) -> bytes:
        data = stream.read(size)
        if len(data) != size:
            raise EOFError("unexpected end of W2D payload")
        return data
