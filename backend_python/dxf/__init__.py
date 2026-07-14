"""DXF parsing interfaces and normalized CAD entities."""

from .blocks import BlockCatalog, BlockDefinition, BlockReference
from .entities import NormalizedEntity, NormalizedEntityType
from .geometry import Arc2D, Bounds2D, Circle2D, LineString2D, Point2D, bounds_from_points
from .layers import LayerCatalog, LayerDefinition
from .pages import DXFPageSegmentationResult, SegmentedPage, segment_dxf_pages
from .parser import DXFParseResult, DXFParser, EzdxfParser, EzdxfParserStub

__all__ = [
    "Arc2D",
    "BlockCatalog",
    "BlockDefinition",
    "BlockReference",
    "Bounds2D",
    "Circle2D",
    "DXFParseResult",
    "DXFParser",
    "EzdxfParser",
    "EzdxfParserStub",
    "LayerCatalog",
    "LayerDefinition",
    "LineString2D",
    "DXFPageSegmentationResult",
    "NormalizedEntity",
    "NormalizedEntityType",
    "Point2D",
    "SegmentedPage",
    "bounds_from_points",
    "segment_dxf_pages",
]
