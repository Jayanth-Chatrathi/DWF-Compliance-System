"""Geometry object models for decoded W2D content."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class GeometryObject:
    """Base class for all decoded geometry objects."""

    object_id: str
    layer: Optional[str] = None
    units: Optional[str] = None
    transform: Optional[List[float]] = None
    object_type: str = field(init=False, default="geometry")

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "id": self.object_id,
            "type": self.object_type,
        }
        if self.layer:
            data["layer"] = self.layer
        if self.units:
            data["units"] = self.units
        if self.transform:
            data["transform"] = self.transform
        return data


@dataclass
class LineGeometry(GeometryObject):
    start: List[float] = field(default_factory=list)
    end: List[float] = field(default_factory=list)
    object_type: str = field(init=False, default="line")

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["start"] = self.start
        data["end"] = self.end
        return data


@dataclass
class PolylineGeometry(GeometryObject):
    points: List[List[float]] = field(default_factory=list)
    object_type: str = field(init=False, default="polyline")

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["points"] = self.points
        return data


@dataclass
class PolygonGeometry(GeometryObject):
    points: List[List[float]] = field(default_factory=list)
    object_type: str = field(init=False, default="polygon")

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["points"] = self.points
        return data


@dataclass
class CircleGeometry(GeometryObject):
    center: List[float] = field(default_factory=list)
    radius: float = 0.0
    object_type: str = field(init=False, default="circle")

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["center"] = self.center
        data["radius"] = self.radius
        return data


@dataclass
class ArcGeometry(GeometryObject):
    center: List[float] = field(default_factory=list)
    radius: float = 0.0
    start_angle: float = 0.0
    end_angle: float = 0.0
    object_type: str = field(init=False, default="arc")

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["center"] = self.center
        data["radius"] = self.radius
        data["start_angle"] = self.start_angle
        data["end_angle"] = self.end_angle
        return data


@dataclass
class EllipseGeometry(GeometryObject):
    center: List[float] = field(default_factory=list)
    major_radius: float = 0.0
    minor_radius: float = 0.0
    rotation: float = 0.0
    object_type: str = field(init=False, default="ellipse")

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["center"] = self.center
        data["major_radius"] = self.major_radius
        data["minor_radius"] = self.minor_radius
        data["rotation"] = self.rotation
        return data


@dataclass
class TextGeometry(GeometryObject):
    position: List[float] = field(default_factory=list)
    text: str = ""
    height: Optional[float] = None
    rotation: Optional[float] = None
    font: Optional[str] = None
    object_type: str = field(init=False, default="text")

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["position"] = self.position
        data["text"] = self.text
        if self.height is not None:
            data["height"] = self.height
        if self.rotation is not None:
            data["rotation"] = self.rotation
        if self.font:
            data["font"] = self.font
        return data


@dataclass
class LayerGeometry(GeometryObject):
    name: str = ""
    visible: Optional[bool] = None
    color: Optional[int] = None
    object_type: str = field(init=False, default="layer")

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["name"] = self.name
        if self.visible is not None:
            data["visible"] = self.visible
        if self.color is not None:
            data["color"] = self.color
        return data


@dataclass
class BlockReferenceGeometry(GeometryObject):
    block_name: str = ""
    insertion_point: List[float] = field(default_factory=list)
    scale: List[float] = field(default_factory=lambda: [1.0, 1.0])
    rotation: float = 0.0
    object_type: str = field(init=False, default="block_reference")

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["block_name"] = self.block_name
        data["insertion_point"] = self.insertion_point
        data["scale"] = self.scale
        data["rotation"] = self.rotation
        return data


@dataclass
class TransformMatrixGeometry(GeometryObject):
    matrix: List[float] = field(default_factory=list)
    object_type: str = field(init=False, default="transform_matrix")

    def to_dict(self) -> Dict[str, Any]:
        data = super().to_dict()
        data["matrix"] = self.matrix
        return data
